"""新低反转 — 60日新低后收阳放量"""

import numpy as np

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
    "id": "n_day_low_reversal",
    "name": "新低反转",
    "description": "触及60日新低后当日收阳放量, 反转信号",
    "tags": ["反转", "新低"],
    "asset_types": ["stock", "etf"],
    "timeframes": ["1d"],
    "params": [
        {"id": "require_n_day_low", "label": "要求60日新低", "type": "bool", "default": True},
        {"id": "require_bullish_candle", "label": "要求收阳", "type": "bool", "default": True},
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
    ],
    "scoring": {"change_pct": 0.4, "vol_ratio_5d": 0.3, "momentum_5d": 0.3},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 73.03,
        "annual_return_pct": 10.03,
        "max_drawdown_pct": -28.23,
        "sharpe": 0.63,
        "win_rate_pct": 45.3,
        "n_trades": 1042,
        "active_years": 6,
        "regime_rank": 26,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_n_day_low"]
EXIT_SIGNALS = ["signal_reversal_fail"]
STOP_LOSS = -0.06
TAKE_PROFIT = 0.15
MAX_HOLD_DAYS = 15


class NDayLowReversalMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"open", "high", "low", "close", "volume"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        entry = np.ones(market.shape, dtype=bool)
        if params.get("require_n_day_low", True):
            entry &= (market.low <= matrix_feature(market, "low_60d")) & (
                matrix_feature(market, "close_position") >= 0.5
            )
        if params.get("require_bullish_candle", True):
            entry &= market.close > market.open
        if params.get("use_volume_filter", True):
            entry &= matrix_feature(market, "vol_ratio_5d") >= float(
                params.get("vol_ratio_min", 1.5)
            )
        ma5 = matrix_feature(market, "ma5")
        rsi = matrix_feature(market, "rsi_14")
        prior_low_3d = np.fmin(
            shift(market.low, 1),
            np.fmin(shift(market.low, 2), shift(market.low, 3)),
        )
        ma5_lose = (market.close < ma5 * 0.97) & (shift(market.close, 1) >= shift(ma5, 1) * 0.97)
        exit_ = (market.close < prior_low_3d) | ma5_lose | (rsi > 70.0)
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_n_day_low",),
            exit_signal_ids=("signal_reversal_fail",),
        )


MATRIX_STRATEGY = NDayLowReversalMatrixStrategy()
