"""量化盯盘·趋势平台共振 — 窄幅平台放量突破 + 活跃涨停基因缩量回踩双买点策略。

严格逐交易日因果计算（无未来函数），适配全市场回测与自选盯盘池实时信号计算。
出场采用 MA20 破位止损与高位放量派发双风控机制。
"""
from __future__ import annotations

import numpy as np
from _tech_helpers import (
    SWING_SCORING,
    SWING_SCORING_DIRECTIONS,
    TECH_BASIC_FILTER_STOCK,
    market_breadth_above_ma,
)

from app.backtest.matrix import (
    MarketDataMatrix,
    SignalMatrix,
    make_signal_matrix,
    matrix_feature,
    valid_rolling_max,
    valid_rolling_min,
)
from app.backtest.matrix import (
    valid_shift as shift,
)

META = {
    "id": "quant_watch_resonance",
    "name": "量化盯盘·趋势平台共振",
    "description": "窄幅平台放量突破 + 活跃涨停基因缩量回踩双买点，配 MA20 破位与高位放量派发双风控出场",
    "tags": ["量化盯盘", "平台突破", "活跃回踩", "趋势共振"],
    "asset_types": ["stock", "etf"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_STOCK,
    "params": [
        {"id": "confirm_pullback", "label": "研究 · 回踩要求 MA20 走平或向上且高于 MA60", "type": "bool", "default": False},
        {
            "id": "box_days",
            "label": "平台箱体窗口(日)",
            "type": "int",
            "default": 10,
            "min": 5,
            "max": 30,
            "step": 1,
        },
        {
            "id": "box_amp_max",
            "label": "平台振幅上限%",
            "type": "float",
            "default": 10.0,
            "min": 4.0,
            "max": 20.0,
            "step": 0.5,
        },
        {
            "id": "breakout_vol_ratio",
            "label": "突破最低量比",
            "type": "float",
            "default": 1.5,
            "min": 1.0,
            "max": 4.0,
            "step": 0.1,
        },
        {
            "id": "max_change_pct",
            "label": "突破当日涨幅上限%",
            "type": "float",
            "default": 5.5,
            "min": 2.0,
            "max": 10.0,
            "step": 0.5,
        },
        {
            "id": "min_limit_count",
            "label": "近60日最少涨停次数",
            "type": "int",
            "default": 3,
            "min": 2,
            "max": 10,
            "step": 1,
        },
        {
            "id": "pullback_vol_ratio",
            "label": "回踩量比上限",
            "type": "float",
            "default": 1.15,
            "min": 0.5,
            "max": 2.5,
            "step": 0.05,
        },
        {
            "id": "use_market_regime",
            "label": "启用市场宽度过滤",
            "type": "bool",
            "default": True,
        },
        {
            "id": "market_breadth_min",
            "label": "站上MA20占比下限",
            "type": "float",
            "default": 0.40,
            "min": 0.0,
            "max": 0.9,
            "step": 0.05,
        },
        {
            "id": "ma20_break_ratio",
            "label": "MA20破位系数",
            "type": "float",
            "default": 0.96,
            "min": 0.90,
            "max": 1.00,
            "step": 0.01,
        },
        {
            "id": "blowoff_bias20_pct",
            "label": "高位派发乖离阈值%",
            "type": "float",
            "default": 18.0,
            "min": 10.0,
            "max": 35.0,
            "step": 1.0,
        },
    ],
    "scoring": SWING_SCORING,
    "scoring_directions": SWING_SCORING_DIRECTIONS,
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "稳健策略",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 293.22,
        "annual_return_pct": 26.97,
        "max_drawdown_pct": -18.72,
        "sharpe": 1.13,
        "win_rate_pct": 46.15,
        "n_trades": 338,
        "active_years": 6,
        "oos_period": "2018-06-01~2020-12-31",
        "oos_annual_return_pct": 20.12,
        "oos_sharpe": 1.17,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_qw_box_breakout", "signal_qw_active_pullback"]
EXIT_SIGNALS = ["signal_qw_ma20_break", "signal_qw_blowoff"]
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 25


class QuantWatchResonanceStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"open", "high", "low", "close", "volume", "consecutive_limit_ups"})

    def required_warmup_bars(self, params: dict) -> int:
        return max(70, int(params.get("box_days", 10)) + 15)

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        close = np.asarray(market.close, dtype=np.float64)
        open_ = np.asarray(market.open, dtype=np.float64)
        high = np.asarray(market.high, dtype=np.float64)
        low = np.asarray(market.low, dtype=np.float64)
        valid = np.isfinite(close) & (close > 0.0)

        box_days = max(4, int(params.get("box_days", 10)))
        box_amp_max = float(params.get("box_amp_max", 10.0)) / 100.0
        breakout_vol_ratio = float(params.get("breakout_vol_ratio", 1.5))
        max_change_pct = float(params.get("max_change_pct", 5.5)) / 100.0
        min_limit_count = int(params.get("min_limit_count", 3))
        pullback_vol_ratio = float(params.get("pullback_vol_ratio", 1.15))
        ma20_break_ratio = float(params.get("ma20_break_ratio", 0.96))
        blowoff_bias20 = float(params.get("blowoff_bias20_pct", 18.0)) / 100.0

        ma20 = np.asarray(matrix_feature(market, "ma20"), dtype=np.float64)
        ma60 = np.asarray(matrix_feature(market, "ma60"), dtype=np.float64)
        chg = np.asarray(matrix_feature(market, "change_pct"), dtype=np.float64)
        vr5 = np.asarray(matrix_feature(market, "vol_ratio_5d"), dtype=np.float64)
        lu60 = np.asarray(matrix_feature(market, "limit_up_count_60d"), dtype=np.float64)

        ma20_up = ma20 >= shift(ma20, 3)
        with np.errstate(divide="ignore", invalid="ignore"):
            bias20 = np.where(ma20 > 0.0, (close - ma20) / ma20, np.nan)
            prior_hi = shift(valid_rolling_max(high, valid, box_days), 1)
            prior_lo = shift(valid_rolling_min(low, valid, box_days), 1)
            box_amp = np.where(close > 0.0, (prior_hi - prior_lo) / close, np.nan)

        # 买点 0: 窄幅平台放量突破 (多头趋势 + 不追高 + 低乖离)
        pat_box_breakout = (
            valid
            & (box_amp <= box_amp_max)
            & (close > prior_hi)
            & (close > ma20)
            & (ma20 > ma60)
            & ma20_up
            & (vr5 >= breakout_vol_ratio)
            & (chg >= 0.005)
            & (chg <= max_change_pct)
            & (bias20 <= 0.10)
        )

        # 买点 1: 活跃涨停基因缩量回踩 (股性活跃 + 守住MA20 + 休整缩量)
        pat_active_pullback = (
            valid
            & (lu60 >= min_limit_count)
            & (close > ma20)
            & (vr5 <= pullback_vol_ratio)
            & (chg >= -0.03)
            & (chg <= 0.06)
        )

        if params.get("confirm_pullback", False):
            pat_active_pullback &= ma20_up & (ma20 > ma60)
        entry = pat_box_breakout | pat_active_pullback
        if params.get("use_market_regime", True):
            breadth_min = float(params.get("market_breadth_min", 0.40))
            entry = entry & (market_breadth_above_ma(market, 20) >= breadth_min)

        # 出场 1: 高位放量派发 (高乖离 + 放量收阴或长上影)
        body = np.abs(close - open_)
        upper_shadow = high - np.maximum(close, open_)
        blowoff = (
            valid
            & (bias20 >= blowoff_bias20)
            & (vr5 >= 2.2)
            & ((close < open_) | (upper_shadow > body * 1.5))
        )
        # 出场 0: 有效跌破 MA20
        ma20_break = valid & np.isfinite(ma20) & (ma20 > 0.0) & (close < ma20 * ma20_break_ratio)
        exit_ = ma20_break | blowoff

        entry_code = np.full(market.shape, -1, dtype=np.int16)
        entry_code = np.where(pat_active_pullback & entry, 1, entry_code)
        entry_code = np.where(pat_box_breakout & entry, 0, entry_code)

        exit_code = np.full(market.shape, -1, dtype=np.int16)
        exit_code = np.where(ma20_break, 0, exit_code)
        exit_code = np.where(blowoff, 1, exit_code)

        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=entry_code,
            exit_signal_code=exit_code,
            entry_signal_ids=("signal_qw_box_breakout", "signal_qw_active_pullback"),
            exit_signal_ids=("signal_qw_ma20_break", "signal_qw_blowoff"),
        )


MATRIX_STRATEGY = QuantWatchResonanceStrategy()
