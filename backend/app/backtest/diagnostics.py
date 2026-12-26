"""策略回测通用防过拟合诊断计算：日收益矩估计与收益集中度/逐年拆解。

供正式回测接口（`/api/backtest/strategy/run` & `/strategy/stream`）与
「防过拟合验证实验室」（`/api/custom/overfit-lab`）共同复用。
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np


def _finite(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def compute_daily_return_moments(
    equity_curve: list[dict] | None,
) -> tuple[int | None, float | None, float | None]:
    """从净值曲线计算 `(n_obs, skewness, kurtosis)`（kurtosis 为原始峰度，正态=3）。"""
    vals: list[float] = []
    for pt in equity_curve or []:
        if not isinstance(pt, dict):
            continue
        v = _finite(pt.get("value"))
        if v is not None and v > 0:
            vals.append(v)
    if len(vals) < 6:
        return (len(vals) or None), None, None
    arr = np.asarray(vals, dtype=np.float64)
    rets = np.diff(arr) / arr[:-1]
    rets = rets[np.isfinite(rets)]
    n = int(rets.size)
    if n < 5:
        return n or None, None, None
    std = float(np.std(rets, ddof=0))
    if std <= 1e-12:
        return n, 0.0, 3.0
    z = (rets - float(np.mean(rets))) / std
    skew = float(np.mean(z ** 3))
    kurt = float(np.mean(z ** 4))
    return n, _finite(skew), _finite(kurt)


def compute_return_concentration(
    trades: list[dict] | None,
    equity_curve: list[dict] | None,
    initial_capital: float,
) -> dict[str, Any]:
    """收益集中度与逐年表现拆解。"""
    clean_trades = [t for t in (trades or []) if isinstance(t, dict)]
    pnls = sorted(
        [float(v) for t in clean_trades if (v := _finite(t.get("pnl_amount"))) is not None],
        reverse=True,
    )
    total_pnl = sum(pnls) if pnls else 0.0
    pnl_ex_top3_trades = sum(pnls[3:]) if len(pnls) > 3 else 0.0
    top5_cnt = max(1, math.ceil(len(pnls) * 0.05)) if pnls else 0
    pnl_ex_top5pct_trades = sum(pnls[top5_cnt:]) if len(pnls) > top5_cnt else 0.0

    by_sym: dict[str, dict[str, Any]] = {}
    for t in clean_trades:
        sym = str(t.get("symbol") or "").strip()
        if not sym:
            continue
        p = _finite(t.get("pnl_amount")) or 0.0
        rec = by_sym.setdefault(
            sym,
            {"symbol": sym, "name": str(t.get("name") or sym), "pnl": 0.0, "n_trades": 0},
        )
        rec["pnl"] += p
        rec["n_trades"] += 1
    sym_rows = sorted(by_sym.values(), key=lambda r: r["pnl"], reverse=True)
    top3_syms = sym_rows[:3]
    top3_sym_pnl = sum(r["pnl"] for r in top3_syms)
    pnl_ex_top3_syms = total_pnl - top3_sym_pnl

    top3_trades_share = (sum(pnls[:3]) / total_pnl) if total_pnl > 0 and pnls else None
    top3_syms_share = (top3_sym_pnl / total_pnl) if total_pnl > 0 and top3_syms else None

    # 逐月 & 逐年曲线拆解
    yearly_pts: dict[str, list[float]] = {}
    monthly_pts: dict[str, list[float]] = {}
    for pt in equity_curve or []:
        if not isinstance(pt, dict):
            continue
        d = str(pt.get("date") or "")[:10]
        v = _finite(pt.get("value"))
        if len(d) >= 7 and v is not None and v > 0:
            yearly_pts.setdefault(d[:4], []).append(v)
            monthly_pts.setdefault(d[:7], []).append(v)

    trades_by_year: dict[str, int] = {}
    for t in clean_trades:
        ed = str(t.get("exit_date") or t.get("entry_date") or "")[:4]
        if len(ed) == 4:
            trades_by_year[ed] = trades_by_year.get(ed, 0) + 1

    yearly_breakdown: list[dict[str, Any]] = []
    prev_end = initial_capital if initial_capital > 0 else None
    for yr in sorted(yearly_pts):
        vals = yearly_pts[yr]
        base = prev_end if (prev_end is not None and prev_end > 0) else vals[0]
        end_v = vals[-1]
        yr_ret = (end_v / base - 1.0) if base > 0 else None
        arr = np.asarray([base, *vals], dtype=np.float64)
        peaks = np.maximum.accumulate(arr)
        dds = (arr - peaks) / peaks
        yr_dd = float(np.min(dds)) if dds.size else None
        rets = np.diff(arr) / arr[:-1]
        rets = rets[np.isfinite(rets)]
        if rets.size >= 5 and np.std(rets, ddof=1) > 1e-12:
            yr_sr = float(np.mean(rets) / np.std(rets, ddof=1) * math.sqrt(252.0))
        else:
            yr_sr = None
        yearly_breakdown.append({
            "year": yr,
            "total_return": round(yr_ret, 4) if yr_ret is not None else None,
            "sharpe": round(yr_sr, 4) if yr_sr is not None else None,
            "max_drawdown": round(yr_dd, 4) if yr_dd is not None else None,
            "n_trades": trades_by_year.get(yr, 0),
        })
        prev_end = end_v

    best_month = None
    best_month_ret = None
    prev_m = initial_capital if initial_capital > 0 else None
    for ym in sorted(monthly_pts):
        vals = monthly_pts[ym]
        base = prev_m if (prev_m is not None and prev_m > 0) else vals[0]
        mr = (vals[-1] / base - 1.0) if base > 0 else None
        if mr is not None and (best_month_ret is None or mr > best_month_ret):
            best_month = ym
            best_month_ret = mr
        prev_m = vals[-1]

    return {
        "total_pnl": round(total_pnl, 2),
        "n_trades": len(pnls),
        "pnl_ex_top3_trades": round(pnl_ex_top3_trades, 2),
        "pnl_ex_top5pct_trades": round(pnl_ex_top5pct_trades, 2),
        "pnl_ex_top3_symbols": round(pnl_ex_top3_syms, 2),
        "top3_trades_share": round(top3_trades_share, 4) if top3_trades_share is not None else None,
        "top3_symbols_share": round(top3_syms_share, 4) if top3_syms_share is not None else None,
        "top3_symbols": [
            {
                "symbol": r["symbol"],
                "name": r["name"],
                "pnl": round(r["pnl"], 2),
                "n_trades": r["n_trades"],
            }
            for r in top3_syms
        ],
        "best_month": best_month,
        "best_month_return": round(best_month_ret, 4) if best_month_ret is not None else None,
        "yearly_breakdown": yearly_breakdown,
    }
