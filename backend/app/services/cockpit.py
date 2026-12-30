"""今日作战室 (Cockpit) 轻量聚合服务。

设计红线:
- 严格按北京时间判定 5 个交易时段 (pre_open / auction / intraday / tail / post_close)。
- 严禁发起外部网络请求、全市场扫描或 DuckDB 重计算; 仅聚合已有轻量 JSON / 本地内存缓存。
- 各子模块缺失时显式标记 empty_reason / cache_ready=False, 绝不伪造零值。
- 单位口径: read_symbol_quotes() 返回小数制 change_pct, 在此边界显式 *100 转为百分点对外输出。
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.market_time import cn_now, cn_today
from app.services import alert_store, market_phase, regime_builder, risk_check, trading_day
from app.services import journal as journal_svc
from app.services.index_const import CORE_INDEX_NAMES, CORE_INDEX_SYMBOLS
from app.services.quote_freshness import QuoteFreshness
from app.services.watchlist_quotes import read_symbol_quotes
from app.strategy import lots as lots_domain

logger = logging.getLogger(__name__)

VALID_SESSIONS: tuple[str, ...] = ("pre_open", "auction", "intraday", "tail", "post_close")

SESSION_LABELS: dict[str, str] = {
    "pre_open": "盘前定调",
    "auction": "集合竞价",
    "intraday": "盘中风控",
    "tail": "尾盘决策",
    "post_close": "盘后复盘",
}

_REGIME_CAP: dict[str, int] = {
    "strong": 85,
    "lean_strong": 70,
    "range": 60,
    "lean_weak": 40,
    "weak": 30,
    # 兼容历史/别名状态
    "bull": 85,
    "offensive": 85,
    "neutral": 60,
    "oscillation": 60,
    "defensive": 30,
    "bear": 30,
    "panic": 20,
}

_SEVERITY_ORDER: dict[str, int] = {"danger": 0, "warn": 1, "info": 2}


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def detect_trading_session(now: datetime | None = None) -> str:
    cur = now if now is not None else cn_now()
    hhmm = cur.hour * 100 + cur.minute
    if hhmm < 915:
        return "pre_open"
    if hhmm < 930:
        return "auction"
    if hhmm < 1430:
        return "intraday"
    if hhmm < 1505:
        return "tail"
    return "post_close"


def _supports_live_quotes(repo: Any) -> bool:
    return repo is not None and all(
        hasattr(repo, m) for m in ("get_index_symbol_set", "get_etf_symbol_set", "get_enriched_latest")
    )


def _latest_raw_prices(repo: Any, symbols: list[str], end_day) -> dict[str, dict[str, Any]]:
    if repo is None or not symbols:
        return {}
    out: dict[str, dict[str, Any]] = {}
    start_day = end_day - timedelta(days=15)
    for sym in symbols[:40]:
        try:
            asset_type = "stock"
            if hasattr(repo, "get_daily_asset") and hasattr(repo, "resolve_asset_type"):
                asset_type = repo.resolve_asset_type(sym) or "stock"
                df = repo.get_daily_asset(asset_type, sym, start=start_day, end=end_day, refresh_latest=False)
            else:
                df = repo.get_daily(sym, start=start_day, end=end_day)
            if df is None or df.is_empty():
                continue
            sort_col = "trade_date" if "trade_date" in df.columns else ("date" if "date" in df.columns else None)
            if sort_col:
                df = df.sort(sort_col)
            rows = df.to_dicts()
            last = rows[-1]
            close = _finite(last.get("close"))
            if close is None or close <= 0:
                continue
            prev_close = _finite(rows[-2].get("close")) if len(rows) >= 2 else None
            change_pct = round((close / prev_close - 1.0) * 100.0, 2) if (prev_close and prev_close > 0) else None
            out[sym] = {
                "close": round(close, 4),
                "change_pct": change_pct,
                "date": str(last.get(sort_col or "trade_date") or "")[:10],
                "asset_type": asset_type,
                "is_live": False,
            }
        except Exception:  # noqa: BLE001
            continue
    return out


def _freshness_for(quote_service: Any, now: datetime) -> QuoteFreshness:
    return QuoteFreshness(
        now=now,
        trading=trading_day.cached_verdict(now),
        enabled=bool(quote_service and getattr(quote_service, "_enabled", False)),
        paused=bool(quote_service and getattr(quote_service, "_paused", False)),
        interval=getattr(quote_service, "_interval", 6) if quote_service else 6,
    )


def _resolve_quotes(
    repo: Any,
    quote_service: Any,
    symbols: list[str],
    end_day,
    *,
    now: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """优先从共享内存实时缓存读取原始价与涨跌幅; 缺失标的回退本地原始日K."""
    if repo is None or not symbols:
        return {}
    out: dict[str, dict[str, Any]] = {}
    if _supports_live_quotes(repo):
        try:
            freshness = _freshness_for(quote_service, now or cn_now())
            qrows = read_symbol_quotes(repo, quote_service, symbols[:40], freshness)
            for row in qrows:
                sym = str(row.get("symbol") or "")
                price = _finite(row.get("price"))
                if not sym or price is None or price <= 0:
                    continue
                ratio = _finite(row.get("change_pct"))
                # read_symbol_quotes() 的 change_pct 为小数比值 (0.0366 == +3.66%), 显式转为百分点
                change_pct = round(ratio * 100.0, 2) if ratio is not None else None
                qf = row.get("quote_freshness") or {}
                out[sym] = {
                    "close": round(price, 4),
                    "change_pct": change_pct,
                    "date": str(qf.get("data_date") or "")[:10] or None,
                    "asset_type": str(row.get("asset_type") or "stock"),
                    "is_live": bool(qf.get("state") == "live" or qf.get("freshness") == "live" or qf.get("is_realtime")),
                    "name": str(row.get("name") or "") or None,
                }
        except Exception:  # noqa: BLE001
            logger.debug("读取作战室共享实时缓存失败, 回退本地原始日K", exc_info=True)

    missing = [s for s in symbols if s not in out]
    if missing:
        out.update(_latest_raw_prices(repo, missing, end_day))
    return out


def _load_core_indices(repo: Any, quote_service: Any, *, now: datetime | None = None) -> list[dict[str, Any]]:
    if not _supports_live_quotes(repo):
        return []
    try:
        freshness = _freshness_for(quote_service, now or cn_now())
        qrows = read_symbol_quotes(repo, quote_service, list(CORE_INDEX_SYMBOLS), freshness)
    except Exception:  # noqa: BLE001
        logger.debug("读取作战室核心指数失败", exc_info=True)
        return []
    by_sym = {str(r.get("symbol") or ""): r for r in qrows if isinstance(r, dict)}
    items: list[dict[str, Any]] = []
    for sym in CORE_INDEX_SYMBOLS:
        row = by_sym.get(sym) or {}
        price = _finite(row.get("price"))
        ratio = _finite(row.get("change_pct"))
        change_pct = round(ratio * 100.0, 2) if ratio is not None else None
        qf = row.get("quote_freshness") or {}
        items.append({
            "symbol": sym,
            "name": CORE_INDEX_NAMES.get(sym, sym),
            "price": round(price, 2) if price is not None and price > 0 else None,
            "change_pct": change_pct,
            "data_date": str(qf.get("data_date") or "")[:10] or None,
            "is_live": bool(qf.get("state") == "live" or qf.get("freshness") == "live" or qf.get("is_realtime")),
        })
    return items


def _instrument_names(repo: Any, symbols: list[str]) -> dict[str, str]:
    if repo is None or not symbols:
        return {}
    if hasattr(repo, "get_name_map"):
        try:
            name_map = repo.get_name_map(symbols)
            if isinstance(name_map, dict):
                return {k: str(v) for k, v in name_map.items() if v}
        except Exception:  # noqa: BLE001
            pass
    try:
        df = repo.load_instruments()
        if df is None or df.is_empty() or "symbol" not in df.columns:
            return {}
        sym_set = set(symbols)
        names: dict[str, str] = {}
        for row in df.to_dicts():
            s = row.get("symbol")
            if s in sym_set:
                names[s] = str(row.get("name") or s)
        return names
    except Exception:  # noqa: BLE001
        return {}


def _load_market_regime(data_dir: Path) -> dict[str, Any]:
    try:
        df = regime_builder.load_regime_history(data_dir)
    except Exception:  # noqa: BLE001
        df = None
    if df is None or df.is_empty():
        return {
            "ready": False,
            "state": None,
            "label": "暂无数据",
            "as_of": None,
            "suggested_cap_pct": None,
            "breadth_up_pct": None,
            "score": None,
            "phase": None,
            "phase_label": None,
            "up_count": None,
            "down_count": None,
            "limit_up": None,
            "limit_down": None,
            "max_consecutive": None,
            "seal_rate_pct": None,
            "above_ma20_pct": None,
        }
    row = df.sort("date", descending=True).head(1).to_dicts()[0]
    state = str(row.get("state") or "").lower()
    cap = _REGIME_CAP.get(state)
    if cap is None:
        for kw, val in _REGIME_CAP.items():
            if kw in state:
                cap = val
                break

    up_count = _finite(row.get("up_count"))
    down_count = _finite(row.get("down_count"))
    if up_count is not None and down_count is not None and (up_count + down_count) > 0:
        breadth_up_pct = round(up_count / (up_count + down_count) * 100.0, 1)
    else:
        raw_b = _finite(row.get("breadth_up_pct"))
        breadth_up_pct = round(raw_b, 1) if raw_b is not None else None

    phase_raw = str(row.get("phase") or "").strip().lower() or None
    phase_label = market_phase.PHASE_LABELS.get(phase_raw, phase_raw) if phase_raw else None

    score_raw = _finite(row.get("score"))
    seal_rate = _finite(row.get("seal_rate"))
    above_ma20 = _finite(row.get("above_ma20_pct"))
    limit_up = _finite(row.get("limit_up"))
    limit_down = _finite(row.get("limit_down"))
    max_consec = _finite(row.get("max_consecutive"))

    return {
        "ready": True,
        "state": state,
        "label": regime_builder.STATE_LABELS.get(state, state or "未知"),
        "as_of": str(row.get("date") or "")[:10],
        "suggested_cap_pct": cap,
        "breadth_up_pct": breadth_up_pct,
        "score": round(score_raw) if score_raw is not None else None,
        "phase": phase_raw,
        "phase_label": phase_label,
        "up_count": int(up_count) if up_count is not None else None,
        "down_count": int(down_count) if down_count is not None else None,
        "limit_up": int(limit_up) if limit_up is not None else None,
        "limit_down": int(limit_down) if limit_down is not None else None,
        "max_consecutive": int(max_consec) if max_consec is not None else None,
        "seal_rate_pct": round(seal_rate * 100.0, 1) if seal_rate is not None else None,
        "above_ma20_pct": round(above_ma20 * 100.0, 1) if above_ma20 is not None else None,
    }


def _compute_effective_stop(lot: dict[str, Any]) -> tuple[float | None, str | None, str | None]:
    """与 lots_domain.lot_to_rules 保持同一原始价口径, 取最紧防线 (静态/保本/移动)."""
    cost = _finite(lot.get("cost_price")) or 0.0
    stop_pct = _finite(lot.get("stop_pct")) or 0.0
    trailing_pct = _finite(lot.get("trailing_stop_pct")) or 0.0
    breakeven_trigger = _finite(lot.get("breakeven_trigger_pct")) or 0.0
    peak_raw = _finite(lot.get("peak_price"))
    peak = peak_raw if (peak_raw is not None and peak_raw > 0) else cost

    candidates: list[tuple[float, str, str]] = []
    if stop_pct > 0 and cost > 0:
        candidates.append((round(cost * (1.0 - stop_pct / 100.0), 4), "static", f"静态止损 {stop_pct:g}%"))
    if breakeven_trigger > 0 and cost > 0 and peak >= cost * (1.0 + breakeven_trigger / 100.0):
        candidates.append((round(cost * 1.0015, 4), "breakeven", "保本止损"))
    if trailing_pct > 0 and peak > 0:
        candidates.append((round(peak * (1.0 - trailing_pct / 100.0), 4), "trailing", f"移动止损 {trailing_pct:g}%"))
    if not candidates:
        return None, None, None
    return max(candidates, key=lambda x: x[0])


def load_cached_calendar_events(
    data_dir: Path,
    symbols: list[str],
    names: dict[str, str],
    today,
    *,
    days: int = 7,
    include_macro: bool = True,
    include_ledger: bool = True,
    held_symbols: set[str] | None = None,
    plan_symbols: set[str] | None = None,
) -> dict[str, Any]:
    """只读本地 ResearchStore 与 lots 缓存的事件日历聚合 (零网络请求).

    持仓/预案相关事件与宏观事件分离配额并优先排序, 避免宏观快讯挤占个股排雷信息.
    """
    try:
        from app.custom.event_calendar import sources as cal_sources
        from app.custom.stock_research.store import ResearchStore

        store = ResearchStore(data_dir)
    except Exception:  # noqa: BLE001
        return {"cache_ready": False, "items": [], "holding_event_count": 0, "macro_event_count": 0}

    today_iso = today.isoformat()
    end_day = today + timedelta(days=days)
    end_iso = end_day.isoformat()
    sym_set = set(symbols)
    held_set = set(held_symbols or set())
    plan_set = set(plan_symbols or set())
    cache_ready = False
    items: list[dict[str, str]] = []

    def _scope_for(sym: str) -> str:
        if sym and sym in held_set:
            return "holding"
        if sym and sym in plan_set:
            return "plan"
        if sym and not held_set and not plan_set and sym in sym_set:
            return "holding"
        return "macro"

    # 1. 公司事件 (复用 event_calendar 真实缓存键: reports / events.raw.lockup / calendar.dividend)
    kind_labels = {"disclosure": "财报", "lockup": "解禁", "dividend": "分红"}
    for sym in symbols[:30]:
        for kind, (ds_key, _label, _src, _spec) in cal_sources.COMPANY_FEEDS.items():
            try:
                snap = store.snapshot(sym, ds_key)
            except Exception:  # noqa: BLE001
                snap = None
            if snap is None:
                continue
            cache_ready = True
            try:
                for ev in cal_sources.company_events(kind, sym, names.get(sym, sym), snap, today_iso):
                    ev_date = str(ev.get("date") or "")[:10]
                    if ev_date and today_iso <= ev_date <= end_iso:
                        items.append({
                            "date": ev_date,
                            "symbol": sym,
                            "name": names.get(sym, sym),
                            "kind": kind_labels.get(kind, kind),
                            "title": str(ev.get("title") or kind_labels.get(kind, kind)),
                            "scope": _scope_for(sym),
                        })
            except Exception:  # noqa: BLE001
                continue

    # 2. 全球宏观日历 (按自然周周一 key 读取 @calendar / macro.{week})
    if include_macro:
        week = today - timedelta(days=today.weekday())
        while week <= end_day:
            try:
                snap = store.snapshot("@calendar", f"macro.{week}")
            except Exception:  # noqa: BLE001
                snap = None
            if snap is not None:
                cache_ready = True
                for row in snap.get("data") or []:
                    if not isinstance(row, dict):
                        continue
                    ev_date = str(row.get("date") or "")[:10]
                    if ev_date and today_iso <= ev_date <= end_iso:
                        items.append({
                            "date": ev_date,
                            "symbol": "",
                            "name": str(row.get("name") or "宏观"),
                            "kind": "宏观",
                            "title": str(row.get("title") or ""),
                            "scope": "macro",
                        })
            week += timedelta(days=7)

    # 3. 个人台账事件 (裁决点 / 论点复核 / 持仓到期提醒)
    if include_ledger:
        try:
            journal_rows = store.journal()
        except Exception:  # noqa: BLE001
            journal_rows = []
        for row in journal_rows:
            row_sym = str(row.get("symbol") or "")
            if not include_macro and row_sym not in sym_set:
                continue
            if row.get("kind") == "criterion" and row.get("status") == "pending":
                due = str(row.get("due") or "")[:10]
                if due and today_iso <= due <= end_iso:
                    cache_ready = True
                    items.append({
                        "date": due,
                        "symbol": row_sym,
                        "name": names.get(row_sym, row_sym),
                        "kind": "判据",
                        "title": "证伪条件到期" if row.get("type") == "falsifier" else "裁决点到期",
                        "scope": _scope_for(row_sym),
                    })
            elif row.get("kind") == "thesis" and row.get("status") == "active":
                review_by = str(row.get("review_by") or "")[:10]
                if review_by and today_iso <= review_by <= end_iso:
                    cache_ready = True
                    items.append({
                        "date": review_by,
                        "symbol": row_sym,
                        "name": names.get(row_sym, row_sym),
                        "kind": "复核",
                        "title": str(row.get("title") or "论点复核日"),
                        "scope": _scope_for(row_sym),
                    })

        for lt in lots_domain.load_all(data_dir):
            lt_sym = str(lt.get("symbol") or "")
            if not include_macro and lt_sym not in sym_set:
                continue
            remind = str(lt.get("remind_date") or "")[:10]
            if remind and today_iso <= remind <= end_iso:
                cache_ready = True
                items.append({
                    "date": remind,
                    "symbol": lt_sym,
                    "name": names.get(lt_sym, lt_sym),
                    "kind": "提醒",
                    "title": "持仓提醒到期",
                    "scope": _scope_for(lt_sym),
                })

    seen: set[tuple[str, str, str, str]] = set()
    scoped_items: list[dict[str, str]] = []
    macro_items: list[dict[str, str]] = []
    for item in sorted(items, key=lambda x: (x["date"], x["kind"], x["symbol"], x["title"])):
        key = (item["date"], item["kind"], item["symbol"], item["title"])
        if key in seen:
            continue
        seen.add(key)
        if item.get("scope") in ("holding", "plan"):
            scoped_items.append(item)
        else:
            macro_items.append(item)

    selected_scoped = scoped_items[:15]
    selected_macro = macro_items[:10]
    return {
        "cache_ready": cache_ready,
        "items": selected_scoped + selected_macro,
        "holding_event_count": len(scoped_items),
        "macro_event_count": len(macro_items),
    }


def _load_upcoming_events(
    data_dir: Path,
    symbols: list[str],
    names: dict[str, str],
    today,
    *,
    held_symbols: set[str],
    plan_symbols: set[str],
) -> dict[str, Any]:
    return load_cached_calendar_events(
        data_dir,
        symbols,
        names,
        today,
        days=7,
        include_macro=True,
        include_ledger=True,
        held_symbols=held_symbols,
        plan_symbols=plan_symbols,
    )


def _load_guardian_warnings(
    data_dir: Path,
    strategy_engine: Any = None,
) -> list[dict[str, Any]]:
    try:
        from app.services.guardian_store import GuardianStore

        profiles = GuardianStore(data_dir).list_profiles()
    except Exception:  # noqa: BLE001
        return []
    out: list[dict[str, Any]] = []
    for p in profiles:
        st = p.get("status")
        if st in ("watch", "retired"):
            sid = str(p.get("strategy_id") or "")
            name = sid
            if strategy_engine is not None and sid:
                try:
                    name = str(strategy_engine.get(sid).meta.get("name") or sid)
                except ValueError:
                    name = sid
            checks = p.get("checks") or []
            last_check = checks[-1] if checks and isinstance(checks[-1], dict) else {}
            out.append({
                "strategy_id": sid,
                "name": name,
                "status": st,
                "status_reason": p.get("status_reason"),
                "degradation_pct": last_check.get("degradation_pct"),
                "suggested_action": "建议停用/退役" if st == "retired" else "建议降权观察",
            })
    return out[:10]


def _plan_trigger_status(
    plan: dict[str, Any],
    last_price: float | None,
    change_pct: float | None,
) -> tuple[bool, float | None]:
    ctype = str(plan.get("condition_type") or "text")
    trigger_val = _finite(plan.get("trigger_value"))
    if ctype == "text" or trigger_val is None:
        return False, None
    if ctype in ("price_above", "price_below"):
        if last_price is None or last_price <= 0:
            return False, None
        dist = round((trigger_val - last_price) / last_price * 100.0, 2)
        triggered = last_price >= trigger_val if ctype == "price_above" else last_price <= trigger_val
        return triggered, dist
    if ctype in ("pct_above", "pct_below"):
        if change_pct is None:
            return False, None
        dist = round(trigger_val - change_pct, 2)
        triggered = change_pct >= trigger_val if ctype == "pct_above" else change_pct <= trigger_val
        return triggered, dist
    return False, None


def _holding_urgency_key(h: dict[str, Any]) -> tuple:
    dist_stop = h.get("dist_to_stop_pct")
    dist_target = h.get("dist_to_target_pct")
    mv = float(h.get("market_value") or 0.0)
    if dist_stop is not None and dist_stop <= 0:
        return (0, dist_stop, -mv)
    if dist_stop is not None and dist_stop <= 2.0:
        return (1, dist_stop, -mv)
    if h.get("stop_price") is None and float(h.get("qty") or 0.0) > 0:
        return (2, float(h.get("change_pct") or 0.0), -mv)
    if dist_target is not None and dist_target <= 2.0:
        return (3, dist_target, -mv)
    return (4, 0.0, -mv)


def _build_action_items(
    *,
    session: str,
    holdings: list[dict[str, Any]],
    market_regime: dict[str, Any],
    over_regime_cap: bool,
    position_pct: float | None,
    cash_configured: bool,
    active_plans: list[dict[str, Any]],
    upcoming_events: dict[str, Any],
    guardian_warnings: list[dict[str, Any]],
    today_journal_written: bool,
) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []

    breached = [h for h in holdings if h.get("dist_to_stop_pct") is not None and h["dist_to_stop_pct"] <= 0]
    if breached:
        top = breached[0]
        actions.append({
            "id": "stop_breached",
            "severity": "danger",
            "title": f"{len(breached)} 笔持仓已跌破止损线",
            "detail": f"最急：{top['name']} ({top['dist_to_stop_pct']:.1f}%)",
            "cta_label": "去减仓/处理",
            "action_kind": "close_lot",
            "target_lot_id": top.get("id"),
            "target_symbol": top.get("symbol"),
        })

    near_stop = [
        h for h in holdings
        if h.get("dist_to_stop_pct") is not None and 0 < h["dist_to_stop_pct"] <= 2.0
    ]
    if near_stop:
        top = near_stop[0]
        actions.append({
            "id": "stop_near",
            "severity": "danger",
            "title": f"{len(near_stop)} 笔持仓距止损 ≤ 2%",
            "detail": f"关注：{top['name']} (余 {top['dist_to_stop_pct']:.1f}%)",
            "cta_label": "查看风控",
            "action_kind": "open_stock",
            "target_lot_id": top.get("id"),
            "target_symbol": top.get("symbol"),
        })

    if over_regime_cap and position_pct is not None and market_regime.get("suggested_cap_pct") is not None:
        actions.append({
            "id": "over_regime_cap",
            "severity": "danger",
            "title": f"总仓位 {position_pct:.1f}% 超环境上限 {market_regime['suggested_cap_pct']}%",
            "detail": f"当前「{market_regime.get('label')}」，注意控制回撤或核对现金",
            "cta_label": "核对现金",
            "action_kind": "open_cash",
        })

    unprotected = [h for h in holdings if h.get("stop_price") is None and float(h.get("qty") or 0) > 0]
    if unprotected:
        top = unprotected[0]
        actions.append({
            "id": "unprotected_lots",
            "severity": "warn",
            "title": f"{len(unprotected)} 笔持仓未设止损线",
            "detail": f"裸奔风险：{top['name']} ({top['symbol']})",
            "cta_label": "立即设止损",
            "action_kind": "edit_stop",
            "target_lot_id": top.get("id"),
            "target_symbol": top.get("symbol"),
        })

    triggered_plans = [p for p in active_plans if p.get("triggered_now")]
    if triggered_plans:
        top = triggered_plans[0]
        actions.append({
            "id": "plan_triggered",
            "severity": "warn",
            "title": f"{len(triggered_plans)} 条 If-Then 预案已触达触发价",
            "detail": f"{top.get('name') or top.get('symbol') or top.get('target')} → {top.get('action') or '执行预案'}",
            "cta_label": "查看标的",
            "action_kind": "open_stock",
            "target_symbol": top.get("symbol") or None,
        })

    holding_event_cnt = int(upcoming_events.get("holding_event_count") or 0)
    if holding_event_cnt > 0:
        actions.append({
            "id": "holding_events",
            "severity": "warn",
            "title": f"持仓/预案未来 7 日有 {holding_event_cnt} 项事件排雷",
            "detail": "含财报、解禁、分红或个人判据复核",
            "cta_label": "看排雷",
            "action_kind": "scroll_events",
        })

    if guardian_warnings:
        retired_cnt = sum(1 for g in guardian_warnings if g.get("status") == "retired")
        top = guardian_warnings[0]
        actions.append({
            "id": "guardian_warnings",
            "severity": "warn",
            "title": f"{len(guardian_warnings)} 个策略触发守护警示" + (f"（{retired_cnt} 已退役）" if retired_cnt else ""),
            "detail": f"{top.get('name')} · {top.get('suggested_action') or '建议观察'}",
            "cta_label": "去核查",
            "action_kind": "navigate",
            "target_route": "/backtest?tab=robustness",
        })

    unlinked = [
        p for p in active_plans
        if p.get("symbol") and p.get("condition_type") and p.get("condition_type") != "text"
        and p.get("trigger_value") is not None and not p.get("linked_rule_id")
    ]
    if unlinked:
        actions.append({
            "id": "plans_unlinked",
            "severity": "info",
            "title": f"{len(unlinked)} 条结构化预案尚未转盘中预警",
            "detail": "避免盘中遗忘关键触发位",
            "cta_label": "去转换",
            "action_kind": "scroll_plans",
        })

    if not cash_configured and holdings:
        actions.append({
            "id": "cash_unconfigured",
            "severity": "info",
            "title": "尚未录入账户现金余额",
            "detail": "录入后可算真实总仓位 % 与环境仓位预算",
            "cta_label": "录入现金",
            "action_kind": "open_cash",
        })

    if session == "post_close" and not today_journal_written:
        actions.append({
            "id": "post_close_journal",
            "severity": "info",
            "title": "今日交易日志尚未归档",
            "detail": "趁盘感未凉记录错题标签与明日预案",
            "cta_label": "写复盘",
            "action_kind": "navigate",
            "target_route": "/journal",
        })

    actions.sort(key=lambda a: _SEVERITY_ORDER.get(a.get("severity", "info"), 2))
    return actions[:6]


def build_cockpit_snapshot(
    repo: Any,
    quote_service: Any,
    data_dir: Path,
    *,
    session_override: str | None = None,
    now: datetime | None = None,
    max_single_pct: float = 25.0,
    strategy_engine: Any = None,
) -> dict[str, Any]:
    cur = now if now is not None else cn_now()
    today = cur.date() if now is not None else cn_today()
    today_iso = today.isoformat()
    auto_session = detect_trading_session(cur)
    session = session_override if session_override in VALID_SESSIONS else auto_session

    open_lots = lots_domain.load_all(data_dir)
    entries = journal_svc.list_entries(limit=5)
    plan_entry = next((e for e in entries if e.get("tomorrow_plans")), None)
    active_plans_raw = list((plan_entry or {}).get("tomorrow_plans") or [])
    today_journal_written = journal_svc.get_entry(today_iso) is not None

    held_symbols = sorted({lt["symbol"] for lt in open_lots if lt.get("symbol")})
    plan_symbols = sorted({str(p.get("symbol") or "").upper() for p in active_plans_raw if p.get("symbol")})
    all_symbols = sorted(set(held_symbols) | set(plan_symbols))

    prices = _resolve_quotes(repo, quote_service, all_symbols, today, now=cur)
    names = _instrument_names(repo, all_symbols)
    for sym, pinfo in prices.items():
        if sym not in names and pinfo.get("name"):
            names[sym] = pinfo["name"]

    market_regime = _load_market_regime(data_dir)
    regime_cap = market_regime.get("suggested_cap_pct")

    account_cash = risk_check.load_account_cash(data_dir)
    cash_configured = len(account_cash) > 0
    total_cash = round(sum(account_cash.values()), 2)

    # 汇总持仓风险与动态止损
    holdings: list[dict[str, Any]] = []
    total_market_value = 0.0
    total_cost_value = 0.0
    total_unrealized_pnl = 0.0
    has_unrealized_pnl = False
    today_pnl_sum = 0.0
    has_today_pnl = False
    total_risk_to_stop = 0.0
    has_risk_to_stop = False
    symbol_values: dict[str, float] = {}
    unprotected_count = 0
    breached_stop_count = 0
    near_stop_count = 0
    sellable_count = 0

    for lt in open_lots:
        sym = lt.get("symbol") or ""
        qty = float(lt.get("qty") or 0)
        cost = float(lt.get("cost_price") or 0)
        stop_pct = float(lt.get("stop_pct") or 0)
        target_pct = float(lt.get("target_pct") or 0)
        pinfo = prices.get(sym) or {}
        last_price = _finite(pinfo.get("close"))
        change_pct = _finite(pinfo.get("change_pct"))
        asset_type = str(pinfo.get("asset_type") or "")
        if not asset_type and repo is not None and hasattr(repo, "resolve_asset_type"):
            try:
                asset_type = repo.resolve_asset_type(sym) or "stock"
            except Exception:  # noqa: BLE001
                asset_type = "stock"
        asset_type = asset_type or "stock"

        ref_price = last_price if last_price is not None else cost
        mv = qty * ref_price if qty > 0 else 0.0
        cv = qty * cost if qty > 0 else 0.0
        total_market_value += mv
        total_cost_value += cv
        symbol_values[sym] = symbol_values.get(sym, 0.0) + mv

        pnl_pct = round((last_price - cost) / cost * 100.0, 2) if (last_price is not None and cost > 0) else None
        unrealized_pnl_yuan = round((last_price - cost) * qty, 2) if (last_price is not None and cost > 0 and qty > 0) else None
        if unrealized_pnl_yuan is not None:
            total_unrealized_pnl += unrealized_pnl_yuan
            has_unrealized_pnl = True

        today_pnl_yuan = (
            round((last_price - last_price / (1.0 + change_pct / 100.0)) * qty, 2)
            if (last_price is not None and change_pct is not None and change_pct > -100.0 and qty > 0)
            else None
        )
        if today_pnl_yuan is not None:
            today_pnl_sum += today_pnl_yuan
            has_today_pnl = True

        stop_price, stop_type, stop_type_label = _compute_effective_stop(lt)
        dist_to_stop_pct = (
            round((last_price - stop_price) / last_price * 100.0, 2)
            if (last_price is not None and last_price > 0 and stop_price is not None)
            else None
        )
        risk_to_stop_yuan = (
            round((last_price - stop_price) * qty, 2)
            if (last_price is not None and stop_price is not None and qty > 0)
            else None
        )
        if risk_to_stop_yuan is not None:
            total_risk_to_stop += max(0.0, risk_to_stop_yuan)
            has_risk_to_stop = True

        if stop_price is None and qty > 0:
            unprotected_count += 1
        elif dist_to_stop_pct is not None:
            if dist_to_stop_pct <= 0:
                breached_stop_count += 1
            elif dist_to_stop_pct <= 2.0:
                near_stop_count += 1

        target_price = round(cost * (1.0 + target_pct / 100.0), 4) if (target_pct > 0 and cost > 0) else None
        dist_to_target_pct = (
            round((target_price - last_price) / last_price * 100.0, 2)
            if (last_price is not None and last_price > 0 and target_price is not None)
            else None
        )

        buy_date = lt.get("buy_date")
        t1_locked: bool | None = None
        if asset_type == "stock" and buy_date:
            t1_locked = str(buy_date)[:10] >= today_iso
        if t1_locked is False:
            sellable_count += 1

        holdings.append({
            "id": lt.get("id"),
            "symbol": sym,
            "name": names.get(sym, sym),
            "account": lt.get("account") or lots_domain.DEFAULT_ACCOUNT,
            "asset_type": asset_type,
            "buy_date": buy_date,
            "t1_locked": t1_locked,
            "qty": qty,
            "cost_price": cost,
            "last_price": last_price,
            "change_pct": change_pct,
            "is_live": bool(pinfo.get("is_live")),
            "quote_date": pinfo.get("date"),
            "pnl_pct": pnl_pct,
            "unrealized_pnl_yuan": unrealized_pnl_yuan,
            "today_pnl_yuan": today_pnl_yuan,
            "stop_pct": stop_pct,
            "target_pct": target_pct,
            "trailing_stop_pct": float(lt.get("trailing_stop_pct") or 0),
            "breakeven_trigger_pct": float(lt.get("breakeven_trigger_pct") or 0),
            "peak_price": lt.get("peak_price"),
            "remind_date": lt.get("remind_date"),
            "lead_days": lt.get("lead_days", 1),
            "stop_price": stop_price,
            "stop_type": stop_type,
            "stop_type_label": stop_type_label,
            "dist_to_stop_pct": dist_to_stop_pct,
            "risk_to_stop_yuan": risk_to_stop_yuan,
            "target_price": target_price,
            "dist_to_target_pct": dist_to_target_pct,
            "market_value": round(mv, 2),
            "weight_pct": 0.0,
        })

    total_equity = round(total_market_value + total_cash, 2) if cash_configured else None
    weight_denom = total_equity if (cash_configured and total_equity and total_equity > 0) else total_market_value
    weight_basis = "total_equity" if (cash_configured and total_equity and total_equity > 0) else "holdings_only"

    for h in holdings:
        h["weight_pct"] = round(h["market_value"] / weight_denom * 100.0, 1) if weight_denom > 0 else 0.0

    holdings.sort(key=_holding_urgency_key)

    concentration_warnings: list[dict[str, Any]] = []
    if weight_denom > 0:
        for sym, mv in sorted(symbol_values.items(), key=lambda x: x[1], reverse=True):
            weight = round(mv / weight_denom * 100.0, 1)
            if weight > max_single_pct:
                concentration_warnings.append({
                    "symbol": sym,
                    "name": names.get(sym, sym),
                    "weight_pct": weight,
                    "threshold_pct": max_single_pct,
                })

    position_pct = (
        round(total_market_value / total_equity * 100.0, 1)
        if (cash_configured and total_equity and total_equity > 0)
        else None
    )
    over_regime_cap = bool(position_pct is not None and regime_cap is not None and position_pct > regime_cap)
    available_budget_yuan = (
        round(max(0.0, total_equity * regime_cap / 100.0 - total_market_value), 2)
        if (cash_configured and total_equity and total_equity > 0 and regime_cap is not None)
        else None
    )

    active_plans: list[dict[str, Any]] = []
    for p in active_plans_raw:
        sym = str(p.get("symbol") or "").upper()
        pinfo = prices.get(sym) or {}
        last_price = _finite(pinfo.get("close"))
        change_pct = _finite(pinfo.get("change_pct"))
        triggered_now, distance_pct = _plan_trigger_status(p, last_price, change_pct)
        active_plans.append({
            **p,
            "symbol": sym,
            "name": names.get(sym, p.get("target") or sym) if sym else (p.get("target") or ""),
            "last_price": last_price,
            "change_pct": change_pct,
            "triggered_now": triggered_now,
            "distance_pct": distance_pct,
            "plan_date": (plan_entry or {}).get("trade_date"),
        })

    closed_all = lots_domain.load_closed_trades(data_dir)
    closed_today = [t for t in closed_all if (t.get("sell_date") or "") == today_iso]
    closed_summary = lots_domain.summarize_closed_trades(closed_today)

    try:
        recent_alerts = alert_store.list_recent(data_dir, days=1, limit=15)
    except Exception:  # noqa: BLE001
        recent_alerts = []

    upcoming_events = _load_upcoming_events(
        data_dir,
        all_symbols,
        names,
        today,
        held_symbols=set(held_symbols),
        plan_symbols=set(plan_symbols),
    )
    guardian_warnings = _load_guardian_warnings(data_dir, strategy_engine=strategy_engine)

    est_pnl_pct = (
        round((total_market_value - total_cost_value) / total_cost_value * 100.0, 2)
        if total_cost_value > 0
        else None
    )

    action_items = _build_action_items(
        session=session,
        holdings=holdings,
        market_regime=market_regime,
        over_regime_cap=over_regime_cap,
        position_pct=position_pct,
        cash_configured=cash_configured,
        active_plans=active_plans,
        upcoming_events=upcoming_events,
        guardian_warnings=guardian_warnings,
        today_journal_written=today_journal_written,
    )

    return {
        "session": session,
        "auto_session": auto_session,
        "session_label": SESSION_LABELS[session],
        "beijing_time": cur.strftime("%Y-%m-%d %H:%M"),
        "trade_date": today_iso,
        "is_trading_day": trading_day.cached_verdict(cur),
        "today_journal_written": today_journal_written,
        "core_indices": _load_core_indices(repo, quote_service, now=cur),
        "action_items": action_items,
        "market_regime": market_regime,
        "holdings": {
            "count": len(holdings),
            "symbol_count": len(held_symbols),
            "total_market_value": round(total_market_value, 2),
            "total_cash": total_cash,
            "cash_configured": cash_configured,
            "account_cash": account_cash,
            "total_equity": total_equity,
            "position_pct": position_pct,
            "weight_basis": weight_basis,
            "over_regime_cap": over_regime_cap,
            "available_budget_yuan": available_budget_yuan,
            "est_pnl_pct": est_pnl_pct,
            "total_unrealized_pnl_yuan": round(total_unrealized_pnl, 2) if has_unrealized_pnl else None,
            "today_pnl_yuan": round(today_pnl_sum, 2) if has_today_pnl else None,
            "total_risk_to_stop_yuan": round(total_risk_to_stop, 2) if has_risk_to_stop else None,
            "unprotected_count": unprotected_count,
            "breached_stop_count": breached_stop_count,
            "near_stop_count": near_stop_count,
            "sellable_count": sellable_count,
            "items": holdings,
            "concentration_warnings": concentration_warnings,
        },
        "active_plans": {
            "plan_date": (plan_entry or {}).get("trade_date"),
            "count": len(active_plans),
            "items": active_plans,
        },
        "upcoming_events": upcoming_events,
        "recent_alerts": recent_alerts,
        "closed_today": {
            "count": len(closed_today),
            "summary": closed_summary,
            "items": closed_today,
        },
        "guardian_warnings": guardian_warnings,
        "trader_profile": _load_trader_profile_summary(data_dir),
        "discipline_scorecard": _load_discipline_scorecard(data_dir),
        "portfolio_risk": _load_portfolio_risk(
            data_dir,
            holdings=holdings,
            total_market_value=total_market_value,
            total_equity=total_equity,
            position_pct=position_pct,
            today_pnl_yuan=round(today_pnl_sum, 2) if has_today_pnl else None,
            regime_state=str((market_regime or {}).get("state") or (market_regime or {}).get("regime") or ""),
            repo=repo,
        ),
    }


def _load_portfolio_risk(
    data_dir: Path,
    *,
    holdings: list[dict[str, Any]],
    total_market_value: float,
    total_equity: float | None,
    position_pct: float | None,
    today_pnl_yuan: float | None,
    regime_state: str,
    repo: Any,
) -> dict[str, Any] | None:
    try:
        from app.services import portfolio_risk

        return portfolio_risk.build_portfolio_risk_report(
            data_dir,
            holdings=holdings,
            total_market_value=total_market_value,
            total_equity=total_equity,
            position_pct=position_pct,
            today_pnl_yuan=today_pnl_yuan,
            regime_state=regime_state,
            repo=repo,
        )
    except Exception:  # noqa: BLE001
        return None


def _load_trader_profile_summary(data_dir: Path) -> dict[str, Any] | None:
    try:
        from app.services import trader_profile

        profile = trader_profile.load_global_profile(data_dir)
        if not profile:
            return None
        return {
            "name": profile.get("name") or "",
            "holding_style": profile.get("holding_style") or "",
            "stop_loss_pct": profile.get("stop_loss_pct"),
            "take_profit_pct": profile.get("take_profit_pct"),
            "max_hold_days": profile.get("max_hold_days"),
            "frequent_mistake_tags": profile.get("frequent_mistake_tags") or [],
            "updated_at": profile.get("updated_at"),
        }
    except Exception:  # noqa: BLE001
        return None


def _load_discipline_scorecard(data_dir: Path) -> dict[str, Any] | None:
    try:
        from app.services import trader_profile

        return trader_profile.compute_discipline_scorecard(data_dir, days=30)
    except Exception:  # noqa: BLE001
        return None
