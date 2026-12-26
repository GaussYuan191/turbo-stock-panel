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


def save_latest_report(data_dir: Path, strategy_id: str, report: dict[str, Any]) -> None:
    base = _reports_dir(data_dir)
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{_safe_report_name(strategy_id)}.json"
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text(
        json.dumps(_sanitize_json(report), ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    os.replace(tmp, path)


def load_latest_report(data_dir: Path, strategy_id: str) -> dict[str, Any] | None:
    path = _reports_dir(data_dir) / f"{_safe_report_name(strategy_id)}.json"
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else None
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
            verdict = loaded.get("verdict") or {}
            cfg = loaded.get("config") or {}
            out[sid] = {
                "run_id": loaded.get("run_id"),
                "ts": loaded.get("ts"),
                "score": verdict.get("score"),
                "status": verdict.get("status"),
                "start": cfg.get("start"),
                "end": cfg.get("end"),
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


def _generate_synthetic_random_panel(
    *,
    n_days: int,
    n_stocks: int,
    seed: int,
    start_date: date = date(2022, 1, 3),
) -> pl.DataFrame:
    """生成零漂移、波动率聚集、含涨跌停约束与常用技术列的随机 A 股 OHLCV 面板。"""
    rng = np.random.default_rng(seed)

    # 交易日序列（跳过周末）
    dates: list[date] = []
    cur = start_date
    while len(dates) < n_days:
        if cur.weekday() < 5:
            dates.append(cur)
        cur += timedelta(days=1)

    # 零漂移市场因子 + 个股特异噪声（模拟横截面相关性）
    mkt_ret = rng.normal(0.0, 0.011, size=n_days)
    vol_state = np.ones(n_days, dtype=np.float64)
    for t in range(1, n_days):
        vol_state[t] = 0.85 * vol_state[t - 1] + 0.15 * (0.6 + abs(mkt_ret[t - 1]) / 0.011)

    beta = rng.uniform(0.6, 1.4, size=(1, n_stocks))
    idio_std = rng.uniform(0.014, 0.028, size=(1, n_stocks))
    raw_ret = mkt_ret[:, None] * beta + rng.normal(0.0, 1.0, size=(n_days, n_stocks)) * idio_std * vol_state[:, None]
    # 强制去均值保持严格零漂移（防止单次样本偶然牛熊）
    raw_ret = raw_ret - np.mean(raw_ret, axis=0, keepdims=True)
    # A 股 10% 涨跌停截断
    daily_ret = np.clip(raw_ret, -0.099, 0.099)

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
    float_mv = float_shares * close
    market_cap = float_mv * rng.uniform(1.0, 1.4, size=(1, n_stocks))
    turnover_rate = np.clip(volume / float_shares * 100.0, 0.05, 45.0)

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
        "change_pct": daily_ret.T.ravel(),
        "turnover_rate": turnover_rate.T.ravel(),
        "float_mv": float_mv.T.ravel(),
        "market_cap": market_cap.T.ravel(),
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
            field_columns={"signal_limit_up", "signal_limit_down", "consecutive_limit_ups", "turnover_rate", "float_mv", "market_cap", "amount"},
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
            field_columns={"signal_limit_up", "signal_limit_down", "consecutive_limit_ups", "turnover_rate", "float_mv", "market_cap", "amount"},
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


def _compute_verdict(
    *,
    baselines: dict[str, Any],
    random_windows: dict[str, Any],
    random_universes: dict[str, Any],
    random_placebo: dict[str, Any],
    synthetic: dict[str, Any],
    concentration: dict[str, Any],
    dsr_ledger: dict[str, Any],
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    # 1. 执行口径与滑点衰减
    fill_decay = baselines.get("fill_sharpe_decay_pct")
    slip_sr = (baselines.get("open_high_slip") or {}).get("sharpe")
    open_sr = (baselines.get("open_t1") or {}).get("sharpe")
    if open_sr is None or slip_sr is None:
        checks.append({"id": "execution", "label": "执行口径与滑点", "status": "skip", "metric": "—", "threshold": "次开与3×滑点稳健", "detail": "基准夏普缺失"})
    elif open_sr > 0 and slip_sr > 0 and (fill_decay is None or fill_decay <= 0.45):
        checks.append({"id": "execution", "label": "执行口径与滑点", "status": "pass", "metric": f"次开SR {open_sr:.2f} / 高滑点 {slip_sr:.2f}", "threshold": "高滑点SR > 0 且衰减 ≤ 45%", "detail": "切换次日开盘与高滑点后仍保持正夏普"})
    elif slip_sr > 0 or (fill_decay is not None and fill_decay <= 0.7):
        checks.append({"id": "execution", "label": "执行口径与滑点", "status": "warn", "metric": f"次开SR {open_sr:.2f} / 高滑点 {slip_sr:.2f}", "threshold": "高滑点SR > 0 且衰减 ≤ 45%", "detail": "对成交价或滑点较敏感，建议实盘控制冲击成本"})
    else:
        checks.append({"id": "execution", "label": "执行口径与滑点", "status": "fail", "metric": f"次开SR {open_sr:.2f} / 高滑点 {slip_sr:.2f}", "threshold": "高滑点SR > 0 且衰减 ≤ 45%", "detail": "高度依赖收盘成交或低滑点，存在执行失真风险"})

    # 2. 随机时间窗稳定性
    rw_pos = random_windows.get("positive_ratio")
    if rw_pos is None:
        checks.append({"id": "random_windows", "label": "随机时间窗", "status": "skip", "metric": "—", "threshold": "正收益窗 ≥ 65%", "detail": "样本不足"})
    elif rw_pos >= 0.65:
        checks.append({"id": "random_windows", "label": "随机时间窗", "status": "pass", "metric": f"正收益 {rw_pos:.0%}", "threshold": "≥ 65%", "detail": f"共 {random_windows.get('n_trials', 0)} 个随机窗口验证稳定"})
    elif rw_pos >= 0.45:
        checks.append({"id": "random_windows", "label": "随机时间窗", "status": "warn", "metric": f"正收益 {rw_pos:.0%}", "threshold": "≥ 65%", "detail": "部分行情窗口亏损，有阶段性风格依赖"})
    else:
        checks.append({"id": "random_windows", "label": "随机时间窗", "status": "fail", "metric": f"正收益 {rw_pos:.0%}", "threshold": "≥ 65%", "detail": "多数随机窗口不赚钱，可能只踩中单段牛市"})

    # 3. 随机子池分散度
    ru_pos = random_universes.get("positive_ratio")
    if ru_pos is None:
        checks.append({"id": "random_universes", "label": "随机股票子池", "status": "skip", "metric": "—", "threshold": "正收益子池 ≥ 70%", "detail": "标的数不足或未运行"})
    elif ru_pos >= 0.70:
        checks.append({"id": "random_universes", "label": "随机股票子池", "status": "pass", "metric": f"正收益 {ru_pos:.0%}", "threshold": "≥ 70%", "detail": "信号在随机子池中普遍有效，不靠个别妖股"})
    elif ru_pos >= 0.50:
        checks.append({"id": "random_universes", "label": "随机股票子池", "status": "warn", "metric": f"正收益 {ru_pos:.0%}", "threshold": "≥ 70%", "detail": "子池间波动较大，存在标的集中风险"})
    else:
        checks.append({"id": "random_universes", "label": "随机股票子池", "status": "fail", "metric": f"正收益 {ru_pos:.0%}", "threshold": "≥ 70%", "detail": "抽掉部分股票后收益崩溃，高度依赖少数标的"})

    # 4. 随机盲选安慰剂对照
    p_sr = random_placebo.get("p_value_sharpe")
    if p_sr is None:
        checks.append({"id": "placebo", "label": "随机盲选安慰剂", "status": "skip", "metric": "—", "threshold": "p ≤ 0.05", "detail": "未产生足够交易"})
    elif p_sr <= 0.05:
        checks.append({"id": "placebo", "label": "随机盲选安慰剂", "status": "pass", "metric": f"p = {p_sr:.3f}", "threshold": "≤ 0.05", "detail": "显著跑赢同频次随机盲选，选股规则具备真实区分力"})
    elif p_sr <= 0.20:
        checks.append({"id": "placebo", "label": "随机盲选安慰剂", "status": "warn", "metric": f"p = {p_sr:.3f}", "threshold": "≤ 0.05", "detail": "仅弱于随机分布显著水平，需进一步检验"})
    else:
        checks.append({"id": "placebo", "label": "随机盲选安慰剂", "status": "fail", "metric": f"p = {p_sr:.3f}", "threshold": "≤ 0.05", "detail": "未能显著跑赢随机盲选，收益可能源于仓位/市场贝塔"})

    # 5. 合成零 Alpha 随机行情反证
    if synthetic.get("status") != "ok":
        checks.append({"id": "synthetic", "label": "合成随机行情反证", "status": "skip", "metric": "已跳过", "threshold": "不应虚高盈利", "detail": synthetic.get("reason") or "策略依赖财务或分钟数据"})
    elif synthetic.get("leak_suspect"):
        checks.append({"id": "synthetic", "label": "合成随机行情反证", "status": "fail", "metric": f"正收益 {synthetic.get('positive_ratio', 0):.0%}", "threshold": "零Alpha不应持续高夏普", "detail": "在纯随机游走中仍持续大幅盈利，高度怀疑存在前视或代码偏差"})
    else:
        checks.append({"id": "synthetic", "label": "合成随机行情反证", "status": "pass", "metric": f"均值SR {synthetic.get('mean_sharpe', 0):.2f}", "threshold": "无持续虚高盈利", "detail": f"共 {synthetic.get('n_ok', 0)} 个随机市场未检出异常 Alpha 泄漏"})

    # 6. DSR 多重检验校正
    dsr = (dsr_ledger.get("dsr") or {})
    dsr_p = dsr.get("dsr_probability")
    n_trials = dsr.get("n_trials", 1)
    if dsr_p is None:
        checks.append({"id": "dsr", "label": "DSR 多重检验", "status": "skip", "metric": "—", "threshold": "DSR ≥ 0.80", "detail": "样本观测不足"})
    elif dsr_p >= 0.90:
        checks.append({"id": "dsr", "label": "DSR 多重检验", "status": "pass", "metric": f"DSR {dsr_p:.2f} (N={n_trials})", "threshold": "≥ 0.90", "detail": "经累计试验次数惩罚后夏普仍具显著性"})
    elif dsr_p >= 0.60:
        checks.append({"id": "dsr", "label": "DSR 多重检验", "status": "warn", "metric": f"DSR {dsr_p:.2f} (N={n_trials})", "threshold": "≥ 0.90", "detail": "累计试错较多，存在一定选择偏差"})
    else:
        checks.append({"id": "dsr", "label": "DSR 多重检验", "status": "fail", "metric": f"DSR {dsr_p:.2f} (N={n_trials})", "threshold": "≥ 0.90", "detail": "经多重检验惩罚后统计显著性不足"})

    # 综合评分（仅统计非 skip 维度并等比归一到 0-100）
    score_map = {"pass": 100.0, "warn": 55.0, "fail": 10.0}
    active_scores = [score_map[c["status"]] for c in checks if c["status"] in score_map]
    total_score = round(sum(active_scores) / len(active_scores)) if active_scores else 0
    fails = sum(1 for c in checks if c["status"] == "fail")
    top3_sym_share = concentration.get("top3_symbols_share")
    if top3_sym_share is not None and top3_sym_share > 0.6:
        total_score = max(0, total_score - 10)

    if fails >= 2 or total_score < 50:
        status = "high_risk"
        summary = "高危过拟合：多个随机化反证未通过，不建议直接实盘或放大仓位。"
    elif fails == 1 or total_score < 78:
        status = "watch"
        summary = "需警惕：部分维度存在敏感性或显著性不足，建议先在模拟盘观察并缩减参数自由度。"
    else:
        status = "passed"
        summary = "通过随机化验证：策略在多维扰动与安慰剂对照下表现稳健，可进入模拟盘前瞻观察。"

    return {
        "score": total_score,
        "status": status,
        "summary": summary,
        "checks": checks,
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

    _emit("运行基准 A：信号日收盘口径 (close_t)...", 5.0, "baseline")
    base_kwargs = dict(
        strategy_id=cfg.strategy_id,
        symbols=None,
        start=cfg.start,
        end=cfg.end,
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

    _emit("运行基准 B：次日开盘口径 (open_t+1) 并捕获矩阵...", 15.0, "baseline")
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

    sim = LegacySimulator()
    high_slip_bps = max(float(cfg.slippage_bps) * 3.0, 15.0)
    high_slip_cfg = replace(matcher_cfg, slippage_bps=high_slip_bps)
    res_high_slip = sim.simulate_market_matrix(mm, high_slip_cfg, options=_FAST_SIM_OPTS)

    close_st = _compact_stats(res_close.stats) if not res_close.error else None
    open_st = _compact_stats(res_open.stats)
    high_slip_st = _compact_stats(res_high_slip.stats)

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

    # 2. 随机时间窗口子采样
    _emit(f"随机时间窗口验证 (0/{cfg.n_random_windows})...", 25.0, "random_windows")
    rw_returns: list[float] = []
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
            if st["total_return"] is not None:
                rw_returns.append(st["total_return"])
            if st["sharpe"] is not None:
                rw_sharpes.append(st["sharpe"])
            if st["max_drawdown"] is not None:
                rw_dds.append(st["max_drawdown"])
            if len(rw_samples) < 20:
                rw_samples.append({
                    "start": str(mm.timestamp_labels[t0_idx])[:10],
                    "end": str(mm.timestamp_labels[t1_idx - 1])[:10],
                    "bars": t1_idx - t0_idx,
                    **st,
                })
            if (i + 1) % 10 == 0 or i + 1 == cfg.n_random_windows:
                _emit(f"随机时间窗口验证 ({i + 1}/{cfg.n_random_windows})...", 25.0 + 18.0 * (i + 1) / cfg.n_random_windows, "random_windows")

    random_windows = {
        "n_trials": len(rw_returns),
        "positive_ratio": round(sum(1 for r in rw_returns if r > 0) / len(rw_returns), 4) if rw_returns else None,
        "sharpe_positive_ratio": round(sum(1 for r in rw_sharpes if r > 0) / len(rw_sharpes), 4) if rw_sharpes else None,
        "return_quantiles": _quantiles(rw_returns),
        "sharpe_quantiles": _quantiles(rw_sharpes),
        "drawdown_quantiles": _quantiles(rw_dds),
        "return_histogram": _histogram(rw_returns),
        "samples": sorted(rw_samples, key=lambda x: x.get("total_return") or -999.0),
    }

    # 3. 随机股票子池子采样
    _emit(f"随机股票子池验证 (0/{cfg.n_random_universes})...", 45.0, "random_universes")
    ru_returns: list[float] = []
    ru_sharpes: list[float] = []
    if n_sym >= 25:
        sub_k = max(20, min(n_sym - 1, int(n_sym * cfg.universe_subsample_ratio)))
        for i in range(cfg.n_random_universes):
            _check_cancel()
            cols = np.sort(rng.choice(n_sym, size=sub_k, replace=False))
            sub_mm = _slice_market_matrix_symbols(mm, cols)
            s_res = sim.simulate_market_matrix(sub_mm, matcher_cfg, options=_FAST_SIM_OPTS)
            st = _compact_stats(s_res.stats)
            if st["total_return"] is not None:
                ru_returns.append(st["total_return"])
            if st["sharpe"] is not None:
                ru_sharpes.append(st["sharpe"])
            if (i + 1) % 10 == 0 or i + 1 == cfg.n_random_universes:
                _emit(f"随机股票子池验证 ({i + 1}/{cfg.n_random_universes})...", 45.0 + 18.0 * (i + 1) / cfg.n_random_universes, "random_universes")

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
        "return_quantiles": ru_q,
        "sharpe_quantiles": _quantiles(ru_sharpes),
        "return_cv": ru_cv,
        "return_histogram": _histogram(ru_returns),
    }

    # 4. 随机盲选安慰剂对照 (Placebo Monte Carlo)
    _emit(f"随机盲选安慰剂对照 (0/{cfg.n_placebo_trials})...", 64.0, "random_placebo")
    daily_counts = np.asarray(mm.entry, dtype=np.int32).sum(axis=1)
    eligible_per_day = [
        np.flatnonzero(np.asarray(mm.tradable[t], dtype=bool) & ~np.asarray(mm.limit_up_locked[t], dtype=bool))
        for t in range(t_len)
    ]
    pl_returns: list[float] = []
    pl_sharpes: list[float] = []
    total_entries = int(daily_counts.sum())
    if total_entries > 0:
        for i in range(cfg.n_placebo_trials):
            _check_cancel()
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
            row_idx = np.broadcast_to(np.arange(t_len, dtype=np.int32)[:, None], (t_len, n_sym))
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
            if (i + 1) % 10 == 0 or i + 1 == cfg.n_placebo_trials:
                _emit(f"随机盲选安慰剂对照 ({i + 1}/{cfg.n_placebo_trials})...", 64.0 + 18.0 * (i + 1) / cfg.n_placebo_trials, "random_placebo")

    real_sr = open_st["sharpe"]
    real_ret = open_st["total_return"]
    p_val_sr = (
        round((sum(1 for v in pl_sharpes if v >= real_sr) + 1) / (len(pl_sharpes) + 1), 4)
        if pl_sharpes and real_sr is not None
        else None
    )
    p_val_ret = (
        round((sum(1 for v in pl_returns if v >= real_ret) + 1) / (len(pl_returns) + 1), 4)
        if pl_returns and real_ret is not None
        else None
    )
    pl_sr_q = _quantiles(pl_sharpes)
    z_sr = (
        round((real_sr - pl_sr_q["mean"]) / pl_sr_q["std"], 4)
        if real_sr is not None and pl_sr_q["mean"] is not None and pl_sr_q["std"] is not None and pl_sr_q["std"] > 1e-6
        else None
    )
    random_placebo = {
        "n_trials": len(pl_sharpes),
        "real_sharpe": real_sr,
        "real_return": real_ret,
        "p_value_sharpe": p_val_sr,
        "p_value_return": p_val_ret,
        "z_score_sharpe": z_sr,
        "sharpe_quantiles": pl_sr_q,
        "return_quantiles": _quantiles(pl_returns),
        "sharpe_histogram": _histogram(pl_sharpes),
    }

    # 5. 合成零 Alpha 随机行情反证
    _emit("合成零 Alpha 随机行情反证...", 84.0, "synthetic")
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
                    seed=cfg.seed + 10_000 + i,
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
                _emit(f"合成随机行情反证 ({i + 1}/{cfg.n_synthetic_markets})...", 84.0 + 12.0 * (i + 1) / cfg.n_synthetic_markets, "synthetic")

        if syn_returns:
            pos_ratio = sum(1 for r in syn_returns if r > 0) / len(syn_returns)
            mean_sr = sum(syn_sharpes) / len(syn_sharpes) if syn_sharpes else 0.0
            mean_trades = sum(syn_trades) / len(syn_trades) if syn_trades else 0.0
            leak_suspect = bool(pos_ratio > 0.75 and mean_sr > 0.5 and mean_trades >= 5)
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

    # 6. 收益集中度审计 + 逐年表现
    concentration = _compute_concentration(res_open.trades, res_open.equity_curve, cfg.initial_capital)

    # 6b. 复权口径对照 (qfq vs hfq) 与点时样本池审计 (P2-1)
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
                start=cfg.start,
                end=cfg.end,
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

    # 7. 记录实验账本 & 计算 DSR
    n_obs, skew, kurt = _daily_returns_moments(res_open.equity_curve)
    research_ledger.record_experiment(
        data_dir,
        strategy_id=cfg.strategy_id,
        source="overfit_lab",
        config={**_config_to_dict(cfg), "overrides": overrides},
        n_trials_added=1,
        sharpe=open_st["sharpe"],
        total_return=open_st["total_return"],
        max_drawdown=open_st["max_drawdown"],
        n_trades=open_st["n_trades"],
        n_obs=n_obs,
        entry_fill="open_t+1",
        exit_fill="open_t+1",
        start=cfg.start.isoformat(),
        end=cfg.end.isoformat(),
    )
    dsr_ledger = research_ledger.summarize_strategy_ledger(
        data_dir,
        cfg.strategy_id,
        current_sharpe=open_st["sharpe"],
        n_obs=n_obs,
        skewness=skew,
        kurtosis=kurt,
    )

    verdict = _compute_verdict(
        baselines=baselines,
        random_windows=random_windows,
        random_universes=random_universes,
        random_placebo=random_placebo,
        synthetic=synthetic,
        concentration=concentration,
        dsr_ledger=dsr_ledger,
    )

    report = _sanitize_json({
        "run_id": run_id,
        "ts": int(time.time() * 1000),
        "strategy_id": cfg.strategy_id,
        "strategy_name": str(strategy.meta.get("name") or cfg.strategy_id),
        "strategy_source": str(getattr(strategy, "source", "builtin")),
        "execution_backend": str(getattr(strategy, "execution_backend", "")),
        "config": _config_to_dict(cfg),
        "matrix_shape": {"bars": t_len, "symbols": n_sym},
        "baselines": baselines,
        "random_windows": random_windows,
        "random_universes": random_universes,
        "random_placebo": random_placebo,
        "synthetic_random_markets": synthetic,
        "concentration": concentration,
        "universe_and_basis_audit": basis_audit,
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
