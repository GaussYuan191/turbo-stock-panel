"""超跌反弹 — RSI14 < 30 + 收阳 + 放量"""

import numpy as np
from _tech_helpers import (
    REVERSAL_SCORING,
    REVERSAL_SCORING_DIRECTIONS,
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
    "id": "oversold_bounce",
    "name": "超跌反弹",
    "description": "RSI14 < 30超卖区 + 当日收阳 + 放量, 抄底信号",
    "tags": ["超跌", "反弹", "RSI"],
    "asset_types": ["stock", "etf"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_ANY,
    "params": [
        {"id": "confirm_reversal", "label": "研究 · 低点抬高且收盘高于前收", "type": "bool", "default": False},
        {"id": "use_rsi_filter", "label": "启用RSI过滤", "type": "bool", "default": True},
        {
            "id": "rsi_max",
            "label": "RSI上限",
            "type": "float",
            "default": 35.0,
            "min": 10.0,
            "max": 50.0,
            "step": 1.0,
        },
        {"id": "require_bullish_candle", "label": "要求收阳", "type": "bool", "default": True},
        {"id": "use_volume_filter", "label": "启用量比过滤", "type": "bool", "default": True},
        {
            "id": "vol_ratio_min",
            "label": "最低量比",
            "type": "float",
            "default": 1.2,
            "min": 0.5,
            "max": 5.0,
            "step": 0.1,
        },
        {"id": "use_market_regime", "label": "启用市场宽度过滤", "type": "bool", "default": True},
        {"id": "market_breadth_min", "label": "站上MA20占比下限", "type": "float", "default": 0.45, "min": 0.0, "max": 0.9, "step": 0.05},
    ],
    "scoring": REVERSAL_SCORING,
    "scoring_directions": REVERSAL_SCORING_DIRECTIONS,
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "熊市防守",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 28.42,
        "annual_return_pct": 4.46,
        "max_drawdown_pct": -33.68,
        "sharpe": 0.34,
        "win_rate_pct": 45.58,
        "n_trades": 634,
        "active_years": 6,
        "regime_rank": 2,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_oversold_bounce"]
EXIT_SIGNALS = ["signal_oversold_exit"]
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 20


class OversoldBounceMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"open", "low", "close", "volume"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        rsi = matrix_feature(market, "rsi_14")
        ma5 = matrix_feature(market, "ma5")
        entry = np.ones(market.shape, dtype=bool)
        if params.get("use_rsi_filter", True):
            entry &= rsi < float(params.get("rsi_max", 35.0))
        if params.get("require_bullish_candle", True):
            entry &= market.close > market.open
        if params.get("use_volume_filter", True):
            entry &= matrix_feature(market, "vol_ratio_5d") >= float(
                params.get("vol_ratio_min", 1.2)
            )
        if params.get("confirm_reversal", False):
            entry &= (market.low > shift(market.low, 1)) & (market.close > shift(market.close, 1))
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.45))
        prior_low_3d = np.fmin(
            shift(market.low, 1),
            np.fmin(shift(market.low, 2), shift(market.low, 3)),
        )
        ma5_lose = (market.close < ma5 * 0.97) & (shift(market.close, 1) >= shift(ma5, 1) * 0.97)
        exit_ = (rsi > 65.0) | ma5_lose | (market.close < prior_low_3d)
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_oversold_bounce",),
            exit_signal_ids=("signal_oversold_exit",),
        )


MATRIX_STRATEGY = OversoldBounceMatrixStrategy()
