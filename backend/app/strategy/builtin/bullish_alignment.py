"""均线多头 — MA5>MA10>MA20>MA60 + 短期动量为正"""

import numpy as np
from _tech_helpers import (
    SWING_SCORING,
    SWING_SCORING_DIRECTIONS,
    TECH_BASIC_FILTER_ANY,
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
    "id": "bullish_alignment",
    "name": "均线多头",
    "description": "MA5>MA10>MA20>MA60多头排列 + 短期动量为正",
    "tags": ["均线", "多头"],
    "asset_types": ["stock", "etf"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_ANY,
    "params": [
        {
            "id": "require_ma_alignment",
            "label": "要求均线多头排列",
            "type": "bool",
            "default": True,
        },
        {
            "id": "require_positive_momentum",
            "label": "要求20日动量为正",
            "type": "bool",
            "default": True,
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
    "backtest_regime_states": ["strong", "lean_strong"],
    "regime_label": "稳健策略",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 97.26,
        "annual_return_pct": 12.58,
        "max_drawdown_pct": -22.32,
        "sharpe": 0.79,
        "win_rate_pct": 34.78,
        "n_trades": 762,
        "active_years": 6,
        "regime_rank": 20,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_bullish_alignment"]
EXIT_SIGNALS = ["signal_ma_dead_5_20", "signal_ma20_breakdown"]
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 25


class BullishAlignmentMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        ma5 = matrix_feature(market, "ma5")
        ma10 = matrix_feature(market, "ma10")
        ma20 = matrix_feature(market, "ma20")
        ma60 = matrix_feature(market, "ma60")
        entry = np.ones(market.shape, dtype=bool)
        if params.get("require_ma_alignment", True):
            entry &= (ma5 > ma10) & (ma10 > ma20) & (ma20 > ma60)
        if params.get("require_positive_momentum", True):
            entry &= matrix_feature(market, "momentum_20d") > 0
        entry &= matrix_feature(market, "change_pct") <= float(params.get("max_change_pct", 5.5)) / 100.0
        entry &= market.close <= ma20 * 1.12
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.45))
        ma_dead = (ma5 < ma20) & (shift(ma5, 1) >= shift(ma20, 1))
        ma20_breakdown = market.close < ma20 * 0.97
        exit_ = ma_dead | ma20_breakdown
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(ma_dead, 0, np.where(ma20_breakdown, 1, -1)).astype(np.int16),
            entry_signal_ids=("signal_bullish_alignment",),
            exit_signal_ids=("signal_ma_dead_5_20", "signal_ma20_breakdown"),
        )


MATRIX_STRATEGY = BullishAlignmentMatrixStrategy()
