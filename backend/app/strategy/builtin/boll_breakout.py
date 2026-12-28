"""布林突破 — 突破布林上轨 + 放量"""

import numpy as np
from _tech_helpers import (
    SWING_SCORING,
    SWING_SCORING_DIRECTIONS,
    TECH_BASIC_FILTER_ANY,
    close_in_upper_third,
    market_breadth_above_ma,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix, make_signal_matrix, matrix_feature
from app.backtest.matrix import valid_shift as shift

META = {
    "id": "boll_breakout",
    "name": "布林突破",
    "description": "突破布林上轨 + 放量, 强势加速信号",
    "tags": ["布林", "突破"],
    "asset_types": ["stock", "etf"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_ANY,
    "params": [
        {"id": "confirm_close", "label": "研究 · 收盘位于当日振幅上三分之一", "type": "bool", "default": False},
        {
            "id": "require_boll_breakout",
            "label": "要求突破布林上轨",
            "type": "bool",
            "default": True,
        },
        {"id": "use_volume_filter", "label": "启用量比过滤", "type": "bool", "default": True},
        {
            "id": "vol_ratio_min",
            "label": "最低量比",
            "type": "float",
            "default": 1.5,
            "min": 0.5,
            "max": 5.0,
            "step": 0.1,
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
        "total_return_pct": 89.23,
        "annual_return_pct": 11.77,
        "max_drawdown_pct": -32.03,
        "sharpe": 0.67,
        "win_rate_pct": 44.93,
        "n_trades": 670,
        "active_years": 6,
        "regime_rank": 6,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_boll_breakout_upper"]
EXIT_SIGNALS = ["signal_ma20_breakdown"]
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 20


class BollBreakoutMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "high", "low"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        upper = matrix_feature(market, "boll_upper")
        ma20 = matrix_feature(market, "ma20")
        entry = np.ones(market.shape, dtype=bool)
        if params.get("require_boll_breakout", True):
            entry &= (market.close > upper) & (shift(market.close, 1) <= shift(upper, 1))
        if params.get("use_volume_filter", True):
            entry &= matrix_feature(market, "vol_ratio_5d") >= float(
                params.get("vol_ratio_min", 1.5)
            )
        entry &= matrix_feature(market, "change_pct") <= float(params.get("max_change_pct", 5.5)) / 100.0
        if params.get("confirm_close", False):
            entry &= close_in_upper_third(market)
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.45))
        exit_ = market.close < ma20 * 0.98
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_boll_breakout_upper",),
            exit_signal_ids=("signal_ma20_breakdown",),
        )


MATRIX_STRATEGY = BollBreakoutMatrixStrategy()
