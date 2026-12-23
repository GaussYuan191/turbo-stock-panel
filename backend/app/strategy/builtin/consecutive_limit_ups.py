"""连板股 — 涨停且连续涨停≥2天"""

import numpy as np
from _tech_helpers import (
    ACTIVE_SCORING,
    ACTIVE_SCORING_DIRECTIONS,
    TECH_BASIC_FILTER_STOCK,
    market_breadth_above_ma,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix, make_signal_matrix, matrix_feature

META = {
    "id": "consecutive_limit_ups",
    "name": "连板股",
    "description": "当日涨停且连续涨停≥2天, 强势追涨",
    "tags": ["涨停", "连板"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_STOCK,
    "params": [
        {"id": "require_limit_up", "label": "要求当日涨停", "type": "bool", "default": True},
        {"id": "use_boards_filter", "label": "启用连板数过滤", "type": "bool", "default": True},
        {
            "id": "min_boards",
            "label": "最少连板数",
            "type": "int",
            "default": 2,
            "min": 1,
            "max": 20,
            "step": 1,
        },
        {"id": "max_boards", "label": "最多连板数", "type": "int", "default": 3, "min": 2, "max": 20, "step": 1},
        {"id": "use_market_regime", "label": "启用市场宽度过滤", "type": "bool", "default": True},
        {"id": "market_breadth_min", "label": "站上MA20占比下限", "type": "float", "default": 0.75, "min": 0.0, "max": 0.9, "step": 0.05},
    ],
    "scoring": ACTIVE_SCORING,
    "scoring_directions": ACTIVE_SCORING_DIRECTIONS,
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "弱势待优化",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": -82.64,
        "annual_return_pct": -26.31,
        "max_drawdown_pct": -82.67,
        "sharpe": -1.5,
        "win_rate_pct": 26.23,
        "n_trades": 690,
        "active_years": 6,
        "regime_rank": 2,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_limit_up"]
EXIT_SIGNALS = ["signal_limit_up_break"]
STOP_LOSS = -0.06
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 5


class ConsecutiveLimitUpsMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"open", "high", "low", "close", "consecutive_limit_ups", "raw_close"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        # 排除不可买一字板
        entry = ~((market.open == market.high) & (market.high == market.low))
        if params.get("require_limit_up", True):
            entry &= market.limit_up_locked.astype(bool)
        if params.get("use_boards_filter", True):
            boards = matrix_feature(market, "consecutive_limit_ups")
            entry &= (boards >= int(params.get("min_boards", 2))) & (
                boards <= int(params.get("max_boards", 3))
            )
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.75))
        ma5 = matrix_feature(market, "ma5")
        exit_ = (~market.limit_up_locked.astype(bool)) & (
            (market.close < market.open) | (market.close < ma5)
        )
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_limit_up",),
            exit_signal_ids=("signal_limit_up_break",),
        )


MATRIX_STRATEGY = ConsecutiveLimitUpsMatrixStrategy()
