"""A/B regime-segmented backtest & overfit diagnostics for AI Trade Analysis Phase 2."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from app.services import regime_builder

_STATS_KEYS = (
    "total_return",
    "annual_return",
    "max_drawdown",
    "sharpe",
    "sortino",
    "calmar",
    "win_rate",
    "profit_factor",
    "n_trades",
    "avg_pnl",
)

_STRONG_STATES = frozenset({"strong", "lean_strong", "bull", "offensive"})
_WEAK_STATES = frozenset({"weak", "lean_weak", "bear", "defensive", "panic"})


def _bucket_regime(raw_state: str | None) -> str:
    s = (raw_state or "").strip().lower()
    if s in _STRONG_STATES:
        return "strong"
    if s in _WEAK_STATES:
        return "weak"
    return "neutral" if s in {"range", "neutral", "sideways", "balanced"} else "unknown"


def _load_regime_map(data_dir: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        rows = regime_builder.load_regime_history(data_dir)
    except Exception:  # noqa: BLE001
        return out
    for row in rows.iter_rows(named=True):
        if not isinstance(row, dict):
            continue
        day = str(row.get("date") or row.get("trade_date") or "")[:10]
        state = str(row.get("state") or row.get("regime") or "")
        if day:
            out[day] = _bucket_regime(state)
    return out


def _trade_pnl_pct(trade: dict[str, Any]) -> float | None:
    for key in ("pnl_pct", "return_pct"):
        val = trade.get(key)
        if isinstance(val, (int, float)):
            return float(val)
    realized = trade.get("realized_pnl_pct")
    if isinstance(realized, (int, float)):
        return float(realized) / 100.0  # imported fill reports use percentage points
    pnl = trade.get("pnl_amount", trade.get("pnl"))
    cost = trade.get("cost") or trade.get("entry_value")
    if isinstance(pnl, (int, float)) and isinstance(cost, (int, float)) and cost != 0:
        return float(pnl) / float(cost)
    return None


def _trade_pnl_abs(trade: dict[str, Any]) -> float:
    for key in ("pnl_amount", "pnl", "realized_pnl", "profit"):
        val = trade.get(key)
        if isinstance(val, (int, float)):
            return float(val)
    return 0.0


def _trade_entry_date(trade: dict[str, Any]) -> str:
    for key in ("entry_date", "buy_date", "open_date", "date"):
        val = str(trade.get(key) or "")[:10]
        if len(val) == 10:
            return val
    return ""


def _summarize_trade_group(trades: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(trades)
    if n == 0:
        return {
            "n_trades": 0,
            "win_rate_pct": None,
            "avg_pnl_pct": None,
            "total_pnl_pct": None,
        }
    pcts = [p for t in trades if (p := _trade_pnl_pct(t)) is not None]
    wins = sum(1 for t in trades if (_trade_pnl_abs(t) > 0 or ((_trade_pnl_pct(t) or 0) > 0)))
    # The native worker serializes pnl_pct as a ratio, regardless of magnitude.
    norm_pcts = [p * 100.0 for p in pcts]
    return {
        "n_trades": n,
        "win_rate_pct": round((wins / n) * 100.0, 1),
        "avg_pnl_pct": round(sum(norm_pcts) / len(norm_pcts), 2) if norm_pcts else None,
        "total_pnl_pct": round(sum(norm_pcts), 2) if norm_pcts else None,
    }


def analyze_strategy_backtest_result(
    raw_result: dict[str, Any],
    regime_map: dict[str, str],
    *,
    dsr: dict[str, Any] | None = None,
    orthogonality: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute regime-segmented metrics and basic overfit/concentration warnings."""
    raw_stats = raw_result.get("stats") or {}
    stats = {k: raw_stats.get(k) for k in _STATS_KEYS if k in raw_stats}
    trades = [t for t in (raw_result.get("trades") or []) if isinstance(t, dict)]

    # 3-regime breakdown
    buckets: dict[str, list[dict[str, Any]]] = {"strong": [], "neutral": [], "weak": []}
    unclassified = 0
    for t in trades:
        reg = regime_map.get(_trade_entry_date(t))
        if reg in buckets:
            buckets[reg].append(t)
        else:
            unclassified += 1
    by_regime = {reg: {"regime": reg, **_summarize_trade_group(items)} for reg, items in buckets.items()}

    # Top-3 profit concentration
    pos_pnls = sorted((_trade_pnl_abs(t) for t in trades if _trade_pnl_abs(t) > 0), reverse=True)
    total_pos = sum(pos_pnls)
    top3_share = round((sum(pos_pnls[:3]) / total_pos) * 100.0, 1) if total_pos > 0 else None

    # Chronological 70% IS / 30% OOS split
    sorted_trades = sorted(trades, key=_trade_entry_date)
    split_idx = int(len(sorted_trades) * 0.7)
    is_summary = _summarize_trade_group(sorted_trades[:split_idx])
    oos_summary = _summarize_trade_group(sorted_trades[split_idx:])
    retention = None
    if is_summary["win_rate_pct"] and oos_summary["win_rate_pct"] is not None:
        retention = round(oos_summary["win_rate_pct"] / is_summary["win_rate_pct"], 2)

    overfit_warnings: list[str] = []
    if unclassified:
        overfit_warnings.append(f"{unclassified} 笔缺少入场日市场阶段，不计入分阶段统计。")
    if len(trades) < 20:
        overfit_warnings.append(f"成交样本仅 {len(trades)} 笔（<20），统计显著性偏低。")
    if top3_share is not None and top3_share > 60.0:
        overfit_warnings.append(f"前 3 笔盈利交易贡献了 {top3_share}% 的总盈利，收益高度集中。")
    if (
        is_summary["avg_pnl_pct"] is not None
        and oos_summary["avg_pnl_pct"] is not None
        and is_summary["avg_pnl_pct"] > 0
        and oos_summary["avg_pnl_pct"] < 0
    ):
        overfit_warnings.append("样本内平均盈利为正，但样本外（后 30% 时间段）转为亏损，疑似过拟合。")
    if isinstance(dsr, dict):
        dsr_prob = dsr.get("dsr_probability")
        n_trials = int(dsr.get("n_trials") or 0)
        if n_trials >= 2 and isinstance(dsr_prob, (int, float)) and dsr_prob < 0.70:
            overfit_warnings.append(
                f"经累计试错校正后 DSR 显著性偏低（{dsr_prob:.2f}, N={n_trials}），存在多重检验过拟合风险。"
            )

    return {
        "stats": stats,
        "by_regime": by_regime,
        "top3_profit_share_pct": top3_share,
        "oos_split": {
            "is_trades": is_summary["n_trades"],
            "is_win_rate_pct": is_summary["win_rate_pct"],
            "is_avg_pnl_pct": is_summary["avg_pnl_pct"],
            "oos_trades": oos_summary["n_trades"],
            "oos_win_rate_pct": oos_summary["win_rate_pct"],
            "oos_avg_pnl_pct": oos_summary["avg_pnl_pct"],
            "win_rate_retention_ratio": retention,
        },
        "dsr": dsr,
        "orthogonality": orthogonality,
        "overfit_warnings": overfit_warnings,
    }


def run_single_strategy_backtest(
    data_dir: Path,
    strategy_id: str,
    *,
    start: str,
    end: str,
    entry_fill: str = "close_t",
    exit_fill: str = "close_t",
    max_positions: int = 5,
    initial_capital: float = 100_000.0,
) -> dict[str, Any]:
    from app.backtest.strategy import StrategyBacktestConfig
    from app.backtest.worker import make_worker_task, run_worker_task
    from app.services.heavy_job_limiter import shared_heavy_job_limiter

    cfg = StrategyBacktestConfig(
        strategy_id=strategy_id,
        symbols=None,
        start=date.fromisoformat(start),
        end=date.fromisoformat(end),
        entry_fill=entry_fill,
        exit_fill=exit_fill,
        matching=entry_fill,
        max_positions=max_positions,
        initial_capital=initial_capital,
        asset_type="stock",
    )
    with shared_heavy_job_limiter.slot("normal"):
        task = make_worker_task("backtest", Path(data_dir), cfg)
        result = run_worker_task(task)
    if result.get("error"):
        raise ValueError(f"策略 {strategy_id} 回测失败: {result['error']}")
    return result


def _delta(opt_val: Any, base_val: Any) -> float | None:
    if isinstance(opt_val, (int, float)) and isinstance(base_val, (int, float)):
        return round(float(opt_val) - float(base_val), 4)
    return None


def run_ab_regime_backtest(
    data_dir: Path,
    *,
    faithful_strategy_id: str,
    optimized_strategy_id: str,
    start: str,
    end: str,
    entry_fill: str = "close_t",
    exit_fill: str = "close_t",
    max_positions: int = 5,
    initial_capital: float = 100_000.0,
) -> dict[str, Any]:
    """Run faithful vs optimized strategies and return regime & overfit comparison."""
    regime_map = _load_regime_map(data_dir)
    base_raw = run_single_strategy_backtest(
        data_dir,
        faithful_strategy_id,
        start=start,
        end=end,
        entry_fill=entry_fill,
        exit_fill=exit_fill,
        max_positions=max_positions,
        initial_capital=initial_capital,
    )
    opt_raw = run_single_strategy_backtest(
        data_dir,
        optimized_strategy_id,
        start=start,
        end=end,
        entry_fill=entry_fill,
        exit_fill=exit_fill,
        max_positions=max_positions,
        initial_capital=initial_capital,
    )
    def _record_and_dsr(sid: str, raw: dict[str, Any]) -> dict[str, Any] | None:
        eq = raw.get("equity_curve")
        if not eq:
            return None
        try:
            from app.backtest import research_ledger
            from app.backtest.diagnostics import compute_daily_return_moments

            st = raw.get("stats") or {}
            n_obs, skew, kurt = compute_daily_return_moments(eq)
            research_ledger.record_experiment(
                data_dir,
                strategy_id=sid,
                source="trade_ai_analysis",
                config={
                    "start": start,
                    "end": end,
                    "entry_fill": entry_fill,
                    "exit_fill": exit_fill,
                    "max_positions": max_positions,
                    "initial_capital": initial_capital,
                },
                n_trials_added=1,
                sharpe=st.get("sharpe"),
                total_return=st.get("total_return"),
                max_drawdown=st.get("max_drawdown"),
                n_trades=st.get("n_trades") or st.get("total_trades"),
                n_obs=n_obs,
                entry_fill=entry_fill,
                exit_fill=exit_fill,
                start=start,
                end=end,
            )
            summary = research_ledger.summarize_strategy_ledger(
                data_dir,
                sid,
                current_sharpe=st.get("sharpe"),
                n_obs=n_obs,
                skewness=skew,
                kurtosis=kurt,
            )
            return summary.get("dsr")
        except Exception:  # noqa: BLE001
            return None

    base_dsr = _record_and_dsr(faithful_strategy_id, base_raw)
    opt_dsr = _record_and_dsr(optimized_strategy_id, opt_raw)

    pair_orthogonality: dict[str, Any] | None = None
    try:
        from app.backtest.orthogonality import (
            compute_pairwise_orthogonality,
            equity_curve_to_daily_returns,
            extract_traded_symbols,
        )

        base_rets = equity_curve_to_daily_returns(base_raw.get("equity_curve"))
        opt_rets = equity_curve_to_daily_returns(opt_raw.get("equity_curve"))
        if base_rets and opt_rets:
            pair_orthogonality = compute_pairwise_orthogonality(
                opt_rets,
                base_rets,
                target_symbols=extract_traded_symbols(opt_raw.get("trades")),
                peer_symbols=extract_traded_symbols(base_raw.get("trades")),
            )
    except Exception:  # noqa: BLE001
        pair_orthogonality = None

    faithful = analyze_strategy_backtest_result(base_raw, regime_map, dsr=base_dsr)
    optimized = analyze_strategy_backtest_result(
        opt_raw, regime_map, dsr=opt_dsr, orthogonality=pair_orthogonality
    )
    if isinstance(pair_orthogonality, dict):
        p_corr = pair_orthogonality.get("pearson_corr")
        r_sr = pair_orthogonality.get("residual_sharpe")
        if (
            isinstance(p_corr, (int, float))
            and p_corr >= 0.90
            and (r_sr is None or r_sr <= 0.20)
        ):
            optimized["overfit_warnings"].append(
                f"AI 优化版与原习惯版日收益高度同质（相关 {p_corr:.2f}），独立增量 Alpha 有限。"
            )
    deltas = {
        k: _delta(optimized["stats"].get(k), faithful["stats"].get(k))
        for k in ("total_return", "sharpe", "max_drawdown", "win_rate", "profit_factor", "n_trades")
    }
    return {
        "start": start,
        "end": end,
        "entry_fill": entry_fill,
        "exit_fill": exit_fill,
        "faithful_strategy_id": faithful_strategy_id,
        "optimized_strategy_id": optimized_strategy_id,
        "faithful": faithful,
        "optimized": optimized,
        "pair_orthogonality": pair_orthogonality,
        "deltas": deltas,
    }
