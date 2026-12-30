"""防过拟合验证实验室引擎（L2 扩展）。

通过大量随机化验证手段识别策略是否过拟合历史数据：
1. 双口径 & 3× 滑点执行压力测试（close_t/close_t vs open_t+1/open_t+1 vs 高滑点）
2. 随机时间窗口子采样（分布稳定性与正收益占比）
3. 随机股票子池子采样（标的分散度与变异系数）
4. 随机盲选安慰剂对照（Monte Carlo Placebo，同日频次随机买入 vs 真实信号 p-value / Z-score）
5. 合成零 Alpha 随机行情反证（检测策略是否在纯随机游走中仍虚高盈利）
6. 收益集中度审计 + 逐年表现拆解
7. DSR（Deflated Sharpe Ratio）与跨会话实验账本
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

import numpy as np
import polars as pl
from tivelo_backtest.legacy.simulator import (
    LegacySimulator,
    MarketMatrix,
    MatcherConfig,
    SimulationOptions,
)

from app.backtest import research_ledger
from app.backtest.matrix import (
    MatrixPipelineConfig,
    MatrixStrategyPipeline,
    build_market_data_matrix,
    build_market_matrix,
    build_market_matrix_from_signals,
)
from app.backtest.strategy import (
    BacktestResultPolicy,
    StrategyBacktestConfig,
    StrategyBacktestResult,
    StrategyBacktestService,
)
from app.strategy.scoring import effective_scoring, effective_scoring_directions

logger = logging.getLogger(__name__)

REPORTS_DIR_NAME = "overfit_lab_reports"
_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9_.-]")
_FAST_SIM_OPTS = SimulationOptions(
    include_monte_carlo=False,
    include_curves=False,
    include_trades=False,
    include_per_symbol_stats=False,
    include_return_distribution=False,
)


def _finite(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _sanitize_json(value: Any) -> Any:
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (np.floating,)):
        f = float(value)
        return f if math.isfinite(f) else None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, dict):
        return {k: _sanitize_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_json(v) for v in value]
    if isinstance(value, date):
        return value.isoformat()
    return value


def _safe_report_name(strategy_id: str) -> str:
    cleaned = _SAFE_ID_RE.sub("_", str(strategy_id or "").strip())
    return (cleaned or "unknown")[:120]


def _reports_dir(data_dir: Path) -> Path:
    return data_dir / "user_data" / REPORTS_DIR_NAME


_EVIDENCE_PROTOCOL = 2


def _project_report_version(loaded: dict) -> dict:
    if loaded.get("evidence_protocol") == _EVIDENCE_PROTOCOL:
        return loaded
    # Retain historical metrics for inspection, but never show an old certificate
    # for today's signal definitions, missingness checks or cost assumptions.
    verdict = loaded.get("verdict") or {}
    return {**loaded, "verdict": {**verdict, "historical_status": verdict.get("status"),
            "historical_score": verdict.get("score"), "status": "insufficient", "score": None,
            "summary": "历史口径报告：信号或证据规则已更新。请重新运行，本记录不能验证当前策略。"}}


def save_latest_report(data_dir: Path, strategy_id: str, report: dict[str, Any]) -> None:
    base = _reports_dir(data_dir)
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{_safe_report_name(strategy_id)}.json"
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text(
        json.dumps(_sanitize_json({"evidence_protocol": _EVIDENCE_PROTOCOL, **report}), ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    os.replace(tmp, path)


def load_latest_report(data_dir: Path, strategy_id: str) -> dict[str, Any] | None:
    path = _reports_dir(data_dir) / f"{_safe_report_name(strategy_id)}.json"
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return _project_report_version(loaded) if isinstance(loaded, dict) else None
    except (OSError, ValueError):
        return None


def list_report_summaries(data_dir: Path) -> dict[str, dict[str, Any]]:
    base = _reports_dir(data_dir)
    if not base.is_dir():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for file in base.glob("*.json"):
        try:
            loaded = json.loads(file.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                continue
            sid = str(loaded.get("strategy_id") or "")
            if not sid:
                continue
            verdict = _project_report_version(loaded).get("verdict") or {}
            cfg = loaded.get("config") or {}
            out[sid] = {
                "run_id": loaded.get("run_id"),
                "ts": loaded.get("ts"),
                "score": verdict.get("score"),
                "status": verdict.get("status"),
                "start": cfg.get("start"),
                "end": cfg.get("end"),
                "holdout_mode": cfg.get("holdout_mode"),
                "market_regime": (loaded.get("market_context") or {}).get("regime"),
            }
        except (OSError, ValueError):
            continue
    return out


@dataclass
class OverfitLabConfig:
    strategy_id: str
    start: date
    end: date
    asset_type: str = "stock"
    max_positions: int = 5
    initial_capital: float = 1_000_000.0
    commission_pct: float = 0.0002
    stamp_tax_pct: float = 0.001
    slippage_bps: float = 5.0
    price_basis: Literal["qfq", "hfq"] = "qfq"
    n_random_windows: int = 40
    n_random_universes: int = 40
    universe_subsample_ratio: float = 0.5
    n_placebo_trials: int = 60
    n_synthetic_markets: int = 20
    synthetic_stocks: int = 80
    synthetic_bars: int = 240
    enable_price_basis_audit: bool = True
    enable_orthogonality: bool = True
    max_orthogonality_peers: int = 8
    holdout_mode: Literal["respect_vault", "evaluate_holdout"] = "respect_vault"
    enable_param_perturbation: bool = True
    max_param_neighbors: int = 10
    purge_bars: int = 5
    seed: int = 42


def _config_to_dict(cfg: OverfitLabConfig) -> dict[str, Any]:
    d = asdict(cfg)
    d["start"] = cfg.start.isoformat()
    d["end"] = cfg.end.isoformat()
    return d


class _CapturingBacktestEngine:
    """轻量代理：拦截 simulate_market_matrix 记录 (MarketMatrix, MatcherConfig)，其余全部透传。"""

    def __init__(self, real_engine: Any) -> None:
        self._real = real_engine
        self.captured_matrix: MarketMatrix | None = None
        self.captured_matcher: MatcherConfig | None = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def simulate_market_matrix(
        self,
        matrix: MarketMatrix,
        config: MatcherConfig,
        progress_cb: Callable[[dict], None] | None = None,
        cancel_event: threading.Event | None = None,
        options: SimulationOptions | None = None,
    ):
        self.captured_matrix = matrix
        self.captured_matcher = config
        return self._real.simulate_market_matrix(
            matrix, config, progress_cb, cancel_event, options
        )


def _slice_optional_2d_time(arr: np.ndarray | None, t0: int, t1: int) -> np.ndarray | None:
    if arr is None:
        return None
    return np.ascontiguousarray(arr[t0:t1])


def _slice_optional_2d_cols(arr: np.ndarray | None, cols: np.ndarray) -> np.ndarray | None:
    if arr is None:
        return None
    return np.ascontiguousarray(arr[:, cols])


def _slice_signal_time(arr: np.ndarray | None, t0: int, t1: int) -> np.ndarray | None:
    if arr is None:
        return None
    sliced = np.ascontiguousarray(arr[t0:t1]).copy()
    valid = (sliced >= t0) & (sliced < t1)
    sliced[valid] -= t0
    sliced[~valid] = -1
    return sliced


def _slice_market_matrix_time(mm: MarketMatrix, t0: int, t1: int) -> MarketMatrix:
    """按交易日区间 [t0, t1) 切片 MarketMatrix，并重映射 entry/exit_signal_time 索引。"""
    entry_sig_time = _slice_signal_time(mm.entry_signal_time, t0, t1)
    exit_sig_time = _slice_signal_time(mm.exit_signal_time, t0, t1)
    entry_sliced = np.ascontiguousarray(mm.entry[t0:t1]).copy()
    exit_sliced = np.ascontiguousarray(mm.exit[t0:t1]).copy()
    if entry_sig_time is not None:
        entry_sliced[entry_sig_time < 0] = 0
    if exit_sig_time is not None:
        exit_sliced[exit_sig_time < 0] = 0
    return MarketMatrix(
        timestamps=mm.timestamps[t0:t1],
        timestamp_labels=mm.timestamp_labels[t0:t1],
        session_ids=mm.session_ids[t0:t1] if mm.session_ids is not None else None,
        symbols=mm.symbols,
        names=mm.names,
        open=np.ascontiguousarray(mm.open[t0:t1]),
        high=np.ascontiguousarray(mm.high[t0:t1]),
        low=np.ascontiguousarray(mm.low[t0:t1]),
        close=np.ascontiguousarray(mm.close[t0:t1]),
        volume=np.ascontiguousarray(mm.volume[t0:t1]),
        score=np.ascontiguousarray(mm.score[t0:t1]),
        entry=entry_sliced,
        exit=exit_sliced,
        tradable=np.ascontiguousarray(mm.tradable[t0:t1]),
        limit_up_locked=np.ascontiguousarray(mm.limit_up_locked[t0:t1]),
        limit_down_locked=np.ascontiguousarray(mm.limit_down_locked[t0:t1]),
        reference_price=_slice_optional_2d_time(mm.reference_price, t0, t1),
        entry_signal_time=entry_sig_time,
        exit_signal_time=exit_sig_time,
        entry_signal_code=_slice_optional_2d_time(mm.entry_signal_code, t0, t1),
        exit_signal_code=_slice_optional_2d_time(mm.exit_signal_code, t0, t1),
        entry_signal_ids=mm.entry_signal_ids,
        exit_signal_ids=mm.exit_signal_ids,
        entry_price=_slice_optional_2d_time(mm.entry_price, t0, t1),
        price_scale=_slice_optional_2d_time(mm.price_scale, t0, t1),
        open_sell_state=_slice_optional_2d_time(mm.open_sell_state, t0, t1),
        open_buy_state=_slice_optional_2d_time(mm.open_buy_state, t0, t1),
    )


def _slice_market_matrix_symbols(mm: MarketMatrix, cols: np.ndarray) -> MarketMatrix:
    """按股票列索引切片 MarketMatrix。"""
    sym_arr = tuple(mm.symbols[int(i)] for i in cols)
    name_arr = tuple(mm.names[int(i)] for i in cols)
    return MarketMatrix(
        timestamps=mm.timestamps,
        timestamp_labels=mm.timestamp_labels,
        session_ids=mm.session_ids,
        symbols=sym_arr,
        names=name_arr,
        open=np.ascontiguousarray(mm.open[:, cols]),
        high=np.ascontiguousarray(mm.high[:, cols]),
        low=np.ascontiguousarray(mm.low[:, cols]),
        close=np.ascontiguousarray(mm.close[:, cols]),
        volume=np.ascontiguousarray(mm.volume[:, cols]),
        score=np.ascontiguousarray(mm.score[:, cols]),
        entry=np.ascontiguousarray(mm.entry[:, cols]),
        exit=np.ascontiguousarray(mm.exit[:, cols]),
        tradable=np.ascontiguousarray(mm.tradable[:, cols]),
        limit_up_locked=np.ascontiguousarray(mm.limit_up_locked[:, cols]),
        limit_down_locked=np.ascontiguousarray(mm.limit_down_locked[:, cols]),
        reference_price=_slice_optional_2d_cols(mm.reference_price, cols),
        entry_signal_time=_slice_optional_2d_cols(mm.entry_signal_time, cols),
        exit_signal_time=_slice_optional_2d_cols(mm.exit_signal_time, cols),
        entry_signal_code=_slice_optional_2d_cols(mm.entry_signal_code, cols),
        exit_signal_code=_slice_optional_2d_cols(mm.exit_signal_code, cols),
        entry_signal_ids=mm.entry_signal_ids,
        exit_signal_ids=mm.exit_signal_ids,
        entry_price=_slice_optional_2d_cols(mm.entry_price, cols),
        price_scale=_slice_optional_2d_cols(mm.price_scale, cols),
        open_sell_state=_slice_optional_2d_cols(mm.open_sell_state, cols),
        open_buy_state=_slice_optional_2d_cols(mm.open_buy_state, cols),
    )


def _quantiles(values: Sequence[float]) -> dict[str, float | None]:
    if not values:
        return {"mean": None, "std": None, "min": None, "p5": None, "p25": None, "p50": None, "p75": None, "p95": None, "max": None}
    arr = np.asarray(values, dtype=np.float64)
    return {
        "mean": round(float(np.mean(arr)), 4),
        "std": round(float(np.std(arr, ddof=1)) if arr.size >= 2 else 0.0, 4),
        "min": round(float(np.min(arr)), 4),
        "p5": round(float(np.percentile(arr, 5)), 4),
        "p25": round(float(np.percentile(arr, 25)), 4),
        "p50": round(float(np.percentile(arr, 50)), 4),
        "p75": round(float(np.percentile(arr, 75)), 4),
        "p95": round(float(np.percentile(arr, 95)), 4),
        "max": round(float(np.max(arr)), 4),
    }


def _histogram(values: Sequence[float], bins: int = 12) -> list[dict[str, Any]]:
    if not values:
        return []
    arr = np.asarray(values, dtype=np.float64)
    vmin, vmax = float(np.min(arr)), float(np.max(arr))
    if math.isclose(vmin, vmax, rel_tol=1e-9, abs_tol=1e-9):
        return [{"x0": round(vmin - 0.01, 4), "x1": round(vmax + 0.01, 4), "count": int(arr.size)}]
    counts, edges = np.histogram(arr, bins=min(bins, max(4, int(math.sqrt(arr.size) * 2))))
    return [
        {"x0": round(float(edges[i]), 4), "x1": round(float(edges[i + 1]), 4), "count": int(counts[i])}
        for i in range(len(counts))
    ]


def _compact_stats(stats: dict[str, Any] | None) -> dict[str, Any]:
    s = stats or {}
    return {
        "total_return": _finite(s.get("total_return")),
        "annual_return": _finite(s.get("annual_return")),
        "max_drawdown": _finite(s.get("max_drawdown")),
        "sharpe": _finite(s.get("sharpe")),
        "sortino": _finite(s.get("sortino")),
        "win_rate": _finite(s.get("win_rate")),
        "profit_factor": _finite(s.get("profit_factor")),
        "n_trades": int(s.get("total_trades") or s.get("n_trades") or 0),
        "trading_days": int(s.get("trading_days") or 0),
        "final_equity": _finite(s.get("final_equity")),
    }


def _daily_returns_moments(equity_curve: list[dict] | None) -> tuple[int | None, float | None, float | None]:
    from app.backtest.diagnostics import compute_daily_return_moments

    return compute_daily_return_moments(equity_curve)


def _compute_concentration(
    trades: list[dict] | None,
    equity_curve: list[dict] | None,
    initial_capital: float,
) -> dict[str, Any]:
    from app.backtest.diagnostics import compute_return_concentration

    return compute_return_concentration(trades, equity_curve, initial_capital)


def _equal_weight_daily_returns(mm: MarketMatrix) -> np.ndarray:
    """Frictionless research index: assign tradable capital at t close, observe t+1.
    Suspended sleeves remain invested at the last mark. No clipping the realised
    tails. Missing terminal settlements still need a delisting source, not a guess.
    """
    close = np.asarray(mm.close, dtype=np.float64)
    trade = np.asarray(mm.tradable, dtype=bool)
    nt, ns = close.shape
    returns = np.zeros(nt, dtype=float)
    shares = np.zeros(ns, dtype=float)
    last = np.zeros(ns, dtype=float)
    cash = previous = 1.
    for t in range(nt):
        observed = np.isfinite(close[t]) & (close[t] > 0)
        last[observed] = close[t, observed]
        values = shares * last
        value = cash + float(values.sum())
        if t and previous > 0:
            returns[t] = value / previous - 1.
        can_trade = observed & trade[t]
        n = np.count_nonzero(can_trade)
        if n:
            liquid = cash + float(values[can_trade].sum())
            shares[can_trade] = (liquid / n) / last[can_trade]
            cash = 0.
        previous = value
    return returns


def _compute_equal_weight_benchmark(mm: MarketMatrix) -> dict[str, Any]:
    """零成本基于 MarketMatrix 计算全市场可交易等权基准日收益与市场环境分类。"""
    t_len = int(mm.close.shape[0])
    labels = [str(x)[:10] for x in mm.timestamp_labels]
    if t_len == 0:
        return {
            "labels": [],
            "daily_returns": np.zeros(0, dtype=np.float64),
            "equity": np.ones(0, dtype=np.float64),
            "total_return": 0.0,
            "annual_return": 0.0,
            "sharpe": 0.0,
            "max_drawdown": 0.0,
            "regime": "range",
            "bars": 0,
            "years_approx": 0.0,
            "is_short_sample": True,
            "sample_warning": "样本交易日不足",
        }
    daily_rets = _equal_weight_daily_returns(mm)
    eq = np.cumprod(1.0 + daily_rets)
    total_ret = float(eq[-1] - 1.0)
    years = max(1e-6, t_len / 252.0)
    ann_ret = float((max(1e-6, eq[-1])) ** (1.0 / years) - 1.0) if t_len >= 20 else total_ret
    r_slice = daily_rets[1:] if t_len >= 2 else daily_rets
    std = float(np.std(r_slice, ddof=1)) if r_slice.size >= 5 else 0.0
    sr = float(np.mean(r_slice) / std * math.sqrt(252.0)) if std > 1e-12 else 0.0
    peaks = np.maximum.accumulate(eq)
    mdd = float(np.min((eq - peaks) / np.maximum(peaks, 1e-12))) if eq.size else 0.0

    if ann_ret >= 0.12:
        regime = "bull"
    elif ann_ret <= -0.05 or total_ret <= -0.08:
        regime = "bear"
    else:
        regime = "range"

    is_short = t_len < 400
    sample_warning = None
    if is_short:
        reg_cn = "熊市下跌" if regime == "bear" else ("牛市上涨" if regime == "bull" else "震荡")
        sample_warning = (
            f"当前仅 {t_len} 个交易日（约 {years:.1f} 年），全市场等权 {total_ret:+.1%}（{reg_cn}）。"
            "单周期统计效力偏低，建议拉长至「2021起」跨牛熊验证，并用超额 Alpha / IR 与 Holdout IS-OOS 共同判断。"
        )
    return {
        "labels": labels,
        "daily_returns": daily_rets,
        "equity": eq,
        "total_return": round(total_ret, 4),
        "annual_return": round(ann_ret, 4),
        "sharpe": round(sr, 4),
        "max_drawdown": round(mdd, 4),
        "regime": regime,
        "bars": t_len,
        "years_approx": round(years, 2),
        "is_short_sample": is_short,
        "sample_warning": sample_warning,
    }


def _curve_daily_returns_aligned(
    equity_curve: list[dict] | None,
    bench_labels: list[str],
    bench_rets: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """将策略净值曲线对齐到基准日收益数组，返回 (strat_rets, aligned_bench_rets)。"""
    if not equity_curve or len(bench_labels) < 2:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)
    eq_map: dict[str, float] = {}
    for pt in equity_curve:
        if not isinstance(pt, dict):
            continue
        d = str(pt.get("date") or "")[:10]
        v = _finite(pt.get("value"))
        if d and v is not None and v > 0:
            eq_map[d] = v
    if len(eq_map) < 2:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)
    s_list: list[float] = []
    b_list: list[float] = []
    prev_v: float | None = None
    for idx, lbl in enumerate(bench_labels):
        cur_v = eq_map.get(lbl)
        if cur_v is not None:
            if prev_v is not None and prev_v > 0:
                s_list.append(cur_v / prev_v - 1.0)
                b_list.append(float(bench_rets[idx]))
        prev_v = cur_v  # A gap is not a one-day return; never annualize it as one.
    if not s_list:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)
    return np.asarray(s_list, dtype=np.float64), np.asarray(b_list, dtype=np.float64)


def _excess_metrics(
    strat_total_ret: float | None,
    bench_total_ret: float | None,
    strat_rets: np.ndarray,
    bench_rets: np.ndarray,
) -> dict[str, Any]:
    """计算超额收益、年化信息比率 (IR) 与 IR 的 DSR 概率。"""
    excess_total = (
        round(strat_total_ret - bench_total_ret, 4)
        if (strat_total_ret is not None and bench_total_ret is not None)
        else None
    )
    if strat_rets.size >= 5 and strat_rets.size == bench_rets.size:
        diff = strat_rets - bench_rets
        std = float(np.std(diff, ddof=1))
        ir = float(np.mean(diff) / std * math.sqrt(252.0)) if std > 1e-12 else 0.0
        z = (diff - float(np.mean(diff))) / std if std > 1e-12 else np.zeros_like(diff)
        skew = float(np.mean(z ** 3)) if std > 1e-12 else 0.0
        kurt = float(np.mean(z ** 4)) if std > 1e-12 else 3.0
        ir_dsr = research_ledger.compute_dsr_report(
            sharpe=ir,
            n_obs=int(diff.size),
            n_trials=1,
            trial_sharpes=[ir],
            skewness=skew,
            kurtosis=kurt,
        ).get("dsr_probability")
        return {
            "excess_return": excess_total,
            "info_ratio": round(ir, 4),
            "ir_dsr": round(float(ir_dsr), 4) if ir_dsr is not None else None,
        }
    return {"excess_return": excess_total, "info_ratio": None, "ir_dsr": None}


def _slice_bench_return(bench_eq: np.ndarray, t0: int, t1: int) -> float:
    if bench_eq.size == 0 or t1 <= t0:
        return 0.0
    base = float(bench_eq[t0])  # strategy starts flat; exclude return earned before the first close
    end_v = float(bench_eq[min(t1, bench_eq.size) - 1])
    return round(end_v / max(base, 1e-12) - 1.0, 4)


def _sub_universe_bench_return(sub_mm: MarketMatrix) -> float:
    returns = _equal_weight_daily_returns(sub_mm)
    return round(float(np.prod(1.0 + returns) - 1.0), 4)


def _prior_regime_attribution(curve: list[dict], bench: dict) -> dict:
    """Fixed *descriptive* thresholds: each day's regime uses only prior closes."""
    labels, eq = bench["labels"], bench["equity"]
    lookup = {str(p.get("date") or "")[:10]: _finite(p.get("value")) for p in (curve or []) if isinstance(p, dict)}
    groups: dict[str, list[tuple[float, float]]] = {"bull": [], "range": [], "bear": []}
    lookback = 60
    for t in range(lookback + 1, len(labels)):
        before, after = lookup.get(labels[t-1]), lookup.get(labels[t])
        if not before or before <= 0 or after is None or after <= 0:
            continue
        trend = eq[t-1] / eq[t-1-lookback] - 1.
        regime = "bull" if trend > .05 else "bear" if trend < -.05 else "range"
        groups[regime].append((after / before - 1., bench["daily_returns"][t]))
    rows = []
    for regime, pairs in groups.items():
        avg = None if not pairs else float(np.mean([a-b for a, b in pairs]))
        rows.append({"regime": regime, "days": len(pairs), "mean_daily_excess": avg})
    return {"lookback": lookback, "threshold": .05, "rows": rows}


def _build_param_perturbation_neighbors(
    strategy: Any,
    base_params: dict[str, Any],
    max_neighbors: int = 10,
) -> list[tuple[str, dict[str, Any]]]:
    """为策略数值型参数生成对称邻域扰动组合（最多 max_neighbors 组）。"""
    if max_neighbors <= 0:
        return []
    params_meta = strategy.meta.get("params") or []
    per_param: list[list[tuple[str, dict[str, Any]]]] = []
    seen_sigs = {json.dumps(base_params, sort_keys=True, default=str)}

    for pm in params_meta:
        if not isinstance(pm, dict):
            continue
        pid = str(pm.get("id") or "").strip()
        ptype = str(pm.get("type") or "").strip().lower()
        if not pid or ptype not in ("int", "float"):
            continue
        raw_val = base_params.get(pid, pm.get("default"))
        if isinstance(raw_val, bool) or raw_val is None:
            continue
        try:
            cur = float(raw_val)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(cur):
            continue
        step = pm.get("step")
        step_f = float(step) if isinstance(step, (int, float)) and not isinstance(step, bool) and step > 0 else 0.0
        lo = _finite(pm.get("min"))
        hi = _finite(pm.get("max"))
        label_name = str(pm.get("label") or pid)

        if ptype == "int":
            cur_i = round(cur)
            delta = max(round(step_f) if step_f > 0 else 1, round(abs(cur_i) * 0.15), 1)
            cands = [cur_i - delta, cur_i + delta]
            cands_typed: list[int | float] = []
            for cv in cands:
                if lo is not None:
                    cv = max(math.ceil(lo), cv)
                if hi is not None:
                    cv = min(math.floor(hi), cv)
                if cv != cur_i and cv not in cands_typed:
                    cands_typed.append(cv)
        else:
            delta = max(step_f, abs(cur) * 0.15)
            if delta <= 0:
                delta = 0.1
            cands_f = [round(cur - delta, 6), round(cur + delta, 6)]
            cands_typed = []
            for cv in cands_f:
                if lo is not None:
                    cv = max(lo, cv)
                if hi is not None:
                    cv = min(hi, cv)
                if not math.isclose(cv, cur, rel_tol=1e-6, abs_tol=1e-6) and all(
                    not math.isclose(cv, existing, rel_tol=1e-6, abs_tol=1e-6) for existing in cands_typed
                ):
                    cands_typed.append(round(cv, 4))

        group: list[tuple[str, dict[str, Any]]] = []
        for cv in cands_typed:
            nxt = dict(base_params)
            nxt[pid] = cv
            sig = json.dumps(nxt, sort_keys=True, default=str)
            if sig in seen_sigs:
                continue
            seen_sigs.add(sig)
            group.append((f"{label_name}: {raw_val} → {cv}", nxt))
        if group:
            per_param.append(group)

    picked: list[tuple[str, dict[str, Any]]] = []
    round_idx = 0
    while len(picked) < max_neighbors:
        added = False
        for grp in per_param:
            if round_idx < len(grp):
                picked.append(grp[round_idx])
                added = True
                if len(picked) >= max_neighbors:
                    break
        if not added:
            break
        round_idx += 1
    return picked


def _generate_synthetic_random_panel(
    *,
    n_days: int,
    n_stocks: int,
    seed: int,
    start_date: date = date(2022, 1, 3),
    antithetic: bool = False,
) -> pl.DataFrame:
    """生成严格因果、零漂移对数正态鞅随机 A 股 OHLCV 面板（支持对偶路径消除集成漂移）。"""
    rng = np.random.default_rng(seed)

    # 交易日序列（跳过周末）
    dates: list[date] = []
    cur = start_date
    while len(dates) < n_days:
        if cur.weekday() < 5:
            dates.append(cur)
        cur += timedelta(days=1)

    # 严格因果市场波动聚集 + 对偶符号翻转（绝不对整段样本事后去均值，杜绝前视假 Alpha）
    z_mkt = rng.normal(0.0, 1.0, size=n_days)
    z_idio = rng.normal(0.0, 1.0, size=(n_days, n_stocks))
    if antithetic:
        z_mkt = -z_mkt
        z_idio = -z_idio

    mkt_vol = 0.011
    vol_state = np.ones(n_days, dtype=np.float64)
    for t in range(1, n_days):
        vol_state[t] = 0.85 * vol_state[t - 1] + 0.15 * (0.6 + abs(z_mkt[t - 1]))

    beta = rng.uniform(0.6, 1.4, size=(1, n_stocks))
    idio_std = rng.uniform(0.014, 0.028, size=(1, n_stocks))
    sigma_total_sq = (mkt_vol * beta) ** 2 + (idio_std * vol_state[:, None]) ** 2
    log_ret = (
        mkt_vol * z_mkt[:, None] * beta
        + z_idio * idio_std * vol_state[:, None]
        - 0.5 * sigma_total_sq
    )
    # A 股 10% 涨跌停截断
    daily_ret = np.clip(np.expm1(log_ret), -0.099, 0.099)

    base_price = rng.uniform(6.0, 45.0, size=(1, n_stocks))
    close = np.empty((n_days, n_stocks), dtype=np.float64)
    close[0] = base_price[0]
    for t in range(1, n_days):
        close[t] = np.maximum(2.05, close[t - 1] * (1.0 + daily_ret[t]))

    prev_close = np.vstack([close[0:1], close[:-1]])
    gap = np.clip(rng.normal(0.0, 0.006, size=(n_days, n_stocks)), -0.04, 0.04)
    open_ = np.clip(prev_close * (1.0 + gap), prev_close * 0.901, prev_close * 1.099)
    spread = np.abs(rng.normal(0.0, 0.014, size=(n_days, n_stocks))) * vol_state[:, None]
    high = np.minimum(prev_close * 1.099, np.maximum(open_, close) * (1.0 + spread * 0.6))
    low = np.maximum(prev_close * 0.901, np.minimum(open_, close) * (1.0 - spread * 0.6))

    base_vol = rng.uniform(8e5, 8e6, size=(1, n_stocks))
    vol_noise = np.exp(rng.normal(0.0, 0.45, size=(n_days, n_stocks))) * (1.0 + np.abs(daily_ret) * 15.0)
    volume = np.maximum(1e4, base_vol * vol_noise)
    amount = volume * close
    float_shares = rng.uniform(2e8, 2e9, size=(1, n_stocks))
    total_shares = float_shares * rng.uniform(1.0, 1.4, size=(1, n_stocks))
    float_mv = float_shares * close
    market_cap = total_shares * close
    turnover_rate = np.clip(volume / float_shares * 100.0, 0.05, 45.0)
    float_shares_2d = np.broadcast_to(float_shares, (n_days, n_stocks))
    total_shares_2d = np.broadcast_to(total_shares, (n_days, n_stocks))
    seasoned_listing_date = start_date - timedelta(days=365 * 3)

    is_lu = daily_ret >= 0.095
    is_ld = daily_ret <= -0.095
    consec_lu = np.zeros((n_days, n_stocks), dtype=np.int32)
    for t in range(n_days):
        if t == 0:
            consec_lu[t] = is_lu[t].astype(np.int32)
        else:
            consec_lu[t] = np.where(is_lu[t], consec_lu[t - 1] + 1, 0)

    symbols = [f"{600000 + i:06d}.SH" if i % 2 == 0 else f"{1 + i:06d}.SZ" for i in range(n_stocks)]
    names = [f"随机股{i:03d}" for i in range(n_stocks)]

    df = pl.DataFrame({
        "symbol": [s for s in symbols for _ in range(n_days)],
        "name": [nm for nm in names for _ in range(n_days)],
        "date": pl.Series("date", dates * n_stocks, dtype=pl.Date),
        "open": open_.T.ravel(),
        "high": high.T.ravel(),
        "low": low.T.ravel(),
        "close": close.T.ravel(),
        "volume": volume.T.ravel(),
        "amount": amount.T.ravel(),
        "raw_close": close.T.ravel(),
        "raw_high": high.T.ravel(),
        "raw_low": low.T.ravel(),
        "change_pct": daily_ret.T.ravel(),
        "turnover_rate": turnover_rate.T.ravel(),
        "float_shares": float_shares_2d.T.ravel(),
        "total_shares": total_shares_2d.T.ravel(),
        "float_mv": float_mv.T.ravel(),
        "market_cap": market_cap.T.ravel(),
        "listing_date": pl.Series(
            "listing_date",
            [seasoned_listing_date] * (n_days * n_stocks),
            dtype=pl.Date,
        ),
        "consecutive_limit_ups": consec_lu.T.ravel(),
        "signal_limit_up": is_lu.T.ravel(),
        "signal_limit_down": is_ld.T.ravel(),
    })

    # 附加常用技术指标列，兼容 polars_expr 自定义策略
    delta = pl.col("close").diff().over("symbol")
    gain = pl.when(delta > 0).then(delta).otherwise(0.0)
    loss = pl.when(delta < 0).then(-delta).otherwise(0.0)
    df = df.with_columns([
        pl.col("close").rolling_mean(5).over("symbol").alias("ma5"),
        pl.col("close").rolling_mean(10).over("symbol").alias("ma10"),
        pl.col("close").rolling_mean(20).over("symbol").alias("ma20"),
        pl.col("close").rolling_mean(60).over("symbol").alias("ma60"),
        pl.col("volume").rolling_mean(5).over("symbol").alias("vol_ma5"),
        pl.col("volume").rolling_mean(20).over("symbol").alias("vol_ma20"),
        pl.col("close").rolling_mean(20).over("symbol").alias("boll_mid"),
        pl.col("close").rolling_std(20).over("symbol").alias("_boll_std"),
        pl.col("close").ewm_mean(span=12, adjust=False).over("symbol").alias("_ema12"),
        pl.col("close").ewm_mean(span=26, adjust=False).over("symbol").alias("_ema26"),
        gain.ewm_mean(alpha=1.0 / 6.0, adjust=False).over("symbol").alias("_g6"),
        loss.ewm_mean(alpha=1.0 / 6.0, adjust=False).over("symbol").alias("_l6"),
        gain.ewm_mean(alpha=1.0 / 14.0, adjust=False).over("symbol").alias("_g14"),
        loss.ewm_mean(alpha=1.0 / 14.0, adjust=False).over("symbol").alias("_l14"),
    ]).with_columns([
        (pl.col("volume") / pl.col("vol_ma5").replace(0.0, None)).alias("vol_ratio_5d"),
        (pl.col("boll_mid") + 2.0 * pl.col("_boll_std")).alias("boll_upper"),
        (pl.col("boll_mid") - 2.0 * pl.col("_boll_std")).alias("boll_lower"),
        (pl.col("_ema12") - pl.col("_ema26")).alias("macd_dif"),
        (100.0 - 100.0 / (1.0 + pl.col("_g6") / pl.col("_l6").replace(0.0, None))).alias("rsi6"),
        (100.0 - 100.0 / (1.0 + pl.col("_g14") / pl.col("_l14").replace(0.0, None))).alias("rsi14"),
    ]).with_columns([
        pl.col("macd_dif").ewm_mean(span=9, adjust=False).over("symbol").alias("macd_dea"),
    ]).with_columns([
        ((pl.col("macd_dif") - pl.col("macd_dea")) * 2.0).alias("macd_hist"),
    ]).drop(["_boll_std", "_ema12", "_ema26", "_g6", "_l6", "_g14", "_l14"])

    return df.sort(["symbol", "date"])


_SYNTHETIC_FIELD_COLUMNS = frozenset({
    "signal_limit_up",
    "signal_limit_down",
    "consecutive_limit_ups",
    "turnover_rate",
    "float_shares",
    "total_shares",
    "float_mv",
    "market_cap",
    "amount",
    "raw_close",
    "raw_high",
    "raw_low",
    "price_limit_pct",
})


def _run_synthetic_single(
    strategy: Any,
    strategy_engine: Any,
    overrides: dict[str, Any],
    panel: pl.DataFrame,
    matcher_cfg: MatcherConfig,
    sim: LegacySimulator,
) -> dict[str, Any]:
    backend = getattr(strategy, "execution_backend", "polars_expr")
    params = strategy_engine.resolve_params(strategy, overrides.get("params") or {})
    basic_filter = dict(getattr(strategy, "basic_filter", None) or {})
    basic_filter.update(overrides.get("basic_filter") or {})
    scoring = effective_scoring(strategy.meta.get("scoring"), overrides)
    scoring_dirs = effective_scoring_directions(overrides, strategy.meta.get("scoring_directions"))
    synth_matcher = replace(
        matcher_cfg,
        entry_fill="open_t+1",
        exit_fill="open_t+1",
        matching="open_t+1",
    )

    if backend == "matrix_native" and getattr(strategy, "matrix_strategy", None) is not None:
        market = build_market_data_matrix(
            panel,
            field_columns=_SYNTHETIC_FIELD_COLUMNS,
        )
        sig = MatrixStrategyPipeline().run(
            strategy.matrix_strategy,
            market,
            params,
            MatrixPipelineConfig(
                basic_filter=basic_filter,
                scoring=scoring,
                scoring_directions=scoring_dirs,
                order_by=strategy.meta.get("order_by"),
                descending=bool(strategy.meta.get("descending", True)),
                protect_strategy_cache=False,
            ),
        )
        mm = build_market_matrix_from_signals(market, sig, entry_delay_bars=1, exit_delay_bars=1)
    elif backend == "composite" and getattr(strategy, "composite", None) is not None:
        from app.strategy import composite as composite_mod

        market = build_market_data_matrix(
            panel,
            field_columns=_SYNTHETIC_FIELD_COLUMNS,
        )
        sigs = []
        weights = []
        for child in strategy.composite.children:
            cd = strategy_engine.get(child.strategy_id)
            if cd.execution_backend != "matrix_native" or cd.matrix_strategy is None:
                raise ValueError(f"合成行情不支持非矩阵子策略: {child.strategy_id}")
            cp = strategy_engine.resolve_params(cd, {})
            cs = MatrixStrategyPipeline().run(
                cd.matrix_strategy,
                market,
                cp,
                MatrixPipelineConfig(
                    basic_filter=basic_filter,
                    scoring=effective_scoring(cd.meta.get("scoring"), {}),
                    scoring_directions=effective_scoring_directions({}, cd.meta.get("scoring_directions")),
                    order_by=cd.meta.get("order_by"),
                    descending=bool(cd.meta.get("descending", True)),
                    protect_strategy_cache=False,
                ),
            )
            sigs.append(cs)
            weights.append((child.strategy_id, child.weight))
        merged = composite_mod.merge_signal_matrices(
            market.shape,
            sigs,
            weights,
            strategy.composite.merge_mode,
            strategy.composite.min_confirm,
            strategy.max_hold_days or 20,
        )
        mm = build_market_matrix_from_signals(market, merged, entry_delay_bars=1, exit_delay_bars=1)
    else:
        filter_fn = getattr(strategy, "filter_fn", None)
        if not callable(filter_fn):
            raise ValueError(f"策略 {strategy.id} 后端 {backend} 暂不支持合成随机行情")
        expr = filter_fn(panel, params)
        entry_mask = panel.select(expr.fill_null(False).cast(pl.Boolean).alias("_e"))["_e"]
        exit_mask = pl.Series("_x", [False] * panel.height, dtype=pl.Boolean)
        mm = build_market_matrix(panel, entry_mask, exit_mask, entry_delay_bars=1, exit_delay_bars=1)

    res = sim.simulate_market_matrix(mm, synth_matcher, options=_FAST_SIM_OPTS)
    return _compact_stats(res.stats)


def _run_placebo_slice(
    mm: MarketMatrix,
    matcher_cfg: MatcherConfig,
    sim: LegacySimulator,
    rng: np.random.Generator,
    n_trials: int,
    real_sharpe: float | None,
    real_return: float | None,
    *,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_check: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """在任意 MarketMatrix 切片上执行同频次随机盲选安慰剂对照。"""
    t_len, n_sym = int(mm.close.shape[0]), int(mm.close.shape[1])
    daily_counts = np.asarray(mm.entry, dtype=np.int32).sum(axis=1)
    total_entries = int(daily_counts.sum())
    if total_entries <= 0 or n_trials <= 0 or t_len < 5 or n_sym < 2:
        return {
            "n_trials": 0,
            "real_sharpe": real_sharpe,
            "real_return": real_return,
            "p_value_sharpe": None,
            "p_value_return": None,
            "z_score_sharpe": None,
            "sharpe_quantiles": _quantiles([]),
            "return_quantiles": _quantiles([]),
            "sharpe_histogram": [],
        }
    eligible_per_day = [
        np.flatnonzero(np.asarray(mm.tradable[t], dtype=bool) & (
            ~np.asarray(mm.limit_up_locked[t], dtype=bool) if matcher_cfg.entry_fill == "close_t"
            else (mm.open_buy_state[t] == 0 if mm.open_buy_state is not None else True)
        ))
        for t in range(t_len)
    ]
    pl_returns: list[float] = []
    pl_sharpes: list[float] = []
    row_idx = np.broadcast_to(np.arange(t_len, dtype=np.int32)[:, None], (t_len, n_sym))
    for i in range(n_trials):
        if cancel_check is not None:
            cancel_check()
        entry_rand = np.zeros((t_len, n_sym), dtype=np.uint8)
        for t in range(t_len):
            k_t = int(daily_counts[t])
            if k_t <= 0:
                continue
            pool = eligible_per_day[t]
            if pool.size == 0:
                continue
            chosen = pool if pool.size <= k_t else rng.choice(pool, size=k_t, replace=False)
            entry_rand[t, chosen] = 1
        score_rand = rng.uniform(0.0, 1.0, size=(t_len, n_sym)).astype(np.float32)
        placebo_mm = replace(
            mm,
            entry=entry_rand,
            score=score_rand,
            entry_signal_time=np.where(entry_rand > 0, row_idx, -1).astype(np.int32),
        )
        s_res = sim.simulate_market_matrix(placebo_mm, matcher_cfg, options=_FAST_SIM_OPTS)
        st = _compact_stats(s_res.stats)
        if st["total_return"] is not None:
            pl_returns.append(st["total_return"])
        if st["sharpe"] is not None:
            pl_sharpes.append(st["sharpe"])
        if progress_cb is not None and ((i + 1) % 10 == 0 or i + 1 == n_trials):
            progress_cb(i + 1, n_trials)

    p_val_sr = (
        round((sum(1 for v in pl_sharpes if v >= real_sharpe) + 1) / (len(pl_sharpes) + 1), 4)
        if pl_sharpes and real_sharpe is not None
        else None
    )
    p_val_ret = (
        round((sum(1 for v in pl_returns if v >= real_return) + 1) / (len(pl_returns) + 1), 4)
        if pl_returns and real_return is not None
        else None
    )
    pl_sr_q = _quantiles(pl_sharpes)
    z_sr = (
        round((real_sharpe - pl_sr_q["mean"]) / pl_sr_q["std"], 4)
        if real_sharpe is not None and pl_sr_q["mean"] is not None and pl_sr_q["std"] is not None and pl_sr_q["std"] > 1e-6
        else None
    )
    return {
        "n_trials": len(pl_sharpes),
        "real_sharpe": real_sharpe,
        "real_return": real_return,
        "p_value_sharpe": p_val_sr,
        "p_value_return": p_val_ret,
        "z_score_sharpe": z_sr,
        "sharpe_quantiles": pl_sr_q,
        "return_quantiles": _quantiles(pl_returns),
        "sharpe_histogram": _histogram(pl_sharpes),
    }


def _compute_temporal_oos(
    mm: MarketMatrix,
    matcher_cfg: MatcherConfig,
    sim: LegacySimulator,
    bench: dict[str, Any],
    *,
    purge_bars: int,
    holdout_cutoff: date | None,
    holdout_mode: str,
    rng: np.random.Generator,
    cancel_check: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Purged 时序滚动折与 IS vs OOS（Holdout 优先 / 默认 70-30）样本外检验。"""
    t_len = int(mm.close.shape[0])
    labels: list[str] = bench["labels"]
    bench_rets: np.ndarray = bench["daily_returns"]
    bench_eq: np.ndarray = bench["equity"]
    purge = max(0, int(purge_bars))
    curve_opts = SimulationOptions(
        include_monte_carlo=False,
        include_curves=True,
        include_trades=False,
        include_per_symbol_stats=False,
        include_return_distribution=False,
    )

    split_type = "insufficient"
    is_end = 0
    oos_start = 0

    if holdout_mode == "evaluate_holdout" and holdout_cutoff is not None and t_len >= 90:
        cutoff_str = holdout_cutoff.isoformat()
        idx_candidates = [i for i, lbl in enumerate(labels) if lbl <= cutoff_str]
        if idx_candidates:
            cand_is_end = idx_candidates[-1] + 1
            cand_oos_start = cand_is_end + purge
            if cand_is_end >= 60 and (t_len - cand_oos_start) >= 30:
                split_type = "holdout_vault"
                is_end = cand_is_end
                oos_start = cand_oos_start

    if split_type == "insufficient" and holdout_mode != "evaluate_holdout" and t_len >= 120:
        cand_is_end = int(t_len * 0.7)
        cand_oos_start = min(t_len, cand_is_end + purge)
        if cand_is_end >= 60 and (t_len - cand_oos_start) >= 30:
            split_type = "auto_70_30"
            is_end = cand_is_end
            oos_start = cand_oos_start

    is_info: dict[str, Any] | None = None
    oos_info: dict[str, Any] | None = None
    sharpe_retention: float | None = None
    oos_placebo_p: float | None = None

    if split_type != "insufficient":
        if cancel_check is not None:
            cancel_check()
        is_mm = _slice_market_matrix_time(mm, 0, is_end)
        oos_mm = _slice_market_matrix_time(mm, oos_start, t_len)
        is_res = sim.simulate_market_matrix(is_mm, matcher_cfg, options=curve_opts)
        oos_res = sim.simulate_market_matrix(oos_mm, matcher_cfg, options=curve_opts)
        is_st = _compact_stats(is_res.stats)
        oos_st = _compact_stats(oos_res.stats)

        is_bench_ret = _slice_bench_return(bench_eq, 0, is_end)
        oos_bench_ret = _slice_bench_return(bench_eq, oos_start, t_len)
        is_sr_arr, is_br_arr = _curve_daily_returns_aligned(is_res.equity_curve, labels[0:is_end], bench_rets[0:is_end])
        oos_sr_arr, oos_br_arr = _curve_daily_returns_aligned(oos_res.equity_curve, labels[oos_start:t_len], bench_rets[oos_start:t_len])
        is_ex = _excess_metrics(is_st["total_return"], is_bench_ret, is_sr_arr, is_br_arr)
        oos_ex = _excess_metrics(oos_st["total_return"], oos_bench_ret, oos_sr_arr, oos_br_arr)

        if is_st["sharpe"] is not None and is_st["sharpe"] > 0.1 and oos_st["sharpe"] is not None:
            sharpe_retention = round(oos_st["sharpe"] / is_st["sharpe"], 4)

        if oos_st["n_trades"] >= 5 and (t_len - oos_start) >= 20:
            oos_pl = _run_placebo_slice(
                oos_mm,
                matcher_cfg,
                sim,
                rng,
                30,
                oos_st["sharpe"],
                oos_st["total_return"],
                cancel_check=cancel_check,
            )
            oos_placebo_p = oos_pl.get("p_value_sharpe")

        is_info = {
            "start": labels[0],
            "end": labels[is_end - 1],
            "bars": is_end,
            **is_st,
            "benchmark_return": is_bench_ret,
            **is_ex,
        }
        oos_info = {
            "start": labels[oos_start],
            "end": labels[t_len - 1],
            "bars": t_len - oos_start,
            **oos_st,
            "benchmark_return": oos_bench_ret,
            **oos_ex,
            "placebo_p": oos_placebo_p,
        }

    # Purged 多段滚动折
    folds: list[dict[str, Any]] = []
    if t_len >= 160:
        n_folds = min(6, max(4, t_len // 120))
        seg_len = max(20, (t_len - purge * (n_folds - 1)) // n_folds)
        cursor = 0
        for fi in range(n_folds):
            if cancel_check is not None:
                cancel_check()
            f_start = cursor
            f_end = t_len if fi == n_folds - 1 else min(t_len, f_start + seg_len)
            if f_end - f_start < 20:
                break
            f_mm = _slice_market_matrix_time(mm, f_start, f_end)
            f_res = sim.simulate_market_matrix(f_mm, matcher_cfg, options=_FAST_SIM_OPTS)
            f_st = _compact_stats(f_res.stats)
            b_ret = _slice_bench_return(bench_eq, f_start, f_end)
            ex = round(f_st["total_return"] - b_ret, 4) if f_st["total_return"] is not None else None
            folds.append({
                "fold": fi + 1,
                "start": labels[f_start],
                "end": labels[f_end - 1],
                "bars": f_end - f_start,
                "total_return": f_st["total_return"],
                "sharpe": f_st["sharpe"],
                "max_drawdown": f_st["max_drawdown"],
                "n_trades": f_st["n_trades"],
                "benchmark_return": b_ret,
                "excess_return": ex,
                "beat_benchmark": bool(ex is not None and ex > 0),
            })
            cursor = f_end + purge

    fold_pos_ratio = (
        round(sum(1 for f in folds if (f["total_return"] or 0) > 0) / len(folds), 4)
        if folds else None
    )
    fold_beat_ratio = (
        round(sum(1 for f in folds if f["beat_benchmark"]) / len(folds), 4)
        if folds else None
    )

    return {
        "status": "ok" if split_type != "insufficient" else "skipped",
        "split_type": split_type,
        "purge_bars": purge,
        "is_window": is_info,
        "oos_window": oos_info,
        "sharpe_retention": sharpe_retention,
        "oos_placebo_p": oos_placebo_p,
        "folds": folds,
        "fold_positive_ratio": fold_pos_ratio,
        "fold_beat_benchmark_ratio": fold_beat_ratio,
    }


def _cscv_candidate_returns(curve: list[dict] | None) -> tuple[tuple[str, ...], np.ndarray] | None:
    """Do not align different dates by position or silently delete a failed valuation."""
    if not curve or len(curve) < 10:
        return None
    dates: list[str] = []
    vals: list[float] = []
    for point in curve:
        if not isinstance(point, dict):
            return None
        day = str(point.get("date") or "")[:10]
        val = _finite(point.get("value"))
        if not day or (dates and day <= dates[-1]) or val is None or val <= 0:
            return None
        dates.append(day)
        vals.append(val)
    arr = np.asarray(vals)
    return tuple(dates), np.diff(arr) / arr[:-1]


def _compute_param_robustness(
    *,
    strategy: Any,
    strategy_engine: Any,
    real_service: StrategyBacktestService,
    base_kwargs: dict[str, Any],
    base_params: dict[str, Any],
    baseline_sharpe: float | None,
    bench_regime: str,
    max_neighbors: int,
    purge_bars: int,
    cancel_event: threading.Event | None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """参数邻域扰动高原 + 零额外回测 CSCV/PBO。"""
    from app.backtest import stats_v2
    from app.backtest.strategy import _panel_backend

    backend = str(getattr(strategy, "execution_backend", "polars_expr"))
    if backend not in ("matrix_native",) and not _panel_backend(backend):
        return {"status": "skipped", "reason": f"策略后端 {backend} 暂不支持共享参数扰动与 CSCV/PBO"}

    neighbors = _build_param_perturbation_neighbors(strategy, base_params, max_neighbors=max_neighbors)
    if len(neighbors) < 2:
        return {"status": "skipped", "reason": "策略可调数值参数不足（< 2 组邻域）"}

    cfg_entries: list[tuple[str, dict[str, Any], StrategyBacktestConfig]] = [
        (
            "基准参数",
            dict(base_params),
            StrategyBacktestConfig(
                **{**base_kwargs, "params": dict(base_params)},
                matching="open_t+1",
                entry_fill="open_t+1",
                exit_fill="open_t+1",
            ),
        )
    ]
    for label, np_dict in neighbors:
        cfg_entries.append(
            (
                label,
                np_dict,
                StrategyBacktestConfig(
                    **{**base_kwargs, "params": dict(np_dict)},
                    matching="open_t+1",
                    entry_fill="open_t+1",
                    exit_fill="open_t+1",
                ),
            )
        )

    bt_cfgs = [item[2] for item in cfg_entries]
    policy = BacktestResultPolicy(
        include_curves=True,
        include_trades=False,
        include_per_symbol_stats=False,
        include_strategy_info=False,
    )
    prepared = None
    prepared_panel = None
    neighbor_rows: list[dict[str, Any]] = []
    daily_series_by_cand: list[np.ndarray] = []
    candidate_calendars: set[tuple[str, ...]] = set()
    n_attempted = 0

    try:
        if backend == "matrix_native":
            prepared = real_service.prepare_matrix_optimization(bt_cfgs)
        else:
            prepared_panel = real_service.prepare_panel_optimization(bt_cfgs)

        total = len(cfg_entries)
        for idx, (label, pdict, bt_cfg) in enumerate(cfg_entries):
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("cancelled")
            run_kwargs: dict[str, Any] = {"cancel_event": cancel_event, "result_policy": policy}
            if prepared is not None:
                run_kwargs["prepared"] = prepared
            elif prepared_panel is not None:
                run_kwargs["prepared_panel"] = prepared_panel
            n_attempted += 1
            res = real_service.run(bt_cfg, **run_kwargs)
            if not res.error:
                st = _compact_stats(res.stats)
                aligned = _cscv_candidate_returns(res.equity_curve)
                if aligned is not None:
                    calendar, daily = aligned
                    candidate_calendars.add(calendar)
                    daily_series_by_cand.append(daily)
                if idx > 0:
                    neighbor_rows.append({
                        "label": label,
                        "params": pdict,
                        "total_return": st["total_return"],
                        "sharpe": st["sharpe"],
                        "max_drawdown": st["max_drawdown"],
                        "n_trades": st["n_trades"],
                    })
            if progress_cb is not None:
                progress_cb(idx + 1, total)
    except RuntimeError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("参数扰动高原/CSCV 计算失败 (%s): %s", strategy.id, exc)
        return {"status": "skipped", "reason": f"共享扰动计算降级: {exc}", "n_attempted": n_attempted}
    finally:
        if prepared is not None:
            prepared.compute_cache.close()

    n_sharpes = [float(r["sharpe"]) for r in neighbor_rows if r["sharpe"] is not None]
    med_n_sr = round(float(np.median(n_sharpes)), 4) if n_sharpes else None
    base_sr = baseline_sharpe

    plateau_survival: float | None = None
    if len(n_sharpes) == len(neighbors) and base_sr is not None:
        thr = base_sr * 0.65 if base_sr > 0.25 and bench_regime != "bear" else base_sr - 0.35
        plateau_survival = round(sum(1 for s in n_sharpes if s >= thr) / len(n_sharpes), 4)

    sr_retention = (
        round(med_n_sr / base_sr, 4)
        if (med_n_sr is not None and base_sr is not None and base_sr > 0.1)
        else None
    )

    # CSCV / PBO：按等长日收益切分为 S 个带 purge 的时间块，每块算年化夏普
    cscv_result: dict[str, Any] = {"status": "insufficient", "pbo": None, "reason": "所有候选必须具备同一组完整的交易日净值且研究长度充足"}
    if len(daily_series_by_cand) == len(cfg_entries) and len(candidate_calendars) == 1:
        min_len = min(int(s.size) for s in daily_series_by_cand)
        if min_len >= 80:
            n_segs = 6 if min_len >= 240 else 4
            purge = max(0, min(int(purge_bars), min_len // (n_segs * 4)))
            seg_len = (min_len - purge * (n_segs - 1)) // n_segs
            if seg_len >= 12:
                perf_matrix: list[list[float]] = []
                for si in range(n_segs):
                    s0 = si * (seg_len + purge)
                    s1 = s0 + seg_len
                    row_vals: list[float] = []
                    for ser in daily_series_by_cand:
                        chunk = ser[s0:s1]
                        std = float(np.std(chunk, ddof=1)) if chunk.size >= 5 else 0.0
                        sr_val = float(np.mean(chunk) / std * math.sqrt(252.0)) if std > 1e-12 else 0.0
                        row_vals.append(sr_val)
                    perf_matrix.append(row_vals)
                cscv_result = stats_v2.compute_cscv_pbo(perf_matrix)

    return {
        "status": "ok" if neighbor_rows else "skipped",
        "n_neighbors": len(neighbor_rows),
        "n_attempted": n_attempted,
        "baseline_sharpe": base_sr,
        "median_neighbor_sharpe": med_n_sr,
        "sharpe_retention": sr_retention,
        "plateau_survival_ratio": plateau_survival,
        "cscv": cscv_result,
        "neighbors": neighbor_rows,
    }


def _compute_verdict(
    *,
    baselines: dict[str, Any],
    market_context: dict[str, Any],
    temporal_oos: dict[str, Any],
    param_robustness: dict[str, Any],
    random_windows: dict[str, Any],
    random_universes: dict[str, Any],
    random_placebo: dict[str, Any],
    synthetic: dict[str, Any],
    concentration: dict[str, Any],
    basis_audit: dict[str, Any],
    dsr_ledger: dict[str, Any],
    orthogonality: dict[str, Any] | None = None,
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    regime = str(market_context.get("regime") or "range")
    is_bear = regime == "bear"
    bars = int(market_context.get("bars") or 0)

    # 1. 执行口径与滑点衰减（严格化 + 熊市超额保护）
    fill_decay = baselines.get("fill_sharpe_decay_pct")
    slip_decay = baselines.get("slippage_sharpe_decay_pct")
    slip_st = baselines.get("open_high_slip") or {}
    open_st = baselines.get("open_t1") or {}
    slip_sr = slip_st.get("sharpe")
    open_sr = open_st.get("sharpe")
    slip_ex = slip_st.get("excess_return")
    slip_ir = slip_st.get("info_ratio")
    if open_sr is None or slip_sr is None:
        checks.append({"id": "execution", "label": "执行口径与滑点", "status": "skip", "metric": "—", "threshold": "高滑点稳健且衰减 ≤ 40%", "detail": "基准夏普缺失"})
    elif (
        (fill_decay is None or fill_decay <= 0.40)
        and (slip_decay is None or slip_decay <= 0.35)
        and (
            slip_sr > 0.20
            or (is_bear and (slip_ex or 0) > 0.05 and (slip_ir or 0) > 0.50 and slip_sr > -0.25)
        )
    ):
        extra = f" · 超额 {slip_ex:+.1%}" if (is_bear and slip_ex is not None) else ""
        checks.append({"id": "execution", "label": "执行口径与滑点", "status": "pass", "metric": f"次开 {open_sr:.2f} / 3× {slip_sr:.2f}", "threshold": "衰减≤40% 且 3×滑点稳健", "detail": f"切换次日开盘与 3× 滑点后仍稳健{extra}"})
    elif slip_sr > -0.15 or (is_bear and (slip_ex or 0) > 0.0 and (slip_ir or 0) > 0.15):
        checks.append({"id": "execution", "label": "执行口径与滑点", "status": "warn", "metric": f"次开 {open_sr:.2f} / 3× {slip_sr:.2f}", "threshold": "衰减≤40% 且 3×滑点稳健", "detail": "对成交价或滑点有一定敏感性，建议控制冲击成本"})
    else:
        checks.append({"id": "execution", "label": "执行口径与滑点", "status": "fail", "metric": f"次开 {open_sr:.2f} / 3× {slip_sr:.2f}", "threshold": "衰减≤40% 且 3×滑点稳健", "detail": "高滑点或次日开盘下明显失真/跑输大盘"})

    # 2. Purged 时序 OOS / Holdout 盲测衰减
    if temporal_oos.get("status") != "ok" or not temporal_oos.get("oos_window"):
        checks.append({"id": "temporal_oos", "label": "时序 OOS 留出验证", "status": "skip", "metric": "—", "threshold": "OOS超额>0 且无塌方", "detail": "区间过短不足以切分样本内外"})
    else:
        is_w = temporal_oos.get("is_window") or {}
        oos_w = temporal_oos.get("oos_window") or {}
        oos_sr = oos_w.get("sharpe")
        oos_ret = oos_w.get("total_return")
        oos_ex = oos_w.get("excess_return")
        oos_ir = oos_w.get("info_ratio")
        ret_ratio = temporal_oos.get("sharpe_retention")
        fold_beat = temporal_oos.get("fold_beat_benchmark_ratio")
        is_sr = is_w.get("sharpe")
        oos_is_bear = (oos_w.get("benchmark_return") or 0) <= -0.05
        if (
            (oos_ex is not None and oos_ex > 0)
            and ((oos_sr is not None and oos_sr > 0.15) or (oos_is_bear and (oos_ir or 0) >= 0.45 and (oos_sr or -9) > -0.25))
            and (ret_ratio is None or ret_ratio >= 0.35 or (oos_ir or 0) >= 0.60)
            and (fold_beat is not None and fold_beat >= 0.55)
        ):
            checks.append({"id": "temporal_oos", "label": "时序 OOS 留出验证", "status": "pass", "metric": f"超额 {oos_ex:+.1%} / SR {oos_sr:.2f}", "threshold": "OOS超额>0 且多折≥55%", "detail": f"样本外跑赢同期等权基准，Purged 滚动折胜出 {(fold_beat or 0):.0%}"})
        elif (oos_ex is not None and oos_ex <= -0.03) or ((is_sr or 0) > 0.5 and (oos_ret or 0) < 0 and (oos_ex or 0) <= 0):
            checks.append({"id": "temporal_oos", "label": "时序 OOS 留出验证", "status": "fail", "metric": f"超额 {(oos_ex or 0):+.1%} / SR {(oos_sr or 0):.2f}", "threshold": "OOS超额>0 且多折≥55%", "detail": "样本外显著退化并跑输基准，疑似历史拟合"})
        else:
            checks.append({"id": "temporal_oos", "label": "时序 OOS 留出验证", "status": "warn", "metric": f"超额 {(oos_ex or 0):+.1%} / SR {(oos_sr or 0):.2f}", "threshold": "OOS超额>0 且多折≥55%", "detail": "样本外有部分衰减或折间不一致，建议继续前瞻观察"})

    # 3. 参数邻域扰动高原 & CSCV/PBO
    if param_robustness.get("status") != "ok":
        checks.append({"id": "param_robustness", "label": "参数高原与 PBO", "status": "skip", "metric": "—", "threshold": "PBO<0.25 且高原≥65%", "detail": param_robustness.get("reason") or "未运行参数扰动"})
    else:
        pbo_val = (param_robustness.get("cscv") or {}).get("pbo")
        plat = param_robustness.get("plateau_survival_ratio")
        plat_ok = plat is None or plat >= 0.65
        if pbo_val is not None:
            if pbo_val < 0.25 and plat_ok:
                checks.append({"id": "param_robustness", "label": "参数高原与 PBO", "status": "pass", "metric": f"PBO {pbo_val:.0%} / 高原 {(plat or 0):.0%}", "threshold": "PBO<25% 且高原≥65%", "detail": "参数邻域平坦且 CSCV 过拟合概率低"})
            elif pbo_val >= 0.50 or (plat is not None and plat < 0.40):
                checks.append({"id": "param_robustness", "label": "参数高原与 PBO", "status": "fail", "metric": f"PBO {pbo_val:.0%} / 高原 {(plat or 0):.0%}", "threshold": "PBO<25% 且高原≥65%", "detail": "存在明显参数孤峰或高过拟合概率"})
            else:
                checks.append({"id": "param_robustness", "label": "参数高原与 PBO", "status": "warn", "metric": f"PBO {pbo_val:.0%} / 高原 {(plat or 0):.0%}", "threshold": "PBO<25% 且高原≥65%", "detail": "参数对微调有一定敏感度，建议避免精调"})
        else:
            if plat is not None and plat >= 0.65:
                checks.append({"id": "param_robustness", "label": "参数高原与 PBO", "status": "warn", "metric": f"高原 {plat:.0%} / PBO —", "threshold": "PBO<25% 且高原≥65%", "detail": "邻域稳定，但 PBO 证据不足，不算通过"})
            elif plat is not None and plat < 0.40:
                checks.append({"id": "param_robustness", "label": "参数高原与 PBO", "status": "fail", "metric": f"高原 {plat:.0%}", "threshold": "邻域留存 ≥ 65%", "detail": "参数微调后表现大幅塌方"})
            else:
                checks.append({"id": "param_robustness", "label": "参数高原与 PBO", "status": "warn", "metric": f"高原 {(plat or 0):.0%}", "threshold": "邻域留存 ≥ 65%", "detail": "样本较短或邻域留存中等"})

    # 4. 随机时间窗稳定性（双轨：绝对收益 + 跑赢等权基准）
    rw_pos = random_windows.get("positive_ratio")
    rw_beat = random_windows.get("beat_benchmark_ratio")
    rw_ex_med = (random_windows.get("excess_return_quantiles") or {}).get("p50")
    rw_sr_med = (random_windows.get("sharpe_quantiles") or {}).get("p50")
    if rw_pos is None:
        checks.append({"id": "random_windows", "label": "随机时间窗", "status": "skip", "metric": "—", "threshold": "正收益≥60% 且跑赢≥55%", "detail": "样本不足"})
    elif is_bear:
        if (rw_beat or 0) >= 0.65 and (rw_ex_med or 0) > 0 and (rw_pos >= 0.35 or (rw_sr_med or -9) > -0.20):
            checks.append({"id": "random_windows", "label": "随机时间窗", "status": "pass", "metric": f"超额胜率 {(rw_beat or 0):.0%} / 正 {rw_pos:.0%}", "threshold": "熊市跑赢≥65% 且超额中位>0", "detail": f"熊市环境下持续跑赢等权基准（中位超额 {(rw_ex_med or 0):+.1%}）"})
        elif (rw_beat or 0) >= 0.50:
            checks.append({"id": "random_windows", "label": "随机时间窗", "status": "warn", "metric": f"超额胜率 {(rw_beat or 0):.0%} / 正 {rw_pos:.0%}", "threshold": "熊市跑赢≥65% 且超额中位>0", "detail": "熊市中有一定抗跌性，但正收益窗口仍偏少"})
        else:
            checks.append({"id": "random_windows", "label": "随机时间窗", "status": "fail", "metric": f"超额胜率 {(rw_beat or 0):.0%} / 正 {rw_pos:.0%}", "threshold": "熊市跑赢≥65% 且超额中位>0", "detail": "熊市中不仅亏损且多数窗口跑输等权基准"})
    else:
        if rw_pos >= 0.60 and (rw_beat is not None and rw_beat >= 0.55):
            checks.append({"id": "random_windows", "label": "随机时间窗", "status": "pass", "metric": f"正 {rw_pos:.0%} / 跑赢 {(rw_beat or 0):.0%}", "threshold": "正≥60% 且跑赢大盘≥55%", "detail": f"共 {random_windows.get('n_trials', 0)} 个随机窗口兼顾绝对与超额稳定"})
        elif rw_pos >= 0.45 and (rw_beat is None or rw_beat >= 0.40):
            checks.append({"id": "random_windows", "label": "随机时间窗", "status": "warn", "metric": f"正 {rw_pos:.0%} / 跑赢 {(rw_beat or 0):.0%}", "threshold": "正≥60% 且跑赢大盘≥55%", "detail": "部分窗口跑输大盘或阶段性回撤"})
        else:
            checks.append({"id": "random_windows", "label": "随机时间窗", "status": "fail", "metric": f"正 {rw_pos:.0%} / 跑赢 {(rw_beat or 0):.0%}", "threshold": "正≥60% 且跑赢大盘≥55%", "detail": "多数窗口亏损或无法跑赢同期等权市场"})

    # 5. 随机股票子池分散度（双轨）
    ru_pos = random_universes.get("positive_ratio")
    ru_beat = random_universes.get("beat_benchmark_ratio")
    ru_ex_med = (random_universes.get("excess_return_quantiles") or {}).get("p50")
    ru_cv = random_universes.get("return_cv")
    if ru_pos is None:
        checks.append({"id": "random_universes", "label": "随机股票子池", "status": "skip", "metric": "—", "threshold": "正≥70% / 跑赢≥60%", "detail": "标的数不足或未运行"})
    elif is_bear:
        if (ru_beat or 0) >= 0.75 and (ru_ex_med or 0) > 0:
            checks.append({"id": "random_universes", "label": "随机股票子池", "status": "pass", "metric": f"跑赢 {(ru_beat or 0):.0%} / 正 {ru_pos:.0%}", "threshold": "熊市跑赢≥75% 且超额>0", "detail": f"随机抽一半股票依然稳定跑赢子池基准（中位超额 {(ru_ex_med or 0):+.1%}）"})
        elif (ru_beat or 0) >= 0.55:
            checks.append({"id": "random_universes", "label": "随机股票子池", "status": "warn", "metric": f"跑赢 {(ru_beat or 0):.0%} / 正 {ru_pos:.0%}", "threshold": "熊市跑赢≥75% 且超额>0", "detail": "子池表现分化，抗跌选股稳定性一般"})
        else:
            checks.append({"id": "random_universes", "label": "随机股票子池", "status": "fail", "metric": f"跑赢 {(ru_beat or 0):.0%} / 正 {ru_pos:.0%}", "threshold": "熊市跑赢≥75% 且超额>0", "detail": "大多数随机子池跑输自身等权基准"})
    else:
        if ru_pos >= 0.70 and (ru_beat is not None and ru_beat >= 0.60) and (ru_cv is None or ru_cv <= 0.80):
            checks.append({"id": "random_universes", "label": "随机股票子池", "status": "pass", "metric": f"正 {ru_pos:.0%} / 跑赢 {(ru_beat or 0):.0%}", "threshold": "正≥70% 且跑赢≥60% CV≤0.8", "detail": "信号在随机子池中普遍有效，不靠个别妖股"})
        elif ru_pos >= 0.50 and (ru_beat is None or ru_beat >= 0.45):
            checks.append({"id": "random_universes", "label": "随机股票子池", "status": "warn", "metric": f"正 {ru_pos:.0%} / 跑赢 {(ru_beat or 0):.0%}", "threshold": "正≥70% 且跑赢≥60% CV≤0.8", "detail": "子池间波动偏大，存在一定标的集中风险"})
        else:
            checks.append({"id": "random_universes", "label": "随机股票子池", "status": "fail", "metric": f"正 {ru_pos:.0%} / 跑赢 {(ru_beat or 0):.0%}", "threshold": "正≥70% 且跑赢≥60% CV≤0.8", "detail": "抽掉一半股票后表现崩溃，高度依赖少数标的"})

    # 6. 随机盲选安慰剂对照
    p_sr = random_placebo.get("p_value_sharpe")
    z_sr = random_placebo.get("z_score_sharpe")
    if p_sr is None:
        checks.append({"id": "placebo", "label": "随机盲选安慰剂", "status": "skip", "metric": "—", "threshold": "p ≤ 0.05 且 Z ≥ 1.65", "detail": "未产生足够交易"})
    elif p_sr <= 0.05 and z_sr is not None and z_sr >= 1.65:
        checks.append({"id": "placebo", "label": "随机盲选安慰剂", "status": "pass", "metric": f"p={p_sr:.3f} Z={z_sr:.2f}" if z_sr is not None else f"p={p_sr:.3f}", "threshold": "p ≤ 0.05 且 Z ≥ 1.65", "detail": "在此样本中显著优于同频次随机盲选；不等于证明未来有 Alpha"})
    elif p_sr <= 0.15:
        checks.append({"id": "placebo", "label": "随机盲选安慰剂", "status": "warn", "metric": f"p={p_sr:.3f} Z={z_sr:.2f}" if z_sr is not None else f"p={p_sr:.3f}", "threshold": "p ≤ 0.05 且 Z ≥ 1.65", "detail": "略优于随机盲选但未达严格显著水平"})
    else:
        checks.append({"id": "placebo", "label": "随机盲选安慰剂", "status": "fail", "metric": f"p={p_sr:.3f} Z={z_sr:.2f}" if z_sr is not None else f"p={p_sr:.3f}", "threshold": "p ≤ 0.05 且 Z ≥ 1.65", "detail": "未能显著跑赢随机盲选，收益可能源于仓位/市场贝塔"})

    # 7. 合成零 Alpha 随机行情反证
    if synthetic.get("status") != "ok":
        checks.append({"id": "synthetic", "label": "合成随机行情反证", "status": "skip", "metric": "已跳过", "threshold": "无持续虚高盈利", "detail": synthetic.get("reason") or "策略依赖财务或分钟数据"})
    elif synthetic.get("mean_trades") == 0:
        checks.append({"id": "synthetic", "label": "合成随机行情反证", "status": "skip", "metric": "0 笔成交", "threshold": "反证必须实际触发交易", "detail": "全部未成交，不能据此排除泄漏"})
    elif synthetic.get("leak_suspect"):
        checks.append({"id": "synthetic", "label": "合成随机行情反证", "status": "fail", "metric": f"正 {synthetic.get('positive_ratio', 0):.0%} / SR {synthetic.get('mean_sharpe', 0):.2f}", "threshold": "零Alpha不应持续盈利", "detail": "在严格因果零漂移随机行情中持续虚高盈利，怀疑存在代码或前视偏差"})
    else:
        checks.append({"id": "synthetic", "label": "合成随机行情反证", "status": "pass", "metric": f"均值SR {synthetic.get('mean_sharpe', 0):.2f}", "threshold": "无持续虚高盈利", "detail": f"共 {synthetic.get('n_ok', 0)} 个对偶随机市场未检出异常 Alpha 泄漏"})

    # 8. DSR 多重检验（日频量纲修复 + 短样本提醒）
    dsr = dsr_ledger.get("dsr") or {}
    dsr_p = dsr.get("dsr_probability")
    ir_dsr = open_st.get("ir_dsr")
    n_trials = dsr.get("n_trials", 1)
    short_sample = bars < 350
    if dsr_p is None:
        checks.append({"id": "dsr", "label": "DSR 多重检验", "status": "skip", "metric": "—", "threshold": "DSR ≥ 0.85", "detail": "样本观测不足"})
    elif n_trials < 2:
        checks.append({"id": "dsr", "label": "DSR 多重检验", "status": "skip", "metric": "仅 1 次", "threshold": "覆盖候选试验", "detail": "只记录了一项试验，未估计挑选参数/策略的风险"})
    elif short_sample:
        ir_str = f" / IR-DSR {ir_dsr:.2f}" if ir_dsr is not None else ""
        if dsr_p >= 0.85 and (ir_dsr is None or ir_dsr >= 0.80):
            checks.append({"id": "dsr", "label": "DSR 多重检验", "status": "warn", "metric": f"DSR {dsr_p:.2f} (N={n_trials})", "threshold": "DSR≥0.85 且跨周期", "detail": f"短样本显著性较高，但 {bars} 日不能支持跨周期稳健性{ir_str}"})
        elif dsr_p >= 0.50 or (ir_dsr is not None and ir_dsr >= 0.70):
            checks.append({"id": "dsr", "label": "DSR 多重检验", "status": "warn", "metric": f"DSR {dsr_p:.2f} (N={n_trials})", "threshold": "DSR≥0.85 (短样本效力低)", "detail": f"仅 {bars} 日统计效力有限{ir_str}，建议拉长至跨牛熊区间"})
        else:
            checks.append({"id": "dsr", "label": "DSR 多重检验", "status": "fail", "metric": f"DSR {dsr_p:.2f} (N={n_trials})", "threshold": "DSR≥0.85", "detail": f"经多重检验惩罚后统计显著性明显不足{ir_str}"})
    elif dsr_p >= 0.85:
        checks.append({"id": "dsr", "label": "DSR 多重检验", "status": "pass", "metric": f"DSR {dsr_p:.2f} (N={n_trials})", "threshold": "DSR ≥ 0.85", "detail": "经累计试验次数惩罚后夏普仍具显著性"})
    elif dsr_p >= 0.60 or (is_bear and ir_dsr is not None and ir_dsr >= 0.85):
        checks.append({"id": "dsr", "label": "DSR 多重检验", "status": "warn", "metric": f"DSR {dsr_p:.2f} (N={n_trials})", "threshold": "DSR ≥ 0.85", "detail": "累计试错较多或绝对夏普边缘，存在一定选择偏差"})
    else:
        checks.append({"id": "dsr", "label": "DSR 多重检验", "status": "fail", "metric": f"DSR {dsr_p:.2f} (N={n_trials})", "threshold": "DSR ≥ 0.85", "detail": "经多重检验惩罚后统计显著性不足"})

    # 9. 策略库正交性与残差 Alpha（可选，兼容既有 8 维调用）
    if orthogonality is not None:
        if orthogonality.get("status") != "ok":
            checks.append({
                "id": "orthogonality",
                "label": "策略库正交性",
                "status": "skip",
                "metric": "—",
                "threshold": "最高相关 < 0.65 或残差α显著",
                "detail": orthogonality.get("reason") or "未能完成策略库正交性对比",
            })
        else:
            o_verdict = orthogonality.get("verdict")
            max_c = orthogonality.get("max_corr")
            r2 = orthogonality.get("pool_r_squared")
            resid_sr = orthogonality.get("pool_residual_sharpe")
            alpha_t = orthogonality.get("pool_alpha_tstat")
            sim_name = orthogonality.get("most_similar_strategy_name") or orthogonality.get("most_similar_strategy_id") or "—"
            metric_str = (
                f"相关 {max_c:.2f}" if max_c is not None else "相关 —"
            ) + (f" / R² {r2:.0%}" if r2 is not None else "")
            if o_verdict == "orthogonal":
                checks.append({
                    "id": "orthogonality",
                    "label": "策略库正交性",
                    "status": "pass",
                    "metric": metric_str,
                    "threshold": "最高相关 < 0.65 且 R² < 50%",
                    "detail": f"与现役策略库低相关（最相似：{sim_name}），具备独立分散价值",
                })
            elif o_verdict == "moderate_overlap":
                alpha_str = (
                    f"，残差 SR {resid_sr:.2f} (t={alpha_t:.2f})"
                    if (resid_sr is not None and alpha_t is not None)
                    else ""
                )
                checks.append({
                    "id": "orthogonality",
                    "label": "策略库正交性",
                    "status": "warn",
                    "metric": metric_str,
                    "threshold": "最高相关 < 0.65 或残差α显著",
                    "detail": f"与「{sim_name}」存在一定相关性{alpha_str}，组合配权建议控制同质敞口",
                })
            else:
                checks.append({
                    "id": "orthogonality",
                    "label": "策略库正交性",
                    "status": "fail",
                    "metric": metric_str,
                    "threshold": "最高相关 < 0.80 或残差α显著",
                    "detail": f"与「{sim_name}」高度同质且剥离后残差 Alpha 不显著，易重复押注同一风险",
                })

    # 综合评分与显式惩罚项
    score_map = {"pass": 100.0, "warn": 55.0, "fail": 10.0}
    active_scores = [score_map[c["status"]] for c in checks if c["status"] in score_map]
    base_score = round(sum(active_scores) / len(active_scores)) if active_scores else 0
    total_score = base_score
    penalties: list[dict[str, Any]] = []

    top3_sym_share = concentration.get("top3_symbols_share")
    if top3_sym_share is not None and top3_sym_share > 0.60:
        penalties.append({"reason": f"前3大标的收益占比 {top3_sym_share:.0%} (>60%)", "points": -10})
        total_score = max(0, total_score - 10)

    total_pnl = concentration.get("total_pnl") or 0.0
    ex_top3_tr = concentration.get("pnl_ex_top3_trades") or 0.0
    if total_pnl > 0 and ex_top3_tr < 0:
        penalties.append({"reason": "剔除前3笔最赚交易后整体转亏", "points": -8})
        total_score = max(0, total_score - 8)

    basis_diff = basis_audit.get("qfq_vs_hfq_sharpe_diff")
    if basis_diff is not None and basis_diff > 0.30:
        penalties.append({"reason": f"前复权夏普较后复权虚高 {basis_diff:.2f} (>0.30)", "points": -8})
        total_score = max(0, total_score - 8)

    fails = sum(1 for c in checks if c["status"] == "fail")
    coverage = {"completed": len(active_scores), "total": len(checks)}
    if len(active_scores) < len(checks) and fails < 2:
        status = "insufficient"
        missing = "、".join(c["label"] for c in checks if c["status"] == "skip")
        summary = f"证据不足：仅完成 {len(active_scores)}/{len(checks)} 项，缺失：{missing}。不得据此认定策略稳健。"
    elif fails >= 2 or total_score < 55:
        status = "high_risk"
        summary = "高危过拟合：多项严格反证未通过，不建议直接实盘或放大仓位。"
    elif fails == 1 or total_score < 80 or any(c["status"] == "warn" for c in checks):
        status = "watch"
        summary = "需警惕：部分维度存在敏感性、样本较短或衰减迹象，建议先在模拟盘前瞻观察。"
    else:
        status = "passed"
        summary = f"通过严格 {len(checks)} 维验证：策略在超额收益、时序 OOS、参数高原、安慰剂与随机反证下均表现稳健。"

    pit = basis_audit.get("pit_universe")
    # Counts of imported intervals/delisted symbols do not certify population coverage.
    if status == "passed" and isinstance(pit, dict) and pit.get("universe_coverage_verified") is not True:
        status = "insufficient"
        summary = f"{len(checks)} 项诊断均达标，但历史可投资股票池、ST 和退市覆盖未独立核实；不能认定全市场稳健。"

    return {
        "score": None if status == "insufficient" else total_score,
        "base_score": base_score,
        "evidence_coverage": coverage,
        "status": status,
        "summary": summary,
        "checks": checks,
        "penalties": penalties,
    }


def run_overfit_validation(
    cfg: OverfitLabConfig,
    *,
    data_dir: Path,
    backtest_engine: Any,
    strategy_engine: Any,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """执行完整防过拟合验证流水线并返回持久化报告 dict。"""
    t0 = time.perf_counter()
    run_id = uuid.uuid4().hex[:10]
    rng = np.random.default_rng(cfg.seed)

    def _emit(stage: str, percent: float, phase: str = "running") -> None:
        if progress_cb is not None:
            progress_cb({"phase": phase, "stage": stage, "percent": round(min(100.0, max(0.0, percent)), 1)})

    def _check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("cancelled")

    strategy = strategy_engine.get(cfg.strategy_id)
    if getattr(strategy, "execution_backend", "") == "minute_filter":
        raise ValueError("防过拟合验证实验室暂仅支持日线策略")

    override_loader = getattr(strategy_engine, "_override_loader", None)
    overrides: dict[str, Any] = {}
    if callable(override_loader):
        try:
            loaded = override_loader(cfg.strategy_id)
            if isinstance(loaded, dict):
                overrides = dict(loaded)
        except Exception:  # noqa: BLE001
            overrides = {}
    ov_params = overrides.get("params") if isinstance(overrides.get("params"), dict) else None
    resolved_base_params = strategy_engine.resolve_params(strategy, ov_params or {})

    # 0. Holdout Vault 联动：respect_vault 强制截断；evaluate_holdout 用于 IS vs OOS 拆封盲测验收
    from app.backtest import holdout_vault
    from app.market_time import cn_today

    today_ref = cn_today()
    vault_state = holdout_vault.get_vault_status(data_dir, reference_date=today_ref)
    vault_enabled = bool(vault_state.get("enabled"))
    cutoff_iso = vault_state.get("cutoff_date")
    cutoff_d: date | None = None
    if vault_enabled and cutoff_iso:
        try:
            cutoff_d = date.fromisoformat(str(cutoff_iso)[:10])
        except ValueError:
            cutoff_d = None

    effective_start = cfg.start
    effective_end = cfg.end
    clamped = False
    vault_warning: str | None = None
    mode_applied = cfg.holdout_mode if (vault_enabled and cutoff_d is not None) else "none"

    if vault_enabled and cutoff_d is not None:
        if cfg.holdout_mode == "respect_vault":
            if effective_end > cutoff_d:
                clamp_res = holdout_vault.clamp_end_for_holdout(
                    data_dir,
                    effective_end,
                    source="overfit_lab",
                    strategy_id=cfg.strategy_id,
                    reference_date=today_ref,
                )
                effective_end = clamp_res["effective_end"]
                clamped = bool(clamp_res.get("clamped"))
                vault_warning = clamp_res.get("warning")
            if (effective_end - effective_start).days < 180:
                effective_start = effective_end - timedelta(days=365 * 3)
                extra = f"所选区间位于盲测禁区内或过短，已自动回溯样本内起始日至 {effective_start.isoformat()}。"
                vault_warning = f"{vault_warning} {extra}".strip() if vault_warning else extra
        elif cfg.holdout_mode == "evaluate_holdout":
            if (cutoff_d - effective_start).days < 180:
                extended_start = min(effective_start, date(2021, 1, 4))
                if extended_start < effective_start:
                    effective_start = extended_start
                    vault_warning = (
                        f"已进入 Holdout 盲测验收模式：原区间缺少样本内对照，已自动扩展起始日至 {effective_start.isoformat()}，"
                        f"按截止日 {cutoff_d.isoformat()} 切分 IS vs OOS（含 {cfg.purge_bars} 日 purge 隔离）。"
                    )
            else:
                vault_warning = (
                    f"Holdout 盲测验收模式：按截止日 {cutoff_d.isoformat()} 切分 IS vs OOS"
                    f"（中间隔离 {cfg.purge_bars} 个交易日）。"
                )

    holdout_info: dict[str, Any] = {
        "vault_enabled": vault_enabled,
        "mode_requested": cfg.holdout_mode,
        "mode_applied": mode_applied,
        "cutoff_date": cutoff_d.isoformat() if cutoff_d is not None else None,
        "requested_start": cfg.start.isoformat(),
        "requested_end": cfg.end.isoformat(),
        "effective_start": effective_start.isoformat(),
        "effective_end": effective_end.isoformat(),
        "clamped": clamped,
        "evaluated": False,
        "purge_bars": int(cfg.purge_bars),
        "warning": vault_warning,
    }

    _emit("运行基准 A：信号日收盘口径 (close_t)...", 4.0, "baseline")
    base_kwargs = dict(
        strategy_id=cfg.strategy_id,
        symbols=None,
        start=effective_start,
        end=effective_end,
        params=ov_params,
        overrides=overrides or None,
        commission_pct=cfg.commission_pct,
        stamp_tax_pct=cfg.stamp_tax_pct,
        slippage_bps=cfg.slippage_bps,
        max_positions=cfg.max_positions,
        initial_capital=cfg.initial_capital,
        asset_type=cfg.asset_type,
        price_basis=cfg.price_basis,
    )
    policy_full = BacktestResultPolicy(
        include_curves=True,
        include_trades=True,
        include_per_symbol_stats=True,
        include_strategy_info=True,
    )
    real_service = StrategyBacktestService(backtest_engine, strategy_engine)
    res_close: StrategyBacktestResult = real_service.run(
        StrategyBacktestConfig(**base_kwargs, matching="close_t", entry_fill="close_t", exit_fill="close_t"),
        cancel_event=cancel_event,
        result_policy=policy_full,
    )
    _check_cancel()

    _emit("运行基准 B：次日开盘口径 (open_t+1) 并捕获矩阵...", 12.0, "baseline")
    proxy = _CapturingBacktestEngine(backtest_engine)
    capture_service = StrategyBacktestService(proxy, strategy_engine)
    res_open: StrategyBacktestResult = capture_service.run(
        StrategyBacktestConfig(**base_kwargs, matching="open_t+1", entry_fill="open_t+1", exit_fill="open_t+1"),
        cancel_event=cancel_event,
        result_policy=policy_full,
    )
    _check_cancel()
    if res_open.error:
        raise ValueError(f"基准回测 (open_t+1) 失败: {res_open.error}")

    mm = proxy.captured_matrix
    matcher_cfg = proxy.captured_matcher
    if mm is None or matcher_cfg is None:
        raise ValueError("未能捕获策略回测矩阵，无法执行随机化压力测试")

    bench = _compute_equal_weight_benchmark(mm)
    market_context = {
        "benchmark_total_return": bench["total_return"],
        "benchmark_annual_return": bench["annual_return"],
        "benchmark_sharpe": bench["sharpe"],
        "benchmark_max_drawdown": bench["max_drawdown"],
        "regime": bench["regime"],
        "bars": bench["bars"],
        "years_approx": bench["years_approx"],
        "is_short_sample": bench["is_short_sample"],
        "sample_warning": bench["sample_warning"],
        "benchmark_note": "样本池理论等权：前收盘配权，停牌按末价保留，复牌计入跳空；无指数交易费，不是可成交指数，也未估计缺失的退市清偿。",
    }

    market_context["prior_regimes"] = _prior_regime_attribution(res_open.equity_curve, bench)
    sim = LegacySimulator()
    curve_opts = SimulationOptions(
        include_monte_carlo=False,
        include_curves=True,
        include_trades=False,
        include_per_symbol_stats=False,
        include_return_distribution=False,
    )
    high_slip_bps = max(float(cfg.slippage_bps) * 3.0, 15.0)
    high_slip_cfg = replace(matcher_cfg, slippage_bps=high_slip_bps)
    res_high_slip = sim.simulate_market_matrix(mm, high_slip_cfg, options=curve_opts)

    close_st = _compact_stats(res_close.stats) if not res_close.error else None
    open_st = _compact_stats(res_open.stats)
    high_slip_st = _compact_stats(res_high_slip.stats)

    if close_st is not None:
        cs_r, cb_r = _curve_daily_returns_aligned(res_close.equity_curve, bench["labels"], bench["daily_returns"])
        close_st.update(_excess_metrics(close_st["total_return"], bench["total_return"], cs_r, cb_r))
    os_r, ob_r = _curve_daily_returns_aligned(res_open.equity_curve, bench["labels"], bench["daily_returns"])
    open_st.update(_excess_metrics(open_st["total_return"], bench["total_return"], os_r, ob_r))
    hs_r, hb_r = _curve_daily_returns_aligned(res_high_slip.equity_curve, bench["labels"], bench["daily_returns"])
    high_slip_st.update(_excess_metrics(high_slip_st["total_return"], bench["total_return"], hs_r, hb_r))

    fill_sr_decay = None
    if close_st and close_st["sharpe"] and close_st["sharpe"] > 0 and open_st["sharpe"] is not None:
        fill_sr_decay = round((close_st["sharpe"] - open_st["sharpe"]) / close_st["sharpe"], 4)
    fill_ret_decay = None
    if close_st and close_st["total_return"] and close_st["total_return"] > 0 and open_st["total_return"] is not None:
        fill_ret_decay = round((close_st["total_return"] - open_st["total_return"]) / close_st["total_return"], 4)
    slip_sr_decay = None
    if open_st["sharpe"] and open_st["sharpe"] > 0 and high_slip_st["sharpe"] is not None:
        slip_sr_decay = round((open_st["sharpe"] - high_slip_st["sharpe"]) / open_st["sharpe"], 4)

    baselines = {
        "close_t": close_st,
        "open_t1": open_st,
        "open_high_slip": high_slip_st,
        "high_slip_bps": high_slip_bps,
        "fill_sharpe_decay_pct": fill_sr_decay,
        "fill_return_decay_pct": fill_ret_decay,
        "slippage_sharpe_decay_pct": slip_sr_decay,
    }

    t_len, n_sym = int(mm.close.shape[0]), int(mm.close.shape[1])

    # 2. Purged 时序 OOS / Holdout 留出集衰减验证
    _emit("Purged 时序 OOS / Holdout 留出验证...", 18.0, "temporal_oos")
    temporal_oos = _compute_temporal_oos(
        mm,
        matcher_cfg,
        sim,
        bench,
        purge_bars=cfg.purge_bars,
        holdout_cutoff=cutoff_d,
        holdout_mode=mode_applied,
        rng=rng,
        cancel_check=_check_cancel,
    )

    # 3. 随机时间窗口子采样（双轨：绝对收益 + 超额 Alpha）
    _emit(f"随机时间窗口验证 (0/{cfg.n_random_windows})...", 26.0, "random_windows")
    rw_returns: list[float] = []
    rw_excess: list[float] = []
    rw_sharpes: list[float] = []
    rw_dds: list[float] = []
    rw_samples: list[dict[str, Any]] = []
    if t_len >= 30:
        min_w = min(60, max(20, t_len // 4))
        max_w = min(252, max(min_w + 1, int(t_len * 0.6)))
        for i in range(cfg.n_random_windows):
            _check_cancel()
            w_len = int(rng.integers(min_w, max_w + 1))
            t0_idx = int(rng.integers(0, max(1, t_len - w_len + 1)))
            t1_idx = min(t_len, t0_idx + w_len)
            sub_mm = _slice_market_matrix_time(mm, t0_idx, t1_idx)
            s_res = sim.simulate_market_matrix(sub_mm, matcher_cfg, options=_FAST_SIM_OPTS)
            st = _compact_stats(s_res.stats)
            b_ret = _slice_bench_return(bench["equity"], t0_idx, t1_idx)
            ex_ret = round(st["total_return"] - b_ret, 4) if st["total_return"] is not None else None
            if st["total_return"] is not None:
                rw_returns.append(st["total_return"])
            if ex_ret is not None:
                rw_excess.append(ex_ret)
            if st["sharpe"] is not None:
                rw_sharpes.append(st["sharpe"])
            if st["max_drawdown"] is not None:
                rw_dds.append(st["max_drawdown"])
            if len(rw_samples) < 20:
                rw_samples.append({
                    "start": str(mm.timestamp_labels[t0_idx])[:10],
                    "end": str(mm.timestamp_labels[t1_idx - 1])[:10],
                    "bars": t1_idx - t0_idx,
                    "benchmark_return": b_ret,
                    "excess_return": ex_ret,
                    **st,
                })
            if (i + 1) % 10 == 0 or i + 1 == cfg.n_random_windows:
                _emit(f"随机时间窗口验证 ({i + 1}/{cfg.n_random_windows})...", 26.0 + 14.0 * (i + 1) / cfg.n_random_windows, "random_windows")

    random_windows = {
        "n_trials": len(rw_returns),
        "positive_ratio": round(sum(1 for r in rw_returns if r > 0) / len(rw_returns), 4) if rw_returns else None,
        "beat_benchmark_ratio": round(sum(1 for e in rw_excess if e > 0) / len(rw_excess), 4) if rw_excess else None,
        "sharpe_positive_ratio": round(sum(1 for r in rw_sharpes if r > 0) / len(rw_sharpes), 4) if rw_sharpes else None,
        "return_quantiles": _quantiles(rw_returns),
        "excess_return_quantiles": _quantiles(rw_excess),
        "sharpe_quantiles": _quantiles(rw_sharpes),
        "drawdown_quantiles": _quantiles(rw_dds),
        "return_histogram": _histogram(rw_returns),
        "excess_histogram": _histogram(rw_excess),
        "samples": sorted(rw_samples, key=lambda x: x.get("total_return") or -999.0),
    }

    # 4. 随机股票子池子采样（双轨：绝对收益 + 跑赢子池自身基准）
    _emit(f"随机股票子池验证 (0/{cfg.n_random_universes})...", 42.0, "random_universes")
    ru_returns: list[float] = []
    ru_excess: list[float] = []
    ru_sharpes: list[float] = []
    if n_sym >= 25:
        sub_k = max(20, min(n_sym - 1, int(n_sym * cfg.universe_subsample_ratio)))
        for i in range(cfg.n_random_universes):
            _check_cancel()
            cols = np.sort(rng.choice(n_sym, size=sub_k, replace=False))
            sub_mm = _slice_market_matrix_symbols(mm, cols)
            s_res = sim.simulate_market_matrix(sub_mm, matcher_cfg, options=_FAST_SIM_OPTS)
            st = _compact_stats(s_res.stats)
            sub_b_ret = _sub_universe_bench_return(sub_mm)
            if st["total_return"] is not None:
                ru_returns.append(st["total_return"])
                ru_excess.append(round(st["total_return"] - sub_b_ret, 4))
            if st["sharpe"] is not None:
                ru_sharpes.append(st["sharpe"])
            if (i + 1) % 10 == 0 or i + 1 == cfg.n_random_universes:
                _emit(f"随机股票子池验证 ({i + 1}/{cfg.n_random_universes})...", 42.0 + 14.0 * (i + 1) / cfg.n_random_universes, "random_universes")

    ru_q = _quantiles(ru_returns)
    ru_cv = (
        round(ru_q["std"] / abs(ru_q["mean"]), 4)
        if ru_q["std"] is not None and ru_q["mean"] is not None and abs(ru_q["mean"]) > 1e-6
        else None
    )
    random_universes = {
        "n_trials": len(ru_returns),
        "universe_size": n_sym,
        "subsample_ratio": cfg.universe_subsample_ratio,
        "positive_ratio": round(sum(1 for r in ru_returns if r > 0) / len(ru_returns), 4) if ru_returns else None,
        "beat_benchmark_ratio": round(sum(1 for e in ru_excess if e > 0) / len(ru_excess), 4) if ru_excess else None,
        "return_quantiles": ru_q,
        "excess_return_quantiles": _quantiles(ru_excess),
        "sharpe_quantiles": _quantiles(ru_sharpes),
        "return_cv": ru_cv,
        "return_histogram": _histogram(ru_returns),
    }

    # 5. 随机盲选安慰剂对照 (Placebo Monte Carlo)
    _emit(f"随机盲选安慰剂对照 (0/{cfg.n_placebo_trials})...", 58.0, "random_placebo")
    random_placebo = _run_placebo_slice(
        mm,
        matcher_cfg,
        sim,
        rng,
        cfg.n_placebo_trials,
        open_st["sharpe"],
        open_st["total_return"],
        progress_cb=lambda done, tot: _emit(
            f"随机盲选安慰剂对照 ({done}/{tot})...",
            58.0 + 14.0 * done / max(1, tot),
            "random_placebo",
        ),
        cancel_check=_check_cancel,
    )

    # 6. 参数邻域扰动高原 & CSCV/PBO
    if mode_applied == "evaluate_holdout":
        # Keep final data sealed from parameter search. Reuse a separately-run
        # research report for sensitivity instead of grading new candidates after unsealing.
        param_robustness = {"status": "skipped", "reason": "正式盲测不在封存样本上重跑候选参数；请使用拆封前的参数稳健性报告。"}
    elif cfg.enable_param_perturbation and cfg.max_param_neighbors > 0:
        _emit("参数邻域扰动高原与 CSCV/PBO...", 74.0, "param_robustness")
        param_robustness = _compute_param_robustness(
            strategy=strategy,
            strategy_engine=strategy_engine,
            real_service=real_service,
            base_kwargs=base_kwargs,
            base_params=resolved_base_params,
            baseline_sharpe=open_st["sharpe"],
            bench_regime=bench["regime"],
            max_neighbors=cfg.max_param_neighbors,
            purge_bars=cfg.purge_bars,
            cancel_event=cancel_event,
            progress_cb=lambda done, tot: _emit(
                f"参数邻域扰动 ({done}/{tot})...",
                74.0 + 10.0 * done / max(1, tot),
                "param_robustness",
            ),
        )
    else:
        param_robustness = {"status": "skipped", "reason": "已关闭参数邻域扰动与 CSCV/PBO"}

    # 7. 合成零 Alpha 随机行情反证（严格因果对数正态鞅 + 对偶路径）
    _emit("合成零 Alpha 随机行情反证...", 85.0, "synthetic")
    required_f = set(getattr(strategy, "required_features", ()) or ())
    from app.backtest.fundamentals import FUNDAMENTAL_FACTOR_NAMES

    uses_fundamentals = bool(required_f & FUNDAMENTAL_FACTOR_NAMES)
    if cfg.n_synthetic_markets <= 0:
        synthetic: dict[str, Any] = {"status": "skipped", "reason": "已配置跳过合成随机行情"}
    elif uses_fundamentals:
        synthetic = {"status": "skipped", "reason": "策略依赖财务/分红基本面数据，跳过纯价量合成行情反证"}
    else:
        syn_returns: list[float] = []
        syn_sharpes: list[float] = []
        syn_trades: list[int] = []
        crash_count = 0
        warmup = 70
        for i in range(cfg.n_synthetic_markets):
            _check_cancel()
            try:
                synth_panel = _generate_synthetic_random_panel(
                    n_days=warmup + cfg.synthetic_bars,
                    n_stocks=cfg.synthetic_stocks,
                    seed=cfg.seed + 10_000 + (i // 2),
                    antithetic=bool(i % 2 == 1),
                )
                st = _run_synthetic_single(strategy, strategy_engine, overrides, synth_panel, matcher_cfg, sim)
                if st["total_return"] is not None:
                    syn_returns.append(st["total_return"])
                if st["sharpe"] is not None:
                    syn_sharpes.append(st["sharpe"])
                syn_trades.append(st["n_trades"])
            except Exception as exc:  # noqa: BLE001
                crash_count += 1
                if crash_count == 1:
                    logger.warning("合成随机行情执行失败 (%s): %s", cfg.strategy_id, exc)
            if (i + 1) % 5 == 0 or i + 1 == cfg.n_synthetic_markets:
                _emit(f"合成随机行情反证 ({i + 1}/{cfg.n_synthetic_markets})...", 85.0 + 10.0 * (i + 1) / cfg.n_synthetic_markets, "synthetic")

        if syn_returns:
            pos_ratio = sum(1 for r in syn_returns if r > 0) / len(syn_returns)
            mean_sr = sum(syn_sharpes) / len(syn_sharpes) if syn_sharpes else 0.0
            mean_trades = sum(syn_trades) / len(syn_trades) if syn_trades else 0.0
            leak_suspect = bool(pos_ratio > 0.70 and mean_sr > 0.45 and mean_trades >= 5)
            synthetic = {
                "status": "ok",
                "n_trials": cfg.n_synthetic_markets,
                "n_ok": len(syn_returns),
                "crash_count": crash_count,
                "positive_ratio": round(pos_ratio, 4),
                "mean_return": round(sum(syn_returns) / len(syn_returns), 4),
                "median_return": round(float(np.median(syn_returns)), 4),
                "mean_sharpe": round(mean_sr, 4),
                "mean_trades": round(mean_trades, 1),
                "leak_suspect": leak_suspect,
                "return_histogram": _histogram(syn_returns),
            }
        else:
            synthetic = {
                "status": "skipped",
                "reason": f"合成随机行情全部失败 (crash={crash_count})，可能依赖额外扩展字段",
            }

    # 8. 收益集中度审计 + 逐年表现
    concentration = _compute_concentration(res_open.trades, res_open.equity_curve, cfg.initial_capital)

    # 8b. 复权口径对照 (qfq vs hfq) 与点时样本池审计 (P2-1)
    from app.backtest.pit_universe import get_pit_universe_summary

    pit_summary = get_pit_universe_summary(data_dir)
    basis_audit: dict[str, Any] = {
        "pit_universe": pit_summary,
        "primary_basis": cfg.price_basis,
        "compare_basis": "hfq" if cfg.price_basis == "qfq" else "qfq",
        "compare_status": "skipped",
        "qfq_vs_hfq_sharpe_diff": None,
        "qfq_vs_hfq_return_diff": None,
        "compare_stats": None,
        "warning": None,
    }
    if cfg.enable_price_basis_audit:
        _emit("复权口径对照审计 (qfq vs hfq)...", 97.0, "basis_audit")
        try:
            compare_basis: Literal["qfq", "hfq"] = "hfq" if cfg.price_basis == "qfq" else "qfq"
            cmp_cfg = StrategyBacktestConfig(
                strategy_id=cfg.strategy_id,
                symbols=None,
                start=effective_start,
                end=effective_end,
                params=ov_params,
                overrides=overrides or None,
                matching="open_t+1",
                entry_fill="open_t+1",
                exit_fill="open_t+1",
                commission_pct=cfg.commission_pct,
                stamp_tax_pct=cfg.stamp_tax_pct,
                slippage_bps=cfg.slippage_bps,
                max_positions=cfg.max_positions,
                initial_capital=cfg.initial_capital,
                mode="position",
                asset_type=cfg.asset_type,
                price_basis=compare_basis,
            )
            cmp_service = StrategyBacktestService(backtest_engine, strategy_engine)
            cmp_res = cmp_service.run(cmp_cfg, cancel_event=cancel_event)
            if not cmp_res.error:
                cmp_st = _compact_stats(cmp_res.stats)
                q_sr = open_st["sharpe"] if cfg.price_basis == "qfq" else cmp_st["sharpe"]
                h_sr = cmp_st["sharpe"] if cfg.price_basis == "qfq" else open_st["sharpe"]
                q_ret = open_st["total_return"] if cfg.price_basis == "qfq" else cmp_st["total_return"]
                h_ret = cmp_st["total_return"] if cfg.price_basis == "qfq" else open_st["total_return"]
                sr_diff = round(q_sr - h_sr, 4) if (q_sr is not None and h_sr is not None) else None
                ret_diff = round(q_ret - h_ret, 4) if (q_ret is not None and h_ret is not None) else None
                basis_audit.update({
                    "compare_status": "ok",
                    "compare_stats": cmp_st,
                    "qfq_vs_hfq_sharpe_diff": sr_diff,
                    "qfq_vs_hfq_return_diff": ret_diff,
                    "warning": (
                        f"静态前复权(qfq)夏普较后复权(hfq)高出 {sr_diff:.2f}，存在除权锚点失真风险，建议以后复权或动态复权复核。"
                        if sr_diff is not None and sr_diff > 0.30
                        else None
                    ),
                })
            else:
                basis_audit["compare_status"] = f"error: {cmp_res.error}"
        except Exception as exc:  # noqa: BLE001
            basis_audit["compare_status"] = f"skipped: {exc}"

    # 8c. 策略库正交性与残差 Alpha 检测
    orthogonality: dict[str, Any] = {
        "status": "skipped",
        "verdict": "insufficient",
        "reason": "未启用策略库正交性检测",
        "peers_evaluated": 0,
        "peers": [],
        "warnings": [],
    }
    if cfg.enable_orthogonality:
        _emit("策略库正交性与残差 Alpha 检测...", 98.0, "orthogonality")
        try:
            from app.backtest.orthogonality import evaluate_strategy_orthogonality

            orthogonality = evaluate_strategy_orthogonality(
                strategy_id=cfg.strategy_id,
                target_equity_curve=res_open.equity_curve,
                target_trades=res_open.trades,
                start=effective_start,
                end=effective_end,
                backtest_engine=backtest_engine,
                strategy_engine=strategy_engine,
                asset_type=cfg.asset_type,
                entry_fill="open_t+1",
                exit_fill="open_t+1",
                max_positions=cfg.max_positions,
                initial_capital=cfg.initial_capital,
                commission_pct=cfg.commission_pct,
                stamp_tax_pct=cfg.stamp_tax_pct,
                slippage_bps=cfg.slippage_bps,
                price_basis=cfg.price_basis,
                max_peers=cfg.max_orthogonality_peers,
                cancel_event=cancel_event,
                progress_cb=lambda msg: _emit(msg, 98.5, "orthogonality"),
            )
        except Exception as exc:
            if "cancelled" in str(exc).lower():
                raise
            logger.warning("策略库正交性检测跳过 (%s): %s", cfg.strategy_id, exc)
            orthogonality = {
                "status": "skipped",
                "verdict": "insufficient",
                "reason": f"正交性检测异常: {exc}",
                "peers_evaluated": 0,
                "peers": [],
                "warnings": [],
            }

    # 9. 记录实验账本 & 计算 DSR；如为拆封盲测验收则登记 Holdout Vault 验收审计
    n_obs, skew, kurt = _daily_returns_moments(res_open.equity_curve)
    eff_cfg_dict = _config_to_dict(cfg)
    eff_cfg_dict["start"] = effective_start.isoformat()
    eff_cfg_dict["end"] = effective_end.isoformat()

    research_ledger.record_experiment(
        data_dir,
        strategy_id=cfg.strategy_id,
        source="overfit_lab",
        config={**eff_cfg_dict, "overrides": overrides},
        n_trials_added=max(1, int(param_robustness.get("n_attempted") or 1)),
        sharpe=open_st["sharpe"],
        total_return=open_st["total_return"],
        max_drawdown=open_st["max_drawdown"],
        n_trades=open_st["n_trades"],
        n_obs=n_obs,
        entry_fill="open_t+1",
        exit_fill="open_t+1",
        start=effective_start.isoformat(),
        end=effective_end.isoformat(),
    )
    dsr_ledger = research_ledger.summarize_strategy_ledger(
        data_dir,
        cfg.strategy_id,
        current_sharpe=open_st["sharpe"],
        n_obs=n_obs,
        skewness=skew,
        kurtosis=kurt,
    )

    if mode_applied == "evaluate_holdout" and cutoff_d is not None:
        # Log access even for an inadequate sample, but do not certify it as a valid blind test.
        valid_holdout = temporal_oos.get("split_type") == "holdout_vault"
        holdout_vault.record_holdout_evaluation(
            data_dir,
            strategy_id=cfg.strategy_id,
            source="overfit_lab",
            note=(f"IS 至 {cutoff_d.isoformat()} / 锁定留出已访问" if valid_holdout else "锁定期验收尝试：样本不足，未形成有效盲测"),
            reference_date=today_ref,
        )
        holdout_info["evaluated"] = valid_holdout

    verdict = _compute_verdict(
        baselines=baselines,
        market_context=market_context,
        temporal_oos=temporal_oos,
        param_robustness=param_robustness,
        random_windows=random_windows,
        random_universes=random_universes,
        random_placebo=random_placebo,
        synthetic=synthetic,
        concentration=concentration,
        basis_audit=basis_audit,
        dsr_ledger=dsr_ledger,
        orthogonality=orthogonality,
    )

    report = _sanitize_json({
        "run_id": run_id,
        "evidence_protocol": _EVIDENCE_PROTOCOL,
        "ts": int(time.time() * 1000),
        "strategy_id": cfg.strategy_id,
        "strategy_name": str(strategy.meta.get("name") or cfg.strategy_id),
        "strategy_source": str(getattr(strategy, "source", "builtin")),
        "execution_backend": str(getattr(strategy, "execution_backend", "")),
        "config": eff_cfg_dict,
        "matrix_shape": {"bars": t_len, "symbols": n_sym},
        "market_context": market_context,
        "holdout_vault": holdout_info,
        "baselines": baselines,
        "temporal_oos": temporal_oos,
        "param_robustness": param_robustness,
        "random_windows": random_windows,
        "random_universes": random_universes,
        "random_placebo": random_placebo,
        "synthetic_random_markets": synthetic,
        "concentration": concentration,
        "universe_and_basis_audit": basis_audit,
        "orthogonality": orthogonality,
        "dsr_ledger": dsr_ledger,
        "verdict": verdict,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    })

    try:
        save_latest_report(data_dir, cfg.strategy_id, report)
    except OSError as exc:
        logger.warning("保存防过拟合验证报告失败 (%s): %s", cfg.strategy_id, exc)

    _emit("验证完成", 100.0, "done")
    return report
