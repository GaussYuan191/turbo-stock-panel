"""Multi-strategy portfolio backtest combiner and correlation matrix (T09)."""
from __future__ import annotations

import math
import statistics
import time
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal

from app.backtest.strategy import (
    BacktestResultPolicy,
    StrategyBacktestConfig,
    StrategyBacktestService,
    _merge_resolved_feature_plans,
    build_matrix_cache_profile,
)

AllocationMode = Literal["equal", "fixed", "risk_parity"]
TRADING_DAYS_PER_YEAR = 252
MIN_CORR_OVERLAP = 5
HIGH_CORR_THRESHOLD = 0.70


@dataclass
class PortfolioBacktestConfig:
    strategy_ids: list[str]
    start: date
    end: date
    allocation_mode: AllocationMode = "equal"
    weights: dict[str, float] | None = None
    initial_capital: float = 1_000_000.0
    max_positions: int = 5
    matching: Literal["close_t", "open_t+1"] = "open_t+1"
    fees_pct: float = 0.0002
    slippage_bps: float = 5.0
    asset_type: str = "stock"
    price_basis: Literal["qfq", "hfq"] = "qfq"
    symbols: list[str] | None = None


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


def _extract_curve_points(equity_curve: list[dict[str, Any]] | None) -> list[tuple[str, float, float]]:
    """Return sorted deduplicated (date_str, value, exposure) points."""
    by_date: dict[str, tuple[float, float]] = {}
    for row in equity_curve or []:
        if not isinstance(row, dict):
            continue
        raw_date = row.get("date")
        if not raw_date:
            continue
        d = str(raw_date)[:10]
        val = _finite(row.get("value"))
        if val is None or val <= 0:
            continue
        raw_exp = _finite(row.get("exposure"))
        if raw_exp is not None:
            exp = max(0.0, min(1.0, raw_exp))
        else:
            cash = _finite(row.get("cash"))
            exp = max(0.0, min(1.0, 1.0 - cash / val)) if cash is not None and val > 0 else 0.0
        by_date[d] = (val, exp)
    return [(d, by_date[d][0], by_date[d][1]) for d in sorted(by_date)]


def _compute_return_metrics(
    nav_series: list[float],
    daily_returns: list[float],
) -> dict[str, float | None]:
    """Compute decimal-ratio performance metrics from normalized NAV and daily returns."""
    if len(nav_series) < 2:
        return {
            "total_return": None,
            "annual_return": None,
            "max_drawdown": None,
            "volatility": None,
            "sharpe": None,
            "calmar": None,
        }
    start_nav = nav_series[0]
    end_nav = nav_series[-1]
    total_return = (end_nav / start_nav - 1.0) if start_nav > 0 else 0.0

    n_periods = len(daily_returns)
    if n_periods > 0 and (1.0 + total_return) > 0:
        annual_return = (1.0 + total_return) ** (TRADING_DAYS_PER_YEAR / n_periods) - 1.0
    else:
        annual_return = 0.0

    peak = nav_series[0]
    max_dd = 0.0
    for val in nav_series:
        if val > peak:
            peak = val
        if peak > 0:
            dd = val / peak - 1.0
            if dd < max_dd:
                max_dd = dd

    if len(daily_returns) >= 2:
        std_daily = statistics.stdev(daily_returns)
        volatility = std_daily * math.sqrt(TRADING_DAYS_PER_YEAR)
    else:
        volatility = 0.0

    sharpe = (annual_return / volatility) if volatility > 1e-12 else None
    calmar = (annual_return / abs(max_dd)) if max_dd < -1e-12 else None

    return {
        "total_return": _finite(round(total_return, 6)),
        "annual_return": _finite(round(annual_return, 6)),
        "max_drawdown": _finite(round(max_dd, 6)),
        "volatility": _finite(round(volatility, 6)),
        "sharpe": _finite(round(sharpe, 4)) if sharpe is not None else None,
        "calmar": _finite(round(calmar, 4)) if calmar is not None else None,
    }


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < MIN_CORR_OVERLAP or n != len(ys):
        return None
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    cov = 0.0
    var_x = 0.0
    var_y = 0.0
    for x, y in zip(xs, ys, strict=True):
        dx = x - mean_x
        dy = y - mean_y
        cov += dx * dy
        var_x += dx * dx
        var_y += dy * dy
    denom = math.sqrt(var_x * var_y)
    if denom <= 1e-15:
        return None
    return max(-1.0, min(1.0, cov / denom))


def _resolve_weights(
    strategy_ids: list[str],
    returns_by_id: dict[str, list[float]],
    allocation_mode: AllocationMode,
    weights: dict[str, float] | None,
) -> dict[str, float]:
    n = len(strategy_ids)
    if allocation_mode == "equal":
        return {sid: 1.0 / n for sid in strategy_ids}

    if allocation_mode == "fixed":
        if not isinstance(weights, dict):
            raise ValueError("固定权重模式必须为每个有效策略提供正数权重")
        raw: dict[str, float] = {}
        for sid in strategy_ids:
            w = _finite(weights.get(sid))
            if w is None or w <= 0:
                raise ValueError(f"策略 {sid} 缺少有效的正数权重")
            raw[sid] = w
        total = sum(raw.values())
        if total <= 0:
            raise ValueError("固定权重之和必须大于 0")
        return {sid: raw[sid] / total for sid in strategy_ids}

    if allocation_mode == "risk_parity":
        inv_vols: dict[str, float | None] = {}
        positive_inv_vols: list[float] = []
        for sid in strategy_ids:
            rets = returns_by_id[sid]
            vol = statistics.stdev(rets) if len(rets) >= 2 else 0.0
            if vol > 1e-9:
                iv = 1.0 / vol
                inv_vols[sid] = iv
                positive_inv_vols.append(iv)
            else:
                inv_vols[sid] = None
        fallback = statistics.median(positive_inv_vols) if positive_inv_vols else 1.0
        raw_rp = {sid: (inv_vols[sid] if inv_vols[sid] is not None else fallback) for sid in strategy_ids}
        total = sum(raw_rp.values())
        return {sid: raw_rp[sid] / total for sid in strategy_ids}

    raise ValueError(f"不支持的权重模式: {allocation_mode}")


def combine_strategy_results(
    members: list[dict[str, Any]],
    *,
    allocation_mode: AllocationMode = "equal",
    weights: dict[str, float] | None = None,
    initial_capital: float = 1_000_000.0,
) -> dict[str, Any]:
    """Deterministically merge >=2 strategy equity curves into a portfolio backtest result."""
    if initial_capital <= 0 or not math.isfinite(initial_capital):
        raise ValueError("初始资金必须为正数")

    parsed_members: list[dict[str, Any]] = []
    all_dates_set: set[str] = set()
    for m in members:
        sid = str(m.get("strategy_id") or "").strip()
        if not sid:
            continue
        pts = _extract_curve_points(m.get("equity_curve"))
        if len(pts) < 2:
            continue
        first_val = pts[0][1]
        nav_map = {d: (v / first_val) for d, v, _ in pts}
        exp_map = {d: e for d, _, e in pts}
        all_dates_set.update(nav_map.keys())
        parsed_members.append({
            "strategy_id": sid,
            "strategy_name": str(m.get("strategy_name") or sid),
            "nav_map": nav_map,
            "exp_map": exp_map,
            "raw_stats": dict(m.get("stats") or {}),
            "trades": list(m.get("trades") or []),
        })

    if len(parsed_members) < 2:
        raise ValueError("至少需要 2 个具有有效净值曲线（>=2 个交易日）的策略才能进行组合回测")

    dates = sorted(all_dates_set)
    strategy_ids = [m["strategy_id"] for m in parsed_members]
    labels = [m["strategy_name"] for m in parsed_members]

    aligned_navs: dict[str, list[float]] = {}
    aligned_exps: dict[str, list[float]] = {}
    returns_by_id: dict[str, list[float]] = {}
    active_dates_by_id: dict[str, set[str]] = {}

    for m in parsed_members:
        sid = m["strategy_id"]
        nav_map = m["nav_map"]
        exp_map = m["exp_map"]
        last_nav = 1.0
        nav_list: list[float] = []
        exp_list: list[float] = []
        active: set[str] = set()
        for d in dates:
            if d in nav_map:
                last_nav = nav_map[d]
                exp_list.append(exp_map[d])
                active.add(d)
            else:
                exp_list.append(0.0)
            nav_list.append(last_nav)
        aligned_navs[sid] = nav_list
        aligned_exps[sid] = exp_list
        active_dates_by_id[sid] = active
        rets: list[float] = []
        for idx in range(1, len(nav_list)):
            prev_n = nav_list[idx - 1]
            rets.append((nav_list[idx] / prev_n - 1.0) if prev_n > 0 else 0.0)
        returns_by_id[sid] = rets

    norm_weights = _resolve_weights(strategy_ids, returns_by_id, allocation_mode, weights)

    # Daily-rebalanced portfolio curve
    portfolio_navs: list[float] = [1.0]
    portfolio_returns: list[float] = []
    portfolio_exps: list[float] = []
    for t in range(len(dates)):
        exp_t = sum(norm_weights[sid] * aligned_exps[sid][t] for sid in strategy_ids)
        portfolio_exps.append(max(0.0, min(1.0, exp_t)))
        if t > 0:
            r_t = sum(norm_weights[sid] * returns_by_id[sid][t - 1] for sid in strategy_ids)
            portfolio_returns.append(r_t)
            portfolio_navs.append(portfolio_navs[-1] * (1.0 + r_t))

    peak = portfolio_navs[0]
    portfolio_curve: list[dict[str, Any]] = []
    peak_exposure = -1.0
    peak_exposure_date: str | None = None
    for idx, d in enumerate(dates):
        nav = portfolio_navs[idx]
        if nav > peak:
            peak = nav
        dd = (nav / peak - 1.0) if peak > 0 else 0.0
        exp = portfolio_exps[idx]
        if exp > peak_exposure:
            peak_exposure = exp
            peak_exposure_date = d
        portfolio_curve.append({
            "date": d,
            "value": round(initial_capital * nav, 2),
            "drawdown": round(dd, 6),
            "exposure": round(exp, 4),
        })

    avg_exposure = sum(portfolio_exps) / len(portfolio_exps) if portfolio_exps else 0.0
    portfolio_stats = _compute_return_metrics(portfolio_navs, portfolio_returns)
    portfolio_stats["peak_exposure"] = _finite(round(max(0.0, peak_exposure), 4))
    portfolio_stats["peak_exposure_date"] = peak_exposure_date
    portfolio_stats["avg_exposure"] = _finite(round(avg_exposure, 4))

    member_summaries: list[dict[str, Any]] = []
    member_curves: dict[str, list[dict[str, Any]]] = {}
    portfolio_trades: list[dict[str, Any]] = []
    stocks_agg: dict[str, dict[str, Any]] = {}

    for m in parsed_members:
        sid = m["strategy_id"]
        sname = m["strategy_name"]
        w_i = norm_weights[sid]
        nav_list = aligned_navs[sid]
        exp_list = aligned_exps[sid]
        m_stats = _compute_return_metrics(nav_list, returns_by_id[sid])
        member_curves[sid] = [
            {"date": d, "nav": round(initial_capital * nav_list[i], 2)}
            for i, d in enumerate(dates)
        ]
        m_avg_exp = sum(exp_list) / len(exp_list) if exp_list else 0.0
        m_trades = m["trades"]
        raw_stats = m["raw_stats"]
        if m_trades:
            n_trades_val: int | None = len(m_trades)
            win_cnt = sum(1 for t in m_trades if (_finite(t.get("pnl_pct")) or 0.0) > 0)
            win_rate_val: float | None = round(win_cnt / len(m_trades), 4)
        else:
            n_trades_raw = raw_stats.get("n_trades")
            n_trades_val = int(n_trades_raw) if isinstance(n_trades_raw, (int, float)) else None
            win_rate_val = _finite(raw_stats.get("win_rate"))

        member_summaries.append({
            "strategy_id": sid,
            "strategy_name": sname,
            "weight": round(w_i, 6),
            "stats": m_stats,
            "avg_exposure": round(m_avg_exp, 4),
            "n_trades": n_trades_val,
            "win_rate": win_rate_val,
            "profit_loss_ratio": _finite(raw_stats.get("profit_loss_ratio")),
            "weighted_contribution": (
                _finite(round(w_i * (m_stats["total_return"] or 0.0), 6))
                if m_stats["total_return"] is not None
                else None
            ),
        })

        for t in m_trades:
            if not isinstance(t, dict):
                continue
            sym = str(t.get("symbol") or "").strip()
            if not sym:
                continue
            sym_name = str(t.get("name") or "").strip() or sym
            entry_date = str(t.get("entry_date") or "")[:10]
            exit_date = str(t.get("exit_date") or "")[:10]
            entry_price = _finite(t.get("entry_price"))
            exit_price = _finite(t.get("exit_price"))
            pnl_pct = _finite(t.get("pnl_pct"))
            pnl_amount = _finite(t.get("pnl_amount"))
            weighted_pnl = round(pnl_amount * w_i, 2) if pnl_amount is not None else None
            duration = _finite(t.get("duration"))
            exit_reason = str(t.get("exit_reason") or "").strip()
            holding = exit_reason in ("end_of_data", "end_of_period", "holding") or "期末" in exit_reason

            portfolio_trades.append({
                "strategy_id": sid,
                "strategy_name": sname,
                "weight": round(w_i, 4),
                "symbol": sym,
                "name": sym_name,
                "entry_date": entry_date,
                "exit_date": exit_date,
                "entry_price": entry_price,
                "exit_price": exit_price,
                "pnl_pct": pnl_pct,
                "pnl_amount": pnl_amount,
                "weighted_pnl_amount": weighted_pnl,
                "duration": int(duration) if duration is not None else None,
                "exit_reason": exit_reason,
                "holding": holding,
            })

            agg = stocks_agg.get(sym)
            if agg is None:
                agg = {
                    "symbol": sym,
                    "name": sym_name,
                    "strategies_map": {},
                    "trade_count": 0,
                    "win_count": 0,
                    "loss_count": 0,
                    "weighted_pnl_amount": 0.0,
                    "has_pnl_amount": False,
                    "pnl_pcts": [],
                    "durations": [],
                    "first_entry_date": entry_date,
                    "last_exit_date": exit_date,
                    "holding": False,
                }
                stocks_agg[sym] = agg
            elif agg["name"] == sym and sym_name != sym:
                agg["name"] = sym_name

            agg["strategies_map"][sid] = sname
            agg["trade_count"] += 1
            if pnl_pct is not None:
                if pnl_pct > 0:
                    agg["win_count"] += 1
                elif pnl_pct < 0:
                    agg["loss_count"] += 1
                agg["pnl_pcts"].append(pnl_pct)
            if weighted_pnl is not None:
                agg["weighted_pnl_amount"] += weighted_pnl
                agg["has_pnl_amount"] = True
            if duration is not None:
                agg["durations"].append(duration)
            if entry_date and (not agg["first_entry_date"] or entry_date < agg["first_entry_date"]):
                agg["first_entry_date"] = entry_date
            if exit_date and (not agg["last_exit_date"] or exit_date > agg["last_exit_date"]):
                agg["last_exit_date"] = exit_date
            if holding:
                agg["holding"] = True

    stocks_list: list[dict[str, Any]] = []
    for agg in stocks_agg.values():
        strategies_used = [
            {"strategy_id": s_id, "strategy_name": s_name}
            for s_id, s_name in agg["strategies_map"].items()
        ]
        pcts = agg["pnl_pcts"]
        durs = agg["durations"]
        tc = agg["trade_count"]
        stocks_list.append({
            "symbol": agg["symbol"],
            "name": agg["name"],
            "strategies": strategies_used,
            "strategy_count": len(strategies_used),
            "trade_count": tc,
            "win_count": agg["win_count"],
            "loss_count": agg["loss_count"],
            "win_rate": round(agg["win_count"] / tc, 4) if tc > 0 else None,
            "weighted_pnl_amount": round(agg["weighted_pnl_amount"], 2) if agg["has_pnl_amount"] else None,
            "avg_pnl_pct": round(sum(pcts) / len(pcts), 6) if pcts else None,
            "best_pnl_pct": round(max(pcts), 6) if pcts else None,
            "worst_pnl_pct": round(min(pcts), 6) if pcts else None,
            "avg_duration": round(sum(durs) / len(durs), 1) if durs else None,
            "first_entry_date": agg["first_entry_date"],
            "last_exit_date": agg["last_exit_date"],
            "holding": agg["holding"],
        })

    stocks_list.sort(
        key=lambda row: (row["weighted_pnl_amount"] is not None, row["weighted_pnl_amount"] or 0.0),
        reverse=True,
    )
    portfolio_trades.sort(key=lambda row: (row["entry_date"], row["exit_date"]), reverse=True)
    total_stocks_count = len(stocks_list)
    overlap_stocks_count = sum(1 for row in stocks_list if row["strategy_count"] >= 2)
    total_trades_count = len(portfolio_trades)

    # Improvement metrics vs average single strategy
    single_sharpes = [m["stats"]["sharpe"] for m in member_summaries if m["stats"]["sharpe"] is not None]
    single_calmars = [m["stats"]["calmar"] for m in member_summaries if m["stats"]["calmar"] is not None]
    single_dds = [m["stats"]["max_drawdown"] for m in member_summaries if m["stats"]["max_drawdown"] is not None]

    avg_single_sharpe = sum(single_sharpes) / len(single_sharpes) if single_sharpes else None
    avg_single_calmar = sum(single_calmars) / len(single_calmars) if single_calmars else None
    avg_single_dd = sum(single_dds) / len(single_dds) if single_dds else None
    worst_single_dd = min(single_dds) if single_dds else None

    p_sharpe = portfolio_stats["sharpe"]
    p_calmar = portfolio_stats["calmar"]
    p_dd = portfolio_stats["max_drawdown"]

    improvement = {
        "avg_single_sharpe": _finite(round(avg_single_sharpe, 4)) if avg_single_sharpe is not None else None,
        "sharpe_improvement": (
            _finite(round(p_sharpe - avg_single_sharpe, 4))
            if p_sharpe is not None and avg_single_sharpe is not None
            else None
        ),
        "avg_single_calmar": _finite(round(avg_single_calmar, 4)) if avg_single_calmar is not None else None,
        "calmar_improvement": (
            _finite(round(p_calmar - avg_single_calmar, 4))
            if p_calmar is not None and avg_single_calmar is not None
            else None
        ),
        "avg_single_max_drawdown": _finite(round(avg_single_dd, 6)) if avg_single_dd is not None else None,
        "worst_single_max_drawdown": _finite(round(worst_single_dd, 6)) if worst_single_dd is not None else None,
        # Positive drawdown_improvement means portfolio drawdown is LESS negative (smaller drawdown) than avg single.
        "drawdown_improvement": (
            _finite(round(p_dd - avg_single_dd, 6))
            if p_dd is not None and avg_single_dd is not None
            else None
        ),
    }

    # Pairwise Pearson correlation matrix on overlapping daily returns
    n = len(strategy_ids)
    matrix: list[list[float | None]] = [[None] * n for _ in range(n)]
    pair_counts: list[list[int]] = [[0] * n for _ in range(n)]
    high_corr_pairs: list[dict[str, Any]] = []

    return_dates = dates[1:]
    for i in range(n):
        sid_i = strategy_ids[i]
        rets_i = returns_by_id[sid_i]
        active_i = active_dates_by_id[sid_i]
        matrix[i][i] = 1.0
        pair_counts[i][i] = len([idx for idx, d in enumerate(return_dates) if d in active_i])
        for j in range(i + 1, n):
            sid_j = strategy_ids[j]
            rets_j = returns_by_id[sid_j]
            active_j = active_dates_by_id[sid_j]
            xs: list[float] = []
            ys: list[float] = []
            for idx, d in enumerate(return_dates):
                if d in active_i and d in active_j:
                    xs.append(rets_i[idx])
                    ys.append(rets_j[idx])
            pair_counts[i][j] = len(xs)
            pair_counts[j][i] = len(xs)
            rho = _pearson(xs, ys)
            rho_rounded = _finite(round(rho, 4)) if rho is not None else None
            matrix[i][j] = rho_rounded
            matrix[j][i] = rho_rounded
            if rho_rounded is not None and abs(rho_rounded) >= HIGH_CORR_THRESHOLD:
                high_corr_pairs.append({
                    "a_id": sid_i,
                    "a_name": labels[i],
                    "b_id": sid_j,
                    "b_name": labels[j],
                    "correlation": rho_rounded,
                    "overlap_days": len(xs),
                })

    high_corr_pairs.sort(key=lambda item: abs(item["correlation"]), reverse=True)

    off_diag_corrs: list[float] = []
    for i in range(n):
        for j in range(i + 1, n):
            val = matrix[i][j]
            if val is not None:
                off_diag_corrs.append(val)
    avg_pairwise_corr = (
        _finite(round(sum(off_diag_corrs) / len(off_diag_corrs), 4))
        if off_diag_corrs
        else None
    )
    if avg_pairwise_corr is not None and avg_pairwise_corr >= 0.70:
        div_level = "high_overlap"
        div_advice = (
            f"所选策略平均相关性偏高（r={avg_pairwise_corr:.2f}），资金分散效果有限，"
            "建议混搭不同风格（如趋势突破、低波红利、回调反转）。"
        )
    elif avg_pairwise_corr is not None and avg_pairwise_corr >= 0.40:
        div_level = "moderate"
        div_advice = (
            f"所选策略相关性中等（r={avg_pairwise_corr:.2f}），具备一定分散效果；"
            "可进一步补充低相关因子或防守型策略降低回撤。"
        )
    elif avg_pairwise_corr is not None:
        div_level = "good"
        div_advice = f"所选策略相关性较低（r={avg_pairwise_corr:.2f}），组合具备较好的风险分散效果。"
    else:
        div_level = "unknown"
        div_advice = "重叠交易日不足，暂无法准确评估组合相关性。"

    return _sanitize_json({
        "allocation_mode": allocation_mode,
        "initial_capital": float(initial_capital),
        "start": dates[0],
        "end": dates[-1],
        "trading_days": len(dates),
        "portfolio_curve": portfolio_curve,
        "member_curves": member_curves,
        "members": member_summaries,
        "stats": portfolio_stats,
        "improvement": improvement,
        "correlation": {
            "labels": labels,
            "strategy_ids": strategy_ids,
            "matrix": matrix,
            "pair_counts": pair_counts,
            "high_corr_pairs": high_corr_pairs,
        },
        "diversification": {
            "avg_pairwise_corr": avg_pairwise_corr,
            "overlap_stocks_count": overlap_stocks_count,
            "total_stocks_count": total_stocks_count,
            "level": div_level,
            "advice": div_advice,
        },
        "stocks": stocks_list[:300],
        "trades": portfolio_trades[:500],
        "total_stocks_count": total_stocks_count,
        "overlap_stocks_count": overlap_stocks_count,
        "total_trades_count": total_trades_count,
    })


def run_portfolio_backtest(
    service: StrategyBacktestService,
    config: PortfolioBacktestConfig,
) -> dict[str, Any]:
    """Run member strategy backtests (with shared matrix fast path) and combine them."""
    started = time.perf_counter()
    run_id = f"pf_{uuid.uuid4().hex[:12]}"

    deduped_ids = list(dict.fromkeys(s.strip() for s in config.strategy_ids if s and s.strip()))
    if len(deduped_ids) < 2:
        raise ValueError("组合回测至少需要选择 2 个策略")
    if len(deduped_ids) > 12:
        raise ValueError("单次组合回测最多支持 12 个策略")

    strategy_engine = service.strategy_engine
    targets: list[tuple[str, Any, dict[str, Any]]] = []
    failed: list[dict[str, Any]] = []
    for sid in deduped_ids:
        try:
            strat = strategy_engine.get(sid)
        except ValueError:
            failed.append({"strategy_id": sid, "strategy_name": sid, "error": "策略不存在"})
            continue
        meta = dict(getattr(strat, "meta", None) or {})
        name = str(meta.get("name") or sid)
        if getattr(strat, "execution_backend", "") == "minute_filter":
            failed.append({
                "strategy_id": sid,
                "strategy_name": name,
                "error": "分钟策略暂不支持合并到日线组合回测",
            })
            continue
        targets.append((sid, strat, meta))

    if len(targets) < 2:
        reasons = "；".join(f"{f['strategy_name']}: {f['error']}" for f in failed) or "有效策略不足 2 个"
        raise ValueError(f"无法执行组合回测（有效策略不足 2 个）：{reasons}")

    result_policy = BacktestResultPolicy(
        include_monte_carlo=False,
        include_curves=True,
        include_trades=True,
        include_per_symbol_stats=False,
        include_return_distribution=False,
        include_benchmark=True,
        include_strategy_info=True,
    )

    # Attempt shared-matrix prewarm across >= 2 matrix_native strategies (mirrors history_batch.py)
    shared_market = None
    shared_compute_cache = None
    shared_cache_cm = None
    if hasattr(service, "prepare_matrix_optimization") and hasattr(service.engine, "load_market_data_matrix_for_backtest"):
        try:
            from app.backtest.matrix import MatrixComputeCache
            from app.backtest.strategy import StrategyDependencyResolver, history_load_start
            from app.config import settings as _settings

            resolver = StrategyDependencyResolver(strategy_engine)
            plans = []
            max_fwd = 5
            for _sid, strat, _meta in targets:
                if getattr(strat, "execution_backend", "") != "matrix_native":
                    continue
                if getattr(strat, "matrix_strategy", None) is None:
                    continue
                params = strategy_engine.resolve_params(strat, {})
                plans.append(
                    resolver.resolve(
                        strat,
                        params=params,
                        basic_filter=dict(getattr(strat, "basic_filter", None) or {}),
                        entry_signals=[],
                        exit_signals=[],
                        overrides={},
                        minute_fill=False,
                        asset_type=config.asset_type,
                    )
                )
                mh = getattr(strat, "max_hold_days", None)
                if mh:
                    max_fwd = max(max_fwd, int(mh))
            if len(plans) >= 2:
                merged_plan = _merge_resolved_feature_plans(plans)
                load_start = history_load_start(
                    service.engine, config.start, config.asset_type, merged_plan.warmup_bars
                )
                cache_profile = build_matrix_cache_profile(
                    strategy_engine,
                    config.asset_type,
                    requested_plan=merged_plan,
                    requested_forward_bars=max_fwd,
                    max_disk_bytes=_settings.backtest_matrix_cache_max_mb * 1024 * 1024,
                )
                cov_start = history_load_start(
                    service.engine, config.start, config.asset_type, cache_profile.warmup_bars
                )
                cov_end = config.end + timedelta(days=(cache_profile.forward_bars + 5) * 2)
                basis_opts = {"price_basis": config.price_basis} if config.price_basis == "hfq" else {}
                shared_market = service.engine.load_market_data_matrix_for_backtest(
                    config.symbols if config.symbols else None,
                    load_start,
                    config.end,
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
        except Exception:  # noqa: BLE001 — fall back to per-strategy execution
            if shared_cache_cm is not None:
                shared_cache_cm.__exit__(None, None, None)
                shared_cache_cm = None
            if shared_compute_cache is not None:
                shared_compute_cache.close()
                shared_compute_cache = None
            shared_market = None

    valid_members: list[dict[str, Any]] = []
    benchmark_curve: list[dict[str, Any]] = []
    try:
        for sid, strat, meta in targets:
            name = str(meta.get("name") or sid)
            scfg = StrategyBacktestConfig(
                strategy_id=sid,
                symbols=config.symbols if config.symbols else None,
                start=config.start,
                end=config.end,
                matching=config.matching,
                entry_fill=config.matching,
                exit_fill=config.matching,
                fees_pct=config.fees_pct,
                slippage_bps=config.slippage_bps,
                max_positions=config.max_positions,
                initial_capital=config.initial_capital,
                asset_type=config.asset_type,
                price_basis=config.price_basis,
            )
            try:
                prepared_target = None
                if shared_market is not None and getattr(strat, "execution_backend", "") == "matrix_native":
                    try:
                        prepared_target = service.prepare_matrix_optimization(
                            [scfg],
                            market_data_override=shared_market,
                            compute_cache_override=shared_compute_cache,
                        )
                    except Exception:  # noqa: BLE001
                        prepared_target = None
                run_kwargs: dict[str, Any] = {"result_policy": result_policy}
                if prepared_target is not None:
                    run_kwargs["prepared"] = prepared_target
                res = service.run(scfg, **run_kwargs)
                if res.error:
                    failed.append({"strategy_id": sid, "strategy_name": name, "error": str(res.error)})
                    continue
                if len(res.equity_curve or []) < 2:
                    failed.append({
                        "strategy_id": sid,
                        "strategy_name": name,
                        "error": "在指定区间内净值曲线点数不足",
                    })
                    continue
                if not benchmark_curve and res.benchmark_curve:
                    benchmark_curve = list(res.benchmark_curve)
                valid_members.append({
                    "strategy_id": sid,
                    "strategy_name": name,
                    "equity_curve": res.equity_curve,
                    "stats": res.stats,
                    "trades": list(res.trades or []),
                })
            except Exception as exc:  # noqa: BLE001
                failed.append({"strategy_id": sid, "strategy_name": name, "error": str(exc)})
    finally:
        if shared_cache_cm is not None:
            shared_cache_cm.__exit__(None, None, None)
        if shared_compute_cache is not None:
            shared_compute_cache.close()

    if len(valid_members) < 2:
        reasons = "；".join(f"{f['strategy_name']}: {f['error']}" for f in failed[:6])
        raise ValueError(f"组合回测有效策略不足 2 个：{reasons}")

    # Fill missing stock names from repository name map (batch single lookup)
    missing_name_syms = sorted({
        str(t.get("symbol") or "").strip()
        for m in valid_members
        for t in m.get("trades") or []
        if isinstance(t, dict)
        and t.get("symbol")
        and not str(t.get("name") or "").strip()
    })
    if missing_name_syms:
        repo = getattr(service.engine, "repo", None)
        if repo is not None and hasattr(repo, "get_name_map"):
            try:
                name_map = repo.get_name_map(missing_name_syms) or {}
                for m in valid_members:
                    for t in m.get("trades") or []:
                        if isinstance(t, dict) and not str(t.get("name") or "").strip():
                            sym = str(t.get("symbol") or "").strip()
                            if name_map.get(sym):
                                t["name"] = str(name_map[sym])
            except Exception:  # noqa: BLE001
                pass

    combined = combine_strategy_results(
        valid_members,
        allocation_mode=config.allocation_mode,
        weights=config.weights,
        initial_capital=config.initial_capital,
    )
    combined["run_id"] = run_id
    combined["failed_strategies"] = failed
    combined["benchmark_curve"] = benchmark_curve
    combined["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return _sanitize_json(combined)
