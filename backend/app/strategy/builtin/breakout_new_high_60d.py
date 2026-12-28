"""放量创60日新高 — 突破前期高点平台 + 量能确认"""

import numpy as np
from _tech_helpers import (
    SWING_SCORING,
    SWING_SCORING_DIRECTIONS,
    TECH_BASIC_FILTER_ANY,
    close_in_upper_third,
    market_breadth_above_ma,
)

from app.backtest.matrix import (
    MarketDataMatrix,
    SignalMatrix,
    make_signal_matrix,
    matrix_feature,
)
from app.backtest.matrix import (
    valid_shift as shift,
)

META = {
    "id": "breakout_new_high_60d",
    "name": "放量创60日新高",
    "description": "收盘突破此前60日最高收盘价, 量比配合, 趋势强度确认",
    "tags": ["突破", "新高"],
    "asset_types": ["stock", "etf"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_ANY,
    "params": [
        {"id": "confirm_close", "label": "研究 · 收盘位于当日振幅上三分之一", "type": "bool", "default": False},
        {"id": "require_volume", "label": "要求量比配合", "type": "bool", "default": True},
        {
            "id": "vol_ratio_min",
            "label": "最低量比",
            "type": "float",
            "default": 1.3,
            "min": 0.5,
            "max": 5.0,
            "step": 0.1,
        },
        {
            "id": "min_change_pct",
            "label": "最低当日涨幅%",
            "type": "float",
            "default": 2.0,
            "min": 0.0,
            "max": 10.0,
            "step": 0.5,
        },
        {"id": "max_change_pct", "label": "当日涨幅上限%", "type": "float", "default": 5.5, "min": 2.0, "max": 10.0, "step": 0.5},
        {"id": "use_market_regime", "label": "启用市场宽度过滤", "type": "bool", "default": True},
        {"id": "market_breadth_min", "label": "站上MA20占比下限", "type": "float", "default": 0.45, "min": 0.0, "max": 0.9, "step": 0.05},
    ],
    "scoring": SWING_SCORING,
    "scoring_directions": SWING_SCORING_DIRECTIONS,
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "牛市进攻",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 230.48,
        "annual_return_pct": 23.18,
        "max_drawdown_pct": -27.3,
        "sharpe": 1.24,
        "win_rate_pct": 46.93,
        "n_trades": 750,
        "active_years": 6,
        "regime_rank": 3,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_breakout_high_60d"]
EXIT_SIGNALS = ["signal_break_ma20_lose"]
STOP_LOSS = -0.10
TAKE_PROFIT = 0.15
MAX_HOLD_DAYS = 25


class BreakoutNewHigh60dMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "high", "low"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 70

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        prior_high = shift(matrix_feature(market, "high_60d"), 1)   # 昨日及以前的60日高点
        entry = market.close > prior_high
        entry &= matrix_feature(market, "change_pct") >= float(params.get("min_change_pct", 2.0)) / 100.0
        if params.get("require_volume", True):
            entry &= matrix_feature(market, "vol_ratio_5d") >= float(params.get("vol_ratio_min", 1.3))
        entry &= matrix_feature(market, "change_pct") <= float(params.get("max_change_pct", 5.5)) / 100.0
        if params.get("confirm_close", False):
            entry &= close_in_upper_third(market)
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.45))
        ma20 = matrix_feature(market, "ma20")
        exit_ = market.close < ma20 * 0.97
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_breakout_high_60d",),
            exit_signal_ids=("signal_break_ma20_lose",),
        )


MATRIX_STRATEGY = BreakoutNewHigh60dMatrixStrategy()
