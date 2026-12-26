"""今日作战室 (Cockpit) 轻量聚合服务。

设计红线:
- 严格按北京时间判定 5 个交易时段 (pre_open / auction / intraday / tail / post_close)。
- 严禁发起外部网络请求、全市场扫描或 DuckDB 重计算; 仅聚合已有轻量 JSON / 本地缓存。
- 各子模块缺失时显式标记 empty_reason / cache_ready=False, 绝不伪造零值。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.market_time import cn_now, cn_today
from app.services import alert_store, regime_builder
from app.services import journal as journal_svc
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
    "bull": 85,
    "offensive": 85,
    "strong": 85,
    "neutral": 60,
    "oscillation": 60,
    "range": 60,
    "defensive": 30,
    "bear": 30,
    "weak": 30,
    "panic": 20,
}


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


def _latest_raw_prices(repo: Any, symbols: list[str], end_day) -> dict[str, dict[str, Any]]:
    if repo is None or not symbols:
        return {}
    out: dict[str, dict[str, Any]] = {}
    start_day = end_day - timedelta(days=15)
    for sym in symbols[:30]:
        try:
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
            close = float(last.get("close") or 0)
            if close <= 0:
                continue
            prev_close = float(rows[-2].get("close") or 0) if len(rows) >= 2 else 0.0
            change_pct = round((close / prev_close - 1.0) * 100.0, 2) if prev_close > 0 else None
            out[sym] = {
                "close": round(close, 4),
                "change_pct": change_pct,
                "date": str(last.get(sort_col or "trade_date") or "")[:10],
            }
        except Exception:  # noqa: BLE001
            continue
    return out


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
        }
    row = df.sort("date", descending=True).head(1).to_dicts()[0]
    state = str(row.get("state") or "").lower()
    cap = _REGIME_CAP.get(state)
    if cap is None:
        for kw, val in _REGIME_CAP.items():
            if kw in state:
                cap = val
                break
    return {
        "ready": True,
        "state": state,
        "label": regime_builder.STATE_LABELS.get(state, state or "未知"),
        "as_of": str(row.get("date") or "")[:10],
        "suggested_cap_pct": cap,
        "breadth_up_pct": row.get("breadth_up_pct"),
    }


def load_cached_calendar_events(
    data_dir: Path,
    symbols: list[str],
    names: dict[str, str],
    today,
    *,
    days: int = 7,
    include_macro: bool = True,
    include_ledger: bool = True,
) -> dict[str, Any]:
    """只读本地 ResearchStore 与 lots 缓存的事件日历聚合 (零网络请求)."""
    try:
        from app.custom.event_calendar import sources as cal_sources
        from app.custom.stock_research.store import ResearchStore

        store = ResearchStore(data_dir)
    except Exception:  # noqa: BLE001
        return {"cache_ready": False, "items": []}

    today_iso = today.isoformat()
    end_day = today + timedelta(days=days)
    end_iso = end_day.isoformat()
    sym_set = set(symbols)
    cache_ready = False
    items: list[dict[str, str]] = []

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
                })

    seen: set[tuple[str, str, str, str]] = set()
    unique: list[dict[str, str]] = []
    for item in sorted(items, key=lambda x: (x["date"], x["kind"], x["symbol"], x["title"])):
        key = (item["date"], item["kind"], item["symbol"], item["title"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return {"cache_ready": cache_ready, "items": unique[:20]}


def _load_upcoming_events(data_dir: Path, symbols: list[str], names: dict[str, str], today) -> dict[str, Any]:
    return load_cached_calendar_events(
        data_dir,
        symbols,
        names,
        today,
        days=7,
        include_macro=True,
        include_ledger=True,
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
    auto_session = detect_trading_session(cur)
    session = session_override if session_override in VALID_SESSIONS else auto_session

    open_lots = lots_domain.load_all(data_dir)
    entries = journal_svc.list_entries(limit=5)
    plan_entry = next((e for e in entries if e.get("tomorrow_plans")), None)
    active_plans_raw = list((plan_entry or {}).get("tomorrow_plans") or [])

    held_symbols = sorted({lt["symbol"] for lt in open_lots if lt.get("symbol")})
    plan_symbols = sorted({str(p.get("symbol") or "").upper() for p in active_plans_raw if p.get("symbol")})
    all_symbols = sorted(set(held_symbols) | set(plan_symbols))

    prices = _latest_raw_prices(repo, all_symbols, today)
    names = _instrument_names(repo, all_symbols)

    # 汇总持仓风险与集中度
    holdings: list[dict[str, Any]] = []
    total_market_value = 0.0
    total_cost_value = 0.0
    symbol_values: dict[str, float] = {}
    for lt in open_lots:
        sym = lt.get("symbol") or ""
        qty = float(lt.get("qty") or 0)
        cost = float(lt.get("cost_price") or 0)
        stop_pct = float(lt.get("stop_pct") or 0)
        pinfo = prices.get(sym) or {}
        last_price = pinfo.get("close")
        ref_price = float(last_price) if last_price is not None else cost
        mv = qty * ref_price if qty > 0 else 0.0
        cv = qty * cost if qty > 0 else 0.0
        total_market_value += mv
        total_cost_value += cv
        symbol_values[sym] = symbol_values.get(sym, 0.0) + mv

        pnl_pct = round((last_price - cost) / cost * 100.0, 2) if (last_price is not None and cost > 0) else None
        stop_price = round(cost * (1.0 - stop_pct / 100.0), 4) if (stop_pct > 0 and cost > 0) else None
        dist_to_stop_pct = (
            round((last_price - stop_price) / last_price * 100.0, 2)
            if (last_price is not None and last_price > 0 and stop_price is not None)
            else None
        )
        holdings.append({
            "id": lt.get("id"),
            "symbol": sym,
            "name": names.get(sym, sym),
            "account": lt.get("account") or lots_domain.DEFAULT_ACCOUNT,
            "qty": qty,
            "cost_price": cost,
            "last_price": last_price,
            "change_pct": pinfo.get("change_pct"),
            "pnl_pct": pnl_pct,
            "stop_pct": stop_pct,
            "stop_price": stop_price,
            "dist_to_stop_pct": dist_to_stop_pct,
            "market_value": round(mv, 2),
        })

    concentration_warnings: list[dict[str, Any]] = []
    if total_market_value > 0:
        for sym, mv in sorted(symbol_values.items(), key=lambda x: x[1], reverse=True):
            weight = round(mv / total_market_value * 100.0, 1)
            if weight > max_single_pct:
                concentration_warnings.append({
                    "symbol": sym,
                    "name": names.get(sym, sym),
                    "weight_pct": weight,
                    "threshold_pct": max_single_pct,
                })

    active_plans: list[dict[str, Any]] = []
    for p in active_plans_raw:
        sym = str(p.get("symbol") or "").upper()
        pinfo = prices.get(sym) or {}
        active_plans.append({
            **p,
            "symbol": sym,
            "name": names.get(sym, p.get("target") or sym) if sym else (p.get("target") or ""),
            "last_price": pinfo.get("close"),
            "change_pct": pinfo.get("change_pct"),
            "plan_date": (plan_entry or {}).get("trade_date"),
        })

    today_iso = today.isoformat()
    closed_all = lots_domain.load_closed_trades(data_dir)
    closed_today = [t for t in closed_all if (t.get("sell_date") or "") == today_iso]
    closed_summary = lots_domain.summarize_closed_trades(closed_today)

    try:
        recent_alerts = alert_store.list_recent(data_dir, days=1, limit=15)
    except Exception:  # noqa: BLE001
        recent_alerts = []

    est_pnl_pct = (
        round((total_market_value - total_cost_value) / total_cost_value * 100.0, 2)
        if total_cost_value > 0
        else None
    )

    return {
        "session": session,
        "auto_session": auto_session,
        "session_label": SESSION_LABELS[session],
        "beijing_time": cur.strftime("%Y-%m-%d %H:%M"),
        "trade_date": today_iso,
        "market_regime": _load_market_regime(data_dir),
        "holdings": {
            "count": len(holdings),
            "symbol_count": len(held_symbols),
            "total_market_value": round(total_market_value, 2),
            "est_pnl_pct": est_pnl_pct,
            "items": holdings,
            "concentration_warnings": concentration_warnings,
        },
        "active_plans": {
            "plan_date": (plan_entry or {}).get("trade_date"),
            "count": len(active_plans),
            "items": active_plans,
        },
        "upcoming_events": _load_upcoming_events(data_dir, all_symbols, names, today),
        "recent_alerts": recent_alerts,
        "closed_today": {
            "count": len(closed_today),
            "summary": closed_summary,
            "items": closed_today,
        },
        "guardian_warnings": _load_guardian_warnings(data_dir, strategy_engine=strategy_engine),
    }
