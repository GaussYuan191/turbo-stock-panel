"""强势高开 — 高开 > 3% 且保持上涨, 集合竞价强势"""

import numpy as np
from _tech_helpers import (
    ACTIVE_SCORING,
    ACTIVE_SCORING_DIRECTIONS,
    TECH_BASIC_FILTER_STOCK,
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
    "id": "strong_open",
    "name": "强势高开",
    "description": "高开 > 3% 且收盘高于开盘价, 集合竞价强势",
    "tags": ["高开", "强势"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_STOCK,
    "params": [
        {"id": "use_open_gap_filter", "label": "启用高开过滤", "type": "bool", "default": True},
        {
            "id": "min_open_gap",
            "label": "最低高开%",
            "type": "float",
            "default": 2.0,
            "min": 1.0,
            "max": 10.0,
            "step": 0.5,
        },
        {"id": "max_open_gap", "label": "最高高开%", "type": "float", "default": 5.5, "min": 2.0, "max": 12.0, "step": 0.5},
        {
            "id": "require_close_above_open",
            "label": "要求收盘高于开盘",
            "type": "bool",
            "default": True,
        },
        {"id": "use_change_filter", "label": "启用涨幅过滤", "type": "bool", "default": True},
        {
            "id": "min_change",
            "label": "最低涨幅%",
            "type": "float",
            "default": 3.0,
            "min": 1.0,
            "max": 10.0,
            "step": 0.5,
        },
        {"id": "max_change", "label": "最高涨幅%", "type": "float", "default": 7.0, "min": 3.0, "max": 15.0, "step": 0.5},
        {"id": "use_market_regime", "label": "启用市场宽度过滤", "type": "bool", "default": True},
        {"id": "market_breadth_min", "label": "站上MA20占比下限", "type": "float", "default": 0.50, "min": 0.0, "max": 0.9, "step": 0.05},
    ],
    "scoring": ACTIVE_SCORING,
    "scoring_directions": ACTIVE_SCORING_DIRECTIONS,
    "order_by": "score",
    "descending": True,
    "limit": 50,
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 183.03,
        "annual_return_pct": 19.89,
        "max_drawdown_pct": -24.19,
        "sharpe": 1.02,
        "win_rate_pct": 45.74,
        "n_trades": 1150,
        "active_years": 6,
        "regime_rank": 8,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_strong_open"]
EXIT_SIGNALS = ["signal_ma10_breakdown"]
STOP_LOSS = -0.08
TAKE_PROFIT = 0.20
MAX_HOLD_DAYS = 10


class StrongOpenMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"open", "close"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        entry = ~market.limit_up_locked.astype(bool)
        if params.get("use_open_gap_filter", True):
            prev_c = shift(market.close, 1)
            entry &= (market.open > prev_c * (1.0 + float(params.get("min_open_gap", 2.0)) / 100.0)) & (
                market.open <= prev_c * (1.0 + float(params.get("max_open_gap", 5.5)) / 100.0)
            )
        if params.get("require_close_above_open", True):
            entry &= market.close > market.open
        if params.get("use_change_filter", True):
            chg = matrix_feature(market, "change_pct")
            entry &= (chg > float(params.get("min_change", 3.0)) / 100.0) & (
                chg <= float(params.get("max_change", 7.0)) / 100.0
            )
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.50))
        ma10 = matrix_feature(market, "ma10")
        exit_ = market.close < ma10 * 0.97
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_strong_open",),
            exit_signal_ids=("signal_ma10_breakdown",),
        )


MATRIX_STRATEGY = StrongOpenMatrixStrategy()
