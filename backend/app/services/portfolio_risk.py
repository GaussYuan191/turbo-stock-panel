"""Portfolio-level risk evaluation: sector concentration, regime cap, and drawdown breakers (P2-2)."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from app.market_time import cn_today
from app.strategy import lots as lots_domain

_REGIME_CAP_MAP: dict[str, float] = {
    "strong": 85.0,
    "lean_strong": 70.0,
    "bull": 85.0,
    "offensive": 85.0,
    "range": 60.0,
    "neutral": 60.0,
    "oscillation": 60.0,
    "lean_weak": 40.0,
    "weak": 30.0,
    "bear": 30.0,
    "defensive": 30.0,
    "panic": 20.0,
}

_SECTOR_COL_CANDIDATES = ("industry", "sector", "sw_l1", "industry_name")
_UNCLASSIFIED = "未分类"


def _resolve_sector_map(repo: Any) -> dict[str, str]:
    if repo is None:
        return {}
    try:
        df = repo.get_instruments_asset("stock")
    except Exception:  # noqa: BLE001
        return {}
    if df is None or df.is_empty() or "symbol" not in df.columns:
        return {}
    sector_col = next((c for c in _SECTOR_COL_CANDIDATES if c in df.columns), None)
    if sector_col is None:
        return {}
    out: dict[str, str] = {}
    for row in df.select(["symbol", sector_col]).to_dicts():
        sym = str(row.get("symbol") or "").upper()
        sec = str(row.get(sector_col) or "").strip()
        if sym and sec:
            out[sym] = sec
    return out


def _weekly_realized_pnl(data_dir: Path, *, days: int = 7) -> float:
    cutoff = (cn_today() - timedelta(days=days)).isoformat()
    total = 0.0
    try:
        closed = lots_domain.load_closed_trades(data_dir)
    except Exception:  # noqa: BLE001
        return 0.0
    for t in closed:
        if not isinstance(t, dict):
            continue
        sd = str(t.get("sell_date") or "")[:10]
        if sd >= cutoff:
            try:
                total += float(t.get("realized_pnl") or 0.0)
            except (TypeError, ValueError):
                continue
    return total


def build_portfolio_risk_report(
    data_dir: Path | str,
    *,
    holdings: list[dict[str, Any]],
    total_market_value: float,
    total_equity: float | None,
    position_pct: float | None,
    today_pnl_yuan: float | None,
    regime_state: str | None,
    repo: Any = None,
    sector_limit_pct: float = 35.0,
    top2_sector_limit_pct: float = 65.0,
    daily_loss_limit_pct: float = -2.0,
    weekly_loss_limit_pct: float = -5.0,
) -> dict[str, Any]:
    """Build deterministic portfolio-level risk diagnostics without fabricating missing sectors/ratios."""
    sector_map = _resolve_sector_map(repo)
    denom = float(total_equity) if (total_equity and total_equity > 0) else float(total_market_value or 0.0)

    buckets: dict[str, dict[str, Any]] = {}
    for h in holdings or []:
        if not isinstance(h, dict):
            continue
        sym = str(h.get("symbol") or "").upper()
        mv = float(h.get("market_value") or 0.0)
        if mv <= 0:
            continue
        sector = sector_map.get(sym, _UNCLASSIFIED)
        b = buckets.setdefault(sector, {"sector": sector, "market_value": 0.0, "symbols": []})
        b["market_value"] += mv
        if sym and sym not in b["symbols"]:
            b["symbols"].append(sym)

    sector_exposure: list[dict[str, Any]] = []
    sector_warnings: list[dict[str, Any]] = []
    classified: list[dict[str, Any]] = []

    for b in sorted(buckets.values(), key=lambda x: x["market_value"], reverse=True):
        weight = round(b["market_value"] / denom * 100.0, 1) if denom > 0 else 0.0
        is_classified = b["sector"] != _UNCLASSIFIED
        over_limit = bool(is_classified and weight > sector_limit_pct)
        item = {
            "sector": b["sector"],
            "market_value": round(b["market_value"], 2),
            "weight_pct": weight,
            "symbols": b["symbols"],
            "over_limit": over_limit,
        }
        sector_exposure.append(item)
        if is_classified:
            classified.append(item)
        if over_limit:
            sector_warnings.append({
                "type": "single_sector",
                "severity": "warn",
                "sector": b["sector"],
                "weight_pct": weight,
                "limit_pct": sector_limit_pct,
                "message": f"板块「{b['sector']}」占比 {weight}% 超过单板块上限 {sector_limit_pct}%。",
            })

    if len(classified) >= 2:
        top2_weight = round(classified[0]["weight_pct"] + classified[1]["weight_pct"], 1)
        if top2_weight > top2_sector_limit_pct:
            sector_warnings.append({
                "type": "top2_sectors",
                "severity": "warn",
                "sectors": [classified[0]["sector"], classified[1]["sector"]],
                "weight_pct": top2_weight,
                "limit_pct": top2_sector_limit_pct,
                "message": (
                    f"前两大板块「{classified[0]['sector']} + {classified[1]['sector']}」"
                    f"合计占比 {top2_weight}% 超过集中度上限 {top2_sector_limit_pct}%。"
                ),
            })

    # Regime exposure cap
    reg_key = (regime_state or "").strip().lower()
    recommended_cap = _REGIME_CAP_MAP.get(reg_key)
    over_cap = bool(position_pct is not None and recommended_cap is not None and position_pct > recommended_cap)
    excess_pct = round(position_pct - recommended_cap, 1) if over_cap else None

    # Daily / Weekly drawdown circuit breaker
    has_equity = bool(total_equity and total_equity > 0)
    daily_pnl_pct = round(float(today_pnl_yuan) / float(total_equity) * 100.0, 2) if (has_equity and today_pnl_yuan is not None) else None
    weekly_realized = _weekly_realized_pnl(Path(data_dir), days=7)
    weekly_total_yuan = weekly_realized + (float(today_pnl_yuan) if today_pnl_yuan is not None else 0.0)
    weekly_pnl_pct = round(weekly_total_yuan / float(total_equity) * 100.0, 2) if has_equity else None

    breaker_alerts: list[dict[str, Any]] = []
    breaker_status = "normal"
    if daily_pnl_pct is not None and daily_pnl_pct <= daily_loss_limit_pct:
        breaker_status = "halt"
        breaker_alerts.append({
            "type": "daily_drawdown",
            "severity": "danger",
            "value_pct": daily_pnl_pct,
            "limit_pct": daily_loss_limit_pct,
            "message": f"当日组合盈亏 {daily_pnl_pct}% 触发单日回撤熔断线（{daily_loss_limit_pct}%），建议停止新开仓。",
        })
    elif daily_pnl_pct is not None and daily_pnl_pct <= daily_loss_limit_pct * 0.7:
        breaker_status = "warn"
        breaker_alerts.append({
            "type": "daily_drawdown_warn",
            "severity": "warn",
            "value_pct": daily_pnl_pct,
            "limit_pct": daily_loss_limit_pct,
            "message": f"当日组合盈亏 {daily_pnl_pct}% 接近单日回撤熔断线（{daily_loss_limit_pct}%）。",
        })

    if weekly_pnl_pct is not None and weekly_pnl_pct <= weekly_loss_limit_pct:
        breaker_status = "halt"
        breaker_alerts.append({
            "type": "weekly_drawdown",
            "severity": "danger",
            "value_pct": weekly_pnl_pct,
            "limit_pct": weekly_loss_limit_pct,
            "message": f"近 7 日组合盈亏 {weekly_pnl_pct}% 触发周度回撤熔断线（{weekly_loss_limit_pct}%），建议降仓复盘。",
        })

    unclassified_note = None
    if not sector_map and holdings:
        unclassified_note = "当前标的维表未提供行业/板块列，所有持仓暂归类为「未分类」。"

    return {
        "sector_exposure": sector_exposure,
        "sector_warnings": sector_warnings,
        "unclassified_note": unclassified_note,
        "regime_cap": {
            "regime_state": reg_key or None,
            "recommended_cap_pct": recommended_cap,
            "current_position_pct": position_pct,
            "over_cap": over_cap,
            "excess_pct": excess_pct,
        },
        "drawdown_breaker": {
            "status": breaker_status,
            "daily_pnl_pct": daily_pnl_pct,
            "daily_limit_pct": daily_loss_limit_pct,
            "weekly_realized_pnl_yuan": round(weekly_realized, 2),
            "weekly_pnl_pct": weekly_pnl_pct,
            "weekly_limit_pct": weekly_loss_limit_pct,
            "alerts": breaker_alerts,
        },
    }
