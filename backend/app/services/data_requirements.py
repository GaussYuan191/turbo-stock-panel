"""统一的数据需求解析与按需补齐入口 (选股 / 单策略回测 / 历史回测共用)."""
from __future__ import annotations

import logging
from datetime import date, timedelta

from app.market_time import cn_today
from app.services import daily_bootstrap, page_data, pipeline_jobs
from app.strategy import config as strategy_config

logger = logging.getLogger(__name__)


def _valid_strategy_ids(engine, strategy_ids: list[str], asset_type: str) -> list[str]:
    if engine is None:
        return []
    out: list[str] = []
    for sid in dict.fromkeys(strategy_ids or []):
        if not engine.has(sid):
            continue
        meta = getattr(engine.get(sid), "meta", {}) or {}
        if asset_type in meta.get("asset_types", ["stock"]):
            out.append(sid)
    return out


def required_financial_tables(
    engine,
    strategy_ids: list[str],
    params_map: dict[str, dict] | None = None,
) -> list[str]:
    """解析策略集合实际依赖的财务/分红表清单; 纯量价策略返回空列表。"""
    if engine is None or not strategy_ids:
        return []
    from app.backtest.fundamentals import _FACTOR_REQUIRED_TABLES

    params_map = params_map or {}
    required: set[str] = set()
    for sid in strategy_ids:
        if not engine.has(sid):
            continue
        st = engine.get(sid)
        required.update(getattr(st, "required_features", ()) or ())
        ms = getattr(st, "matrix_strategy", None)
        if ms is not None:
            rf = getattr(ms, "required_fields", None)
            if callable(rf):
                required.update(rf() or ())
            rfp = getattr(ms, "required_fields_for_params", None)
            if callable(rfp):
                required.update(rfp(params_map.get(sid) or {}) or ())
    return sorted({
        tbl for name in required for tbl in _FACTOR_REQUIRED_TABLES.get(str(name), ())
    })


def assess_requirements(
    repo,
    engine,
    *,
    asset_type: str = "stock",
    strategy_ids: list[str] | None = None,
    start: date | None = None,
    end: date | None = None,
    symbols: list[str] | None = None,
    params_map: dict[str, dict] | None = None,
    overrides_map: dict[str, dict] | None = None,
) -> dict:
    """毫秒级评估选股/回测所需数据覆盖与缺口, 不触发网络请求。"""
    from app.services.financial_sync import incomplete_financial_tables

    data_dir = repo.store.data_dir
    clean_symbols = list(dict.fromkeys(s.strip() for s in (symbols or []) if s and s.strip()))
    scope = "symbols" if clean_symbols else "market"

    eff_end = min(end or cn_today(), cn_today())
    eff_end = daily_bootstrap.completed_end(eff_end)
    valid_ids = _valid_strategy_ids(engine, strategy_ids or [], asset_type)
    if overrides_map is None:
        overrides_map = strategy_config.list_overrides(data_dir)
    if params_map is None:
        params_map = {sid: (overrides_map.get(sid, {}).get("params") or {}) for sid in valid_ids}

    if valid_ids and callable(getattr(engine, "required_history_bars", None)):
        req_bars = max(1, int(engine.required_history_bars(valid_ids, params_map=params_map, overrides_map=overrides_map)))
    else:
        req_bars = 60

    warmup_days = max(35, req_bars * 2 + 20)
    base_start = start or (eff_end - timedelta(days=90))
    req_start = max(date(1990, 1, 1), min(base_start, eff_end) - timedelta(days=warmup_days))

    needed_fin = required_financial_tables(engine, valid_ids, params_map) if asset_type == "stock" else []
    missing_fin = incomplete_financial_tables(data_dir, needed_fin) if needed_fin else []

    active_job_id = None
    try:
        snap = pipeline_jobs.job_store.recent_snapshot(1)
        active_job_id = snap.get("active_id") if isinstance(snap, dict) else None
    except Exception:  # noqa: BLE001 — 状态快照不可用不影响缺口评估
        active_job_id = None

    has_enriched = False
    stored = None
    try:
        stored = repo.get_persisted_enriched_range(req_start, eff_end, ["symbol", "date"], asset_type=asset_type)
        has_enriched = stored is not None and not stored.is_empty()
    except Exception:  # noqa: BLE001
        stored = None

    covered_symbols: set[str] = set()
    if stored is not None and not stored.is_empty() and "symbol" in stored.columns:
        covered_symbols = set(stored["symbol"].drop_nulls().to_list())

    if scope == "symbols":
        symbol_count = len(clean_symbols)
        missing_symbols = sum(1 for sym in clean_symbols if sym not in covered_symbols)
        estimated_seconds = max(1, int(missing_symbols * 0.25)) if missing_symbols else 0
        needs_confirmation = False
        if missing_symbols == 0:
            status = "ready"
            message = "所选标的数据已就绪"
        else:
            status = "missing"
            message = f"所选 {symbol_count} 只标的中缺少 {missing_symbols} 只历史日K，将快速按需补齐"
    else:
        catalog = repo.get_instruments_asset(asset_type)
        symbol_count = int(catalog.height) if catalog is not None and not catalog.is_empty() else 0
        if symbol_count > 0:
            missing_symbols = max(0, symbol_count - len(covered_symbols))
        else:
            missing_symbols = 0 if has_enriched else 5500 if asset_type == "stock" else 1700
        estimated_seconds = max(3, int(missing_symbols * 0.03)) if missing_symbols else 0
        needs_confirmation = missing_symbols > 500 or (symbol_count == 0 and not has_enriched)
        if active_job_id:
            status = "preparing"
            message = "后台正在同步全市场数据，补齐期间自选实时行情不受影响"
        elif has_enriched and (symbol_count == 0 or len(covered_symbols) >= int(symbol_count * 0.85)):
            status = "ready"
            message = "本地数据已就绪"
        elif has_enriched:
            status = "partial"
            message = f"本地仅覆盖 {len(covered_symbols)}/{symbol_count or '?'} 只标的，建议按需补齐"
        else:
            status = "missing"
            asset_label = "ETF" if asset_type == "etf" else "A 股"
            message = f"本地暂无{asset_label}日线指标，可立即按需补齐或仅用自选股快速试跑"

    return {
        "status": status,
        "asset_type": asset_type,
        "scope": scope,
        "symbol_count": symbol_count,
        "missing_symbols": missing_symbols,
        "required_start": req_start.isoformat(),
        "required_end": eff_end.isoformat(),
        "required_bars": req_bars,
        "has_enriched": has_enriched,
        "missing_financial_tables": missing_fin,
        "needs_confirmation": needs_confirmation,
        "estimated_seconds": estimated_seconds,
        "active_job_id": active_job_id,
        "message": message,
    }


def prepare_requirements(
    state,
    *,
    asset_type: str = "stock",
    strategy_ids: list[str] | None = None,
    start: date | None = None,
    end: date | None = None,
    symbols: list[str] | None = None,
) -> dict:
    """按需求最小集合异步补齐数据; 纯量价策略不触发财务表同步。"""
    repo = state.repo
    engine = getattr(state, "strategy_engine", None)
    assessment = assess_requirements(
        repo,
        engine,
        asset_type=asset_type,
        strategy_ids=strategy_ids,
        start=start,
        end=end,
        symbols=symbols,
    )

    missing_fin = assessment["missing_financial_tables"]
    if asset_type == "stock" and missing_fin:
        fs = getattr(state, "financial_scheduler", None)
        ensure = getattr(fs, "ensure_missing_tables", None)
        if callable(ensure):
            try:
                ensure(missing_fin)
            except Exception:  # noqa: BLE001 — 财务补齐不阻塞日K就绪
                logger.debug("按需触发财务补齐失败", exc_info=True)

    if assessment["status"] == "ready":
        return {
            "status": "ready",
            "as_of": assessment["required_end"],
            "progress": {
                "done": 1,
                "total": 1,
                "percent": 100.0,
                "stage": "本地数据已就绪",
                "failed": 0,
                "current": None,
            },
            "assessment": assessment,
        }

    req_start = date.fromisoformat(assessment["required_start"])
    req_end = date.fromisoformat(assessment["required_end"])
    clean_symbols = list(dict.fromkeys(s.strip() for s in (symbols or []) if s and s.strip()))

    if assessment["scope"] == "symbols":
        statuses: list[str] = []
        done = 0
        failed = 0
        for sym in clean_symbols:
            st, _ = page_data.prepare_daily_with_progress(
                state, sym, asset_type, req_start, req_end, priority="foreground",
            )
            statuses.append(st)
            if st == "ready":
                done += 1
            elif st == "retrying":
                failed += 1
        total = len(clean_symbols)
        agg = "loading" if "loading" in statuses else "retrying" if "retrying" in statuses else "ready"
        stage = (
            f"正在按需补齐 {total} 只标的日K"
            if agg == "loading"
            else ("部分标的待重试" if agg == "retrying" else "所选标的数据已就绪")
        )
        return {
            "status": agg,
            "as_of": assessment["required_end"],
            "progress": {
                "done": done,
                "total": total,
                "percent": round(done / total * 100.0, 1) if total else 100.0,
                "stage": stage,
                "failed": failed,
                "current": None,
            },
            "assessment": assessment,
        }

    res = page_data.prepare_screener(state, asset_type, req_end, assessment["required_bars"])
    return {**res, "assessment": assessment}
