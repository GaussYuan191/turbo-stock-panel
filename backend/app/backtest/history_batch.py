"""Batch historical backtest runner across daily strategies with period returns."""
from __future__ import annotations

import gc
import math
import statistics
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any, Literal

from app.backtest.strategy import (
    BacktestResultPolicy,
    StrategyBacktestConfig,
    StrategyBacktestService,
)

_STYLE_STATES = {
    "牛市进攻": ("strong", "lean_strong"),
    "熊市防守": ("weak", "lean_weak"),
}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _sanitize_json(value: Any) -> Any:
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _sanitize_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_json(v) for v in value]
    if isinstance(value, date):
        return value.isoformat()
    return value


def _parse_date(raw: Any) -> date | None:
    if isinstance(raw, date):
        return raw
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def compute_period_returns(
    equity_curve: list[dict] | None,
    initial_capital: float,
    *,
    independent: bool = False,
) -> dict[str, Any]:
    """Compute day / week / month returns from a sorted equity curve.

    All ratios are decimal ratios (e.g. 0.035 == 3.5%).
    """
    # Independent candidates compound exit-day averages from 1, without a cash account.
    init_cap = 1.0 if independent else _finite(initial_capital)
    if not equity_curve or init_cap is None or init_cap <= 0:
        return {"as_of": None, "day": None, "week": None, "month": None}

    points: list[tuple[date, float]] = []
    for row in equity_curve:
        if not isinstance(row, dict):
            continue
        d = _parse_date(row.get("date"))
        v = _finite(row.get("value"))
        if d is not None and v is not None:
            points.append((d, v))

    if not points:
        return {"as_of": None, "day": None, "week": None, "month": None}

    points.sort(key=lambda item: item[0])
    # Deduplicate same date keeping the last observation.
    deduped: list[tuple[date, float]] = []
    for d, v in points:
        if deduped and deduped[-1][0] == d:
            deduped[-1] = (d, v)
        else:
            deduped.append((d, v))
    points = deduped

    as_of, end_val = points[-1]

    def _window(start_boundary: date, *, is_day: bool = False) -> dict[str, Any]:
        if is_day:
            base_val = points[-2][1] if len(points) >= 2 else init_cap
            start_dt = as_of
            partial = False
        else:
            prev_point = next(
                (p for p in reversed(points) if p[0] < start_boundary),
                None,
            )
            in_period = [p for p in points if p[0] >= start_boundary]
            base_val = prev_point[1] if prev_point is not None else init_cap
            start_dt = in_period[0][0] if in_period else as_of
            partial = prev_point is None and points[0][0] > start_boundary
        pnl = end_val - base_val
        ret = (pnl / base_val) if base_val > 0 else None
        return {
            "return": _finite(ret),
            "pnl": None if independent else _finite(pnl),
            "start_date": start_dt.isoformat(),
            "end_date": as_of.isoformat(),
            "base_equity": None if independent else _finite(base_val),
            "end_equity": None if independent else _finite(end_val),
            "partial": partial,
        }

    week_monday = as_of - timedelta(days=as_of.weekday())
    month_first = as_of.replace(day=1)

    return {
        "as_of": as_of.isoformat(),
        "day": _window(as_of, is_day=True),
        "week": _window(week_monday),
        "month": _window(month_first),
    }


def build_stock_summaries(
    per_symbol_stats: list[dict] | None,
    trades: list[dict] | None,
) -> list[dict[str, Any]]:
    """Merge per_symbol_stats and trades into stock-level summary rows."""
    trades_by_symbol: dict[str, list[dict]] = {}
    for trade in trades or []:
        if not isinstance(trade, dict):
            continue
        symbol = str(trade.get("symbol") or "").strip()
        if not symbol:
            continue
        trades_by_symbol.setdefault(symbol, []).append(trade)

    stats_by_symbol: dict[str, dict] = {}
    for row in per_symbol_stats or []:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or "").strip()
        if not symbol:
            continue
        stats_by_symbol[symbol] = row

    symbols = list(dict.fromkeys([*stats_by_symbol.keys(), *trades_by_symbol.keys()]))
    items: list[dict[str, Any]] = []
    for symbol in symbols:
        sym_trades = sorted(
            trades_by_symbol.get(symbol, []),
            key=lambda t: (str(t.get("entry_date") or ""), str(t.get("exit_date") or "")),
        )
        stat = stats_by_symbol.get(symbol, {})
        pnl_vals = [v for t in sym_trades if (v := _finite(t.get("pnl_amount"))) is not None]
        pnl_amount = sum(pnl_vals) if pnl_vals else None
        pct_vals = [v for t in sym_trades if (v := _finite(t.get("pnl_pct"))) is not None]
        dur_vals = [v for t in sym_trades if (v := _finite(t.get("duration"))) is not None]

        total_return = _finite(stat.get("total_return"))
        if total_return is None and pct_vals:
            compounded = 1.0
            for p in pct_vals:
                compounded *= 1.0 + p
            total_return = _finite(compounded - 1.0)

        n_trades_raw = stat.get("n_trades")
        n_trades = int(n_trades_raw) if isinstance(n_trades_raw, (int, float)) else len(sym_trades)
        win_rate = _finite(stat.get("win_rate"))
        if win_rate is None and pct_vals:
            win_rate = sum(1 for p in pct_vals if p > 0) / len(pct_vals)

        best = _finite(stat.get("best"))
        if best is None and pct_vals:
            best = max(pct_vals)
        worst = _finite(stat.get("worst"))
        if worst is None and pct_vals:
            worst = min(pct_vals)

        last_trade = sym_trades[-1] if sym_trades else {}
        first_trade = sym_trades[0] if sym_trades else {}
        last_exit_reason = last_trade.get("exit_reason")
        name = ""
        for t in reversed(sym_trades):
            if t.get("name"):
                name = str(t["name"])
                break
        if not name and stat.get("name"):
            name = str(stat["name"])

        items.append(
            {
                "symbol": symbol,
                "name": name,
                "n_trades": n_trades,
                "total_return": total_return,
                "pnl_amount": _finite(pnl_amount),
                "win_rate": win_rate,
                "best": best,
                "worst": worst,
                "avg_duration": _finite(sum(dur_vals) / len(dur_vals)) if dur_vals else None,
                "first_entry_date": str(first_trade["entry_date"])[:10] if first_trade.get("entry_date") else None,
                "last_exit_date": str(last_trade["exit_date"])[:10] if last_trade.get("exit_date") else None,
                "last_exit_reason": str(last_exit_reason) if last_exit_reason is not None else None,
                "is_holding": str(last_exit_reason or "") in ("end", "pending_exit"),
            }
        )

    items.sort(
        key=lambda row: (
            row["pnl_amount"] if row["pnl_amount"] is not None else float("-inf"),
            row["total_return"] if row["total_return"] is not None else float("-inf"),
        ),
        reverse=True,
    )
    return items


@dataclass
class HistoryBatchConfig:
    start: date
    end: date
    strategy_ids: list[str] | None = None
    symbols: list[str] | None = None
    matching: Literal["close_t", "open_t+1"] = "close_t"
    entry_fill: Literal["close_t", "open_t+1"] | None = "close_t"
    exit_fill: Literal["close_t", "open_t+1"] | None = "close_t"
    fees_pct: float = 0.0002
    commission_pct: float | None = 0.0002
    stamp_tax_pct: float | None = 0.001
    slippage_bps: float = 5.0
    max_positions: int = 5
    max_exposure_pct: float = 1.0
    initial_capital: float = 1_000_000.0
    position_sizing: Literal["equal", "score_weight"] = "equal"
    mode: Literal["position", "full"] = "position"
    holding_days: int = 5
    asset_type: str = "stock"
    regime_filter: dict | None = None
    price_basis: Literal["qfq", "hfq"] = "qfq"
    match_regime_label: bool = False

    def __post_init__(self) -> None:
        if self.match_regime_label and self.regime_filter:
            raise ValueError("按策略风格过滤开仓与手动市场环境过滤不能同时启用")
        if self.entry_fill is None:
            self.entry_fill = self.matching
        if self.exit_fill is None:
            self.exit_fill = self.matching


def _config_to_dict(config: HistoryBatchConfig) -> dict[str, Any]:
    payload = asdict(config)
    payload["start"] = config.start.isoformat()
    payload["end"] = config.end.isoformat()
    return payload


def _extract_benchmark_return(benchmark_curve: list[dict] | None) -> float | None:
    if not benchmark_curve:
        return None
    first = _finite(benchmark_curve[0].get("value")) if isinstance(benchmark_curve[0], dict) else None
    last = _finite(benchmark_curve[-1].get("value")) if isinstance(benchmark_curve[-1], dict) else None
    if first is None or last is None or first <= 0:
        return None
    return _finite((last - first) / first)


def _summarize_period(items: list[dict[str, Any]], period_key: Literal["day", "week", "month"]) -> dict[str, Any]:
    entries: list[tuple[dict[str, Any], float, float | None]] = []
    for item in items:
        if item.get("status") != "ok":
            continue
        window = (item.get("period_returns") or {}).get(period_key)
        if not isinstance(window, dict):
            continue
        ret = _finite(window.get("return"))
        if ret is None:
            continue
        entries.append((item, ret, _finite(window.get("pnl"))))

    if not entries:
        return {
            "count": 0,
            "positive_count": 0,
            "negative_count": 0,
            "flat_count": 0,
            "avg_return": None,
            "median_return": None,
            "best": None,
            "worst": None,
        }

    values = [entry[1] for entry in entries]
    best_item, best_ret, best_pnl = max(entries, key=lambda e: e[1])
    worst_item, worst_ret, worst_pnl = min(entries, key=lambda e: e[1])
    return {
        "count": len(entries),
        "positive_count": sum(1 for v in values if v > 0),
        "negative_count": sum(1 for v in values if v < 0),
        "flat_count": sum(1 for v in values if v == 0),
        "avg_return": _finite(sum(values) / len(values)),
        "median_return": _finite(statistics.median(values)),
        "best": {
            "strategy_id": best_item["strategy_id"],
            "strategy_name": best_item["strategy_name"],
            "return": _finite(best_ret),
            "pnl": _finite(best_pnl),
        },
        "worst": {
            "strategy_id": worst_item["strategy_id"],
            "strategy_name": worst_item["strategy_name"],
            "return": _finite(worst_ret),
            "pnl": _finite(worst_pnl),
        },
    }


def _prev_weekday(d: date) -> date:
    cur = d - timedelta(days=1)
    while cur.weekday() >= 5:
        cur -= timedelta(days=1)
    return cur


def _resolve_single_day_window(service: Any, end_date: date, asset_type: str) -> tuple[date, date]:
    """Resolve (signal_day, target_day) for single-day evaluation."""
    store = getattr(getattr(getattr(service, "engine", None), "repo", None), "store", None)
    data_dir = getattr(store, "data_dir", None)
    if data_dir is not None:
        subdir = "kline_daily_enriched" if asset_type == "stock" else "etf_daily_enriched"
        base = data_dir / subdir
        if base.exists():
            dates: list[date] = []
            try:
                for child in base.iterdir():
                    if child.is_dir() and child.name.startswith("date="):
                        d = _parse_date(child.name[5:])
                        if d is not None and d <= end_date:
                            dates.append(d)
            except OSError:
                dates = []
            dates.sort()
            if len(dates) >= 2:
                return dates[-2], dates[-1]
    return _prev_weekday(end_date), end_date


def _build_summary(
    items: list[dict[str, Any]],
    skipped_minute: int,
    *,
    single_day: bool = False,
    signal_date: str | None = None,
    target_date: str | None = None,
) -> tuple[str | None, dict[str, Any]]:
    as_of_counts = Counter(
        item["as_of"] for item in items if item.get("status") == "ok" and item.get("as_of")
    )
    as_of = target_date if single_day and target_date else None
    if as_of is None and as_of_counts:
        # Prefer the most common latest date; tie-break by newest ISO date.
        as_of = max(as_of_counts.items(), key=lambda pair: (pair[1], pair[0]))[0]
    succeeded = sum(1 for item in items if item.get("status") == "ok")
    failed = sum(1 for item in items if item.get("status") != "ok")

    from app.backtest import stats_v2

    sharpes = [
        sr
        for item in items
        if item.get("status") == "ok"
        and (sr := _finite((item.get("stats") or {}).get("sharpe"))) is not None
    ]
    if len(sharpes) >= 2:
        mean_sr = sum(sharpes) / len(sharpes)
        sr_var = sum((s - mean_sr) ** 2 for s in sharpes) / (len(sharpes) - 1)
    else:
        sr_var = 0.0
    expected_max_sr = stats_v2.expected_max_sharpe(len(sharpes), sr_var) if sharpes else 0.0

    summary = {
        "total_strategies": len(items),
        "succeeded": succeeded,
        "failed": failed,
        "skipped_minute": skipped_minute,
        "as_of": as_of,
        "single_day": single_day,
        "signal_date": signal_date,
        "target_date": target_date,
        "day": _summarize_period(items, "day"),
        "week": _summarize_period(items, "week"),
        "month": _summarize_period(items, "month"),
        "multiple_testing": {
            "n_strategies": len(sharpes),
            "sharpe_variance": _finite(round(sr_var, 4)),
            "expected_max_sharpe": _finite(round(expected_max_sr, 4)),
        },
    }
    return as_of, summary


def run_history_batch(
    config: HistoryBatchConfig,
    service: StrategyBacktestService,
    strategy_engine: Any,
    progress_cb: Callable[[dict], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Run batch backtests across daily strategies using shared defaults."""
    started = time.perf_counter()
    run_id = uuid.uuid4().hex[:10]

    listed = list(strategy_engine.list_strategies())
    requested = set(config.strategy_ids) if config.strategy_ids else None
    targets = []
    skipped_minute = 0
    for entry in listed:
        if isinstance(entry, dict):
            sid = str(entry.get("id") or "").strip()
            if not sid:
                continue
            if requested is not None and sid not in requested:
                continue
            strat = strategy_engine.get(sid)
            meta = {**entry, **(getattr(strat, "meta", None) or {})}
        else:
            strat = entry
            meta = getattr(strat, "meta", None) or {}
            sid = str(meta.get("id") or getattr(strat, "id", "") or "").strip()
            if not sid:
                continue
            if requested is not None and sid not in requested:
                continue
        asset_types = meta.get("asset_types") or ["stock"]
        if config.asset_type not in asset_types:
            continue
        timeframes = meta.get("timeframes") or ["1d"]
        backend = getattr(strat, "execution_backend", "")
        if backend == "minute_filter" or "1d" not in timeframes:
            skipped_minute += 1
            continue
        targets.append((sid, strat, meta))

    total = len(targets)
    store = getattr(getattr(getattr(service, "engine", None), "repo", None), "store", None)
    items: list[dict[str, Any]] = []
    if progress_cb is not None:
        progress_cb({
            "phase": "prepare",
            "stage": f"准备共享行情矩阵与 {total} 个策略…",
            "done": 0,
            "total": total,
            "percent": 0.0 if total else 100.0,
        })

    result_policy = BacktestResultPolicy(
        include_curves=True,
        include_trades=True,
        include_per_symbol_stats=True,
        include_strategy_info=True,
    )

    single_day_mode = config.start == config.end
    signal_day: date | None = None
    target_day: date | None = None
    if single_day_mode:
        signal_day, target_day = _resolve_single_day_window(service, config.end, config.asset_type)
    signal_date_str = signal_day.isoformat() if signal_day is not None else None
    target_date_str = target_day.isoformat() if target_day is not None else None

    override_loader = getattr(strategy_engine, "_override_loader", None)
    overrides_by_sid: dict[str, dict[str, Any]] = {}
    if callable(override_loader):
        for sid, _strat, _meta in targets:
            try:
                loaded = override_loader(sid)
                if isinstance(loaded, dict) and loaded:
                    overrides_by_sid[sid] = dict(loaded)
            except Exception:  # noqa: BLE001 — 单策略 override 读取失败回退默认值
                pass

    # 为批量矩阵策略预先构建一份共享 MarketDataMatrix + MatrixComputeCache，
    # 消除 56× 重复指纹计算、manifest 扫描、mmap 重开及 ~20× 基本面矩阵重建。
    shared_market = None
    shared_compute_cache = None
    shared_cache_cm = None
    if config.price_basis != "dynamic" and targets:
        try:
            from app.backtest.matrix import MatrixComputeCache
            from app.backtest.strategy import (
                StrategyDependencyResolver,
                _merge_resolved_feature_plans,
                build_matrix_cache_profile,
                history_load_start,
            )
            from app.config import settings as _settings

            resolver = StrategyDependencyResolver()
            plans = []
            max_fwd = max(int(config.holding_days or 5), 1)
            for sid, strat, meta in targets:
                if getattr(strat, "execution_backend", "") != "matrix_native":
                    continue
                if getattr(strat, "matrix_strategy", None) is None:
                    continue
                ov = overrides_by_sid.get(sid) or {}
                ov_params = ov.get("params") if isinstance(ov.get("params"), dict) else {}
                params = strategy_engine.resolve_params(strat, ov_params)
                plans.append(
                    resolver.resolve(
                        strat,
                        params=params,
                        basic_filter=dict(getattr(strat, "basic_filter", None) or {}),
                        entry_signals=[],
                        exit_signals=[],
                        overrides=ov,
                        minute_fill=False,
                        asset_type=config.asset_type,
                    )
                )
                mh = getattr(strat, "max_hold_days", None)
                if mh:
                    max_fwd = max(max_fwd, int(mh))
            if len(plans) >= 2:
                merged_plan = _merge_resolved_feature_plans(plans)
                eff_start = signal_day if single_day_mode and signal_day is not None else config.start
                eff_end = target_day if single_day_mode and target_day is not None else config.end
                load_start = history_load_start(
                    service.engine, eff_start, config.asset_type, merged_plan.warmup_bars
                )
                load_end = eff_end
                if config.mode == "full":
                    load_end = eff_end + timedelta(days=(max_fwd + 5) * 2)
                cache_profile = build_matrix_cache_profile(
                    strategy_engine,
                    config.asset_type,
                    requested_plan=merged_plan,
                    requested_forward_bars=max_fwd,
                    max_disk_bytes=_settings.backtest_matrix_cache_max_mb * 1024 * 1024,
                )
                cov_start = history_load_start(
                    service.engine, eff_start, config.asset_type, cache_profile.warmup_bars
                )
                cov_end = eff_end + timedelta(days=(cache_profile.forward_bars + 5) * 2) if config.mode == "full" else eff_end
                basis_opts = {"price_basis": config.price_basis} if config.price_basis == "hfq" else {}
                shared_market = service.engine.load_market_data_matrix_for_backtest(
                    config.symbols if config.symbols else None,
                    load_start,
                    load_end,
                    merged_plan,
                    asset_type=config.asset_type,
                    cache_profile=cache_profile,
                    coverage_start=cov_start,
                    coverage_end=cov_end,
                    **basis_opts,
                )
                shared_compute_cache = MatrixComputeCache(max_bytes=256 * 1024 * 1024)
                shared_cache_cm = shared_compute_cache.activate(shared_market)
                shared_cache_cm.__enter__()
        except Exception:  # noqa: BLE001 — 共享矩阵失败时自动回退逐策略路径
            if shared_cache_cm is not None:
                shared_cache_cm.__exit__(None, None, None)
                shared_cache_cm = None
            if shared_compute_cache is not None:
                shared_compute_cache.close()
                shared_compute_cache = None
            shared_market = None

    try:
        for idx, (sid, strat, meta) in enumerate(targets):
            if cancel_event is not None and cancel_event.is_set():
                as_of, summary = _build_summary(
                    items,
                    skipped_minute,
                    single_day=single_day_mode,
                    signal_date=signal_date_str,
                    target_date=target_date_str,
                )
                return _sanitize_json({
                    "run_id": run_id,
                    "config": _config_to_dict(config),
                    "as_of": as_of,
                    "summary": summary,
                    "items": items,
                    "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
                    "error": "cancelled",
                })

            name = str(meta.get("name") or sid)
            if progress_cb is not None:
                progress_cb({
                    "phase": "running",
                    "stage": f"正在回测 ({idx + 1}/{total}): {name}",
                    "done": idx,
                    "total": total,
                    "percent": round((idx / total) * 100.0, 1) if total else 100.0,
                    "strategy_id": sid,
                    "strategy_name": name,
                })

            ov = overrides_by_sid.get(sid)
            ov_params = ov.get("params") if isinstance(ov, dict) and isinstance(ov.get("params"), dict) else None
            # Use the same T-1 entry mask as an individual run, leaving exits unchanged.
            states = _STYLE_STATES.get(str(meta.get("regime_label"))) if config.match_regime_label else None
            scfg = StrategyBacktestConfig(
                strategy_id=sid,
                symbols=config.symbols if config.symbols else None,
                start=signal_day if single_day_mode and signal_day is not None else config.start,
                end=target_day if single_day_mode and target_day is not None else config.end,
                params=ov_params,
                overrides=ov if ov else None,
                matching=config.matching,
                entry_fill=config.entry_fill,
                exit_fill="close_t" if single_day_mode else config.exit_fill,
                fees_pct=config.fees_pct,
                commission_pct=config.commission_pct,
                stamp_tax_pct=config.stamp_tax_pct,
                slippage_bps=config.slippage_bps,
                max_positions=config.max_positions,
                max_exposure_pct=config.max_exposure_pct,
                initial_capital=config.initial_capital,
                position_sizing=config.position_sizing,
                mode=config.mode,
                holding_days=config.holding_days,
                asset_type=config.asset_type,
                regime_filter={"states": list(states)} if states else config.regime_filter,
                price_basis=config.price_basis,
                allow_last_bar_open_entry=single_day_mode,
            )

            item_t0 = time.perf_counter()
            try:
                prepared_target = None
                if shared_market is not None and getattr(strat, "execution_backend", "") == "matrix_native":
                    try:
                        prepared_target = service.prepare_matrix_optimization(
                            [scfg],
                            market_data_override=shared_market,
                            compute_cache_override=shared_compute_cache,
                        )
                    except Exception:  # noqa: BLE001 — 单策略准备失败回退标准路径
                        prepared_target = None
                run_kwargs: dict[str, Any] = {
                    "cancel_event": cancel_event,
                    "result_policy": result_policy,
                }
                if prepared_target is not None:
                    run_kwargs["prepared"] = prepared_target
                res = service.run(scfg, **run_kwargs)
                if res.error == "cancelled":
                    as_of, summary = _build_summary(
                        items,
                        skipped_minute,
                        single_day=single_day_mode,
                        signal_date=signal_date_str,
                        target_date=target_date_str,
                    )
                    return _sanitize_json({
                        "run_id": run_id,
                        "config": _config_to_dict(config),
                        "as_of": as_of,
                        "summary": summary,
                        "items": items,
                        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
                        "error": "cancelled",
                    })
                error = res.error
                if not error and not res.trades:
                    missing = (res.stats.get("execution") or {}).get("buy_open_quote_unknown", 0)
                    if missing:
                        error = f"未成交，{missing} 次买入缺少当日开盘原价或涨停价，无法评价收益"
                if single_day_mode and error == "在指定区间内未产生买入信号":
                    item = {
                        "strategy_id": sid,
                        "strategy_name": name,
                        "description": str(meta.get("description") or ""),
                        "source": str(getattr(strat, "source", meta.get("source") or "")),
                        "group": meta.get("group") or meta.get("category") or None,
                        "regime_label": meta.get("regime_label") or None,
                        "status": "ok",
                        "error": None,
                        "as_of": target_date_str,
                        "period_returns": {"as_of": target_date_str, "day": None, "week": None, "month": None},
                        "stats": {
                            "total_return": None,
                            "annual_return": None,
                            "max_drawdown": None,
                            "sharpe": None,
                            "win_rate": None,
                            "profit_loss_ratio": None,
                            "total_trades": 0,
                            "final_equity": _finite(config.initial_capital),
                            "benchmark_return": None,
                            "excess_return": None,
                            "trading_days": 0,
                        },
                        "stock_count": 0,
                        "holding_count": 0,
                        "stocks": [],
                        "trades": [],
                        "elapsed_ms": round((time.perf_counter() - item_t0) * 1000, 1),
                    }
                elif error:
                    item = {
                        "strategy_id": sid,
                        "strategy_name": name,
                        "description": str(meta.get("description") or ""),
                        "source": str(getattr(strat, "source", meta.get("source") or "")),
                        "group": meta.get("group") or meta.get("category") or None,
                        "regime_label": meta.get("regime_label") or None,
                        "status": "error",
                        "error": str(error),
                        "as_of": None,
                        "period_returns": {"as_of": None, "day": None, "week": None, "month": None},
                        "stats": {},
                        "stock_count": 0,
                        "holding_count": 0,
                        "stocks": [],
                        "trades": [],
                        "elapsed_ms": round((time.perf_counter() - item_t0) * 1000, 1),
                    }
                else:
                    stats = res.stats or {}
                    independent = config.mode == "full"
                    period_returns = compute_period_returns(
                        res.equity_curve, config.initial_capital, independent=independent,
                    )
                    stocks = build_stock_summaries(res.per_symbol_stats, res.trades)
                    total_return = _finite(stats.get("total_return"))
                    benchmark_return = _finite(stats.get("benchmark_return"))
                    if benchmark_return is None:
                        benchmark_return = _extract_benchmark_return(res.benchmark_curve)
                    excess_return = _finite(stats.get("excess_return"))
                    if independent:
                        benchmark_return = excess_return = None
                    elif excess_return is None and total_return is not None and benchmark_return is not None:
                        excess_return = _finite(total_return - benchmark_return)
                    trading_days_raw = stats.get("trading_days")
                    if not isinstance(trading_days_raw, (int, float)):
                        trading_days_raw = len(res.equity_curve)
                    item = {
                        "strategy_id": sid,
                        "strategy_name": name,
                        "description": str(meta.get("description") or ""),
                        "source": str(getattr(strat, "source", meta.get("source") or "")),
                        "group": meta.get("group") or meta.get("category") or None,
                        "regime_label": meta.get("regime_label") or None,
                        "status": "ok",
                        "error": None,
                        "as_of": period_returns["as_of"],
                        "period_returns": period_returns,
                        "stats": {
                            "total_return": total_return,
                            "annual_return": None if independent else _finite(stats.get("annual_return")),
                            "max_drawdown": _finite(stats.get("max_drawdown")),
                            "sharpe": _finite(stats.get("sharpe")),
                            "win_rate": _finite(stats.get("win_rate")),
                            "profit_loss_ratio": _finite(stats.get("profit_loss_ratio", stats.get("profit_factor"))),
                            "total_trades": int(stats.get("total_trades", stats.get("n_trades", len(res.trades)))),
                            "final_equity": _finite(stats.get("final_equity")),
                            "benchmark_return": benchmark_return,
                            "excess_return": excess_return,
                            "trading_days": int(trading_days_raw),
                        },
                        "stock_count": len(stocks),
                        "holding_count": sum(1 for st in stocks if st["is_holding"]),
                        "stocks": stocks,
                        "trades": res.trades,
                        "elapsed_ms": round(float(res.elapsed_ms or (time.perf_counter() - item_t0) * 1000), 1),
                    }
                del res
            except Exception as exc:  # noqa: BLE001 - isolate single-strategy errors
                item = {
                    "strategy_id": sid,
                    "strategy_name": name,
                    "description": str(meta.get("description") or ""),
                    "source": str(getattr(strat, "source", meta.get("source") or "")),
                    "group": meta.get("group") or meta.get("category") or None,
                    "regime_label": meta.get("regime_label") or None,
                    "status": "error",
                    "error": str(exc),
                    "as_of": None,
                    "period_returns": {"as_of": None, "day": None, "week": None, "month": None},
                    "stats": {},
                    "stock_count": 0,
                    "holding_count": 0,
                    "stocks": [],
                    "trades": [],
                    "elapsed_ms": round((time.perf_counter() - item_t0) * 1000, 1),
                }

            if states:
                item["matched_regime_states"] = list(states)
            item = _sanitize_json(item)
            # Count actual simulations, never cache reads or SSE reconnects.
            if item["status"] == "ok" and getattr(store, "data_dir", None) is not None:
                from app.backtest.research_ledger import record_experiment

                metrics = item["stats"]
                record_experiment(
                    store.data_dir, strategy_id=sid, source="history_batch", config=asdict(scfg),
                    sharpe=metrics["sharpe"], total_return=metrics["total_return"],
                    max_drawdown=metrics["max_drawdown"], n_trades=metrics["total_trades"],
                    n_obs=metrics["trading_days"], entry_fill=scfg.entry_fill, exit_fill=scfg.exit_fill,
                    start=str(scfg.start), end=str(scfg.end),
                )
            items.append(item)
            if progress_cb is not None:
                progress_cb({
                    "phase": "running",
                    "stage": f"已完成 ({idx + 1}/{total}): {name}",
                    "done": idx + 1,
                    "total": total,
                    "percent": round(((idx + 1) / total) * 100.0, 1) if total else 100.0,
                    "strategy_id": sid,
                    "strategy_name": name,
                    "item": item,
                })
            if (idx + 1) % 8 == 0:
                gc.collect()

    finally:
        if shared_cache_cm is not None:
            shared_cache_cm.__exit__(None, None, None)
        if shared_compute_cache is not None:
            shared_compute_cache.close()
        if shared_market is not None:
            close_fn = getattr(shared_market, "close_mmap", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:  # noqa: BLE001
                    pass

    as_of, summary = _build_summary(
        items,
        skipped_minute,
        single_day=single_day_mode,
        signal_date=signal_date_str,
        target_date=target_date_str,
    )
    return _sanitize_json({
        "run_id": run_id,
        "config": _config_to_dict(config),
        "as_of": as_of,
        "summary": summary,
        "items": items,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        "error": None,
    })
