"""量价齐升 — 突破MA20 + 放量 + 收阳"""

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
    "id": "volume_price_surge",
    "name": "量价齐升",
    "description": "突破MA20 + 放量 + 收阳",
    "tags": ["量价", "突破"],
    "asset_types": ["stock", "etf"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_ANY,
    "params": [
        {"id": "require_ma20_breakout", "label": "要求突破MA20", "type": "bool", "default": True},
        {"id": "use_volume_filter", "label": "启用量比过滤", "type": "bool", "default": True},
        {
            "id": "vol_ratio_min",
            "label": "最低量比",
            "type": "float",
            "default": 2.0,
            "min": 0.5,
            "max": 10.0,
            "step": 0.1,
        },
        {"id": "require_bullish_candle", "label": "要求收阳", "type": "bool", "default": True},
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
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 208.94,
        "annual_return_pct": 21.74,
        "max_drawdown_pct": -18.93,
        "sharpe": 1.3,
        "win_rate_pct": 43.45,
        "n_trades": 656,
        "active_years": 6,
        "regime_rank": 6,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_ma20_breakout"]
EXIT_SIGNALS = ["signal_ma20_breakdown"]
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 20


class VolumePriceSurgeMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"open", "close", "volume"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        ma20 = matrix_feature(market, "ma20")
        breakout = (market.close > ma20) & (shift(market.close, 1) <= shift(ma20, 1))
        breakdown = market.close < ma20 * 0.97
        entry = np.ones(market.shape, dtype=bool)
        if params.get("require_ma20_breakout", True):
            entry &= breakout
        if params.get("use_volume_filter", True):
            entry &= matrix_feature(market, "vol_ratio_5d") >= float(
                params.get("vol_ratio_min", 2.0)
            )
        if params.get("require_bullish_candle", True):
            entry &= market.close > market.open
        entry &= matrix_feature(market, "change_pct") <= float(params.get("max_change_pct", 5.5)) / 100.0
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.45))
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=breakdown.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(breakdown, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_ma20_breakout",),
            exit_signal_ids=("signal_ma20_breakdown",),
        )


MATRIX_STRATEGY = VolumePriceSurgeMatrixStrategy()
