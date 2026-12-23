"""超跌反弹 — RSI14 < 30 + 涨幅 > 1% + 站上 MA5, 超卖反弹信号"""

import numpy as np
from _tech_helpers import (
    REVERSAL_SCORING,
    REVERSAL_SCORING_DIRECTIONS,
    TECH_BASIC_FILTER_STOCK,
    market_breadth_above_ma,
)

from app.backtest.matrix import (
    MarketDataMatrix,
    SignalMatrix,
    make_signal_matrix,
    matrix_feature,
)

META = {
    "id": "oversold_reversal",
    "name": "超跌反转",
    "description": "RSI14 < 30超卖 + 涨幅 > 1% + 站上MA5, 超卖反转信号",
    "tags": ["超跌", "反弹", "RSI"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_STOCK,
    "params": [
        {"id": "use_rsi_filter", "label": "启用RSI过滤", "type": "bool", "default": True},
        {
            "id": "rsi_max",
            "label": "RSI上限",
            "type": "float",
            "default": 38.0,
            "min": 10.0,
            "max": 50.0,
            "step": 1.0,
        },
        {"id": "use_change_filter", "label": "启用涨幅过滤", "type": "bool", "default": True},
        {
            "id": "min_change",
            "label": "最低涨幅%",
            "type": "float",
            "default": 1.0,
            "min": 0.5,
            "max": 5.0,
            "step": 0.5,
        },
        {
            "id": "require_above_ma5",
            "label": "要求收盘价在MA5上方",
            "type": "bool",
            "default": True,
        },
        {"id": "use_market_regime", "label": "启用市场宽度过滤", "type": "bool", "default": True},
        {"id": "market_breadth_min", "label": "站上MA20占比下限", "type": "float", "default": 0.50, "min": 0.0, "max": 0.9, "step": 0.05},
    ],
    "scoring": REVERSAL_SCORING,
    "scoring_directions": REVERSAL_SCORING_DIRECTIONS,
    "order_by": "score",
    "descending": True,
    "limit": 50,
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 54.01,
        "annual_return_pct": 7.82,
        "max_drawdown_pct": -25.66,
        "sharpe": 0.52,
        "win_rate_pct": 46.44,
        "n_trades": 590,
        "active_years": 6,
        "regime_rank": 30,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_oversold_reversal"]
EXIT_SIGNALS = ["signal_oversold_exit"]
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 20


class OversoldReversalMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"low", "close"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        rsi = matrix_feature(market, "rsi_14")
        ma5 = matrix_feature(market, "ma5")
        entry = np.ones(market.shape, dtype=bool)
        if params.get("use_rsi_filter", True):
            entry &= rsi < float(params.get("rsi_max", 38.0))
        if params.get("use_change_filter", True):
            entry &= (
                matrix_feature(market, "change_pct") > float(params.get("min_change", 1.0)) / 100.0
            )
        if params.get("require_above_ma5", True):
            entry &= market.close > ma5
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.50))
        exit_ = (rsi > 65.0) | (market.close < ma5 * 0.97)
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_oversold_reversal",),
            exit_signal_ids=("signal_oversold_exit",),
        )


MATRIX_STRATEGY = OversoldReversalMatrixStrategy()
