"""连板接力 — 近2日涨停且今日涨幅 > 5%, 连板股追踪"""

import numpy as np
from _tech_helpers import (
    ACTIVE_SCORING,
    ACTIVE_SCORING_DIRECTIONS,
    TECH_BASIC_FILTER_STOCK,
    market_breadth_above_ma,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix, make_signal_matrix, matrix_feature

META = {
    "id": "limit_up_momentum",
    "name": "连板接力",
    "description": "连板股 + 今日涨幅 > 5%, 连板接力追踪",
    "tags": ["涨停", "连板", "接力"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_STOCK,
    "params": [
        {"id": "use_change_filter", "label": "启用涨幅过滤", "type": "bool", "default": True},
        {
            "id": "min_change",
            "label": "最低涨幅%",
            "type": "float",
            "default": 5.0,
            "min": 2.0,
            "max": 15.0,
            "step": 0.5,
        },
        {"id": "use_boards_filter", "label": "启用连板数过滤", "type": "bool", "default": True},
        {
            "id": "min_boards",
            "label": "最少连板",
            "type": "int",
            "default": 1,
            "min": 1,
            "max": 10,
            "step": 1,
        },
        {"id": "max_boards", "label": "最多连板", "type": "int", "default": 3, "min": 1, "max": 15, "step": 1},
        {"id": "use_market_regime", "label": "启用市场宽度过滤", "type": "bool", "default": True},
        {"id": "market_breadth_min", "label": "站上MA20占比下限", "type": "float", "default": 0.75, "min": 0.0, "max": 0.9, "step": 0.05},
    ],
    "scoring": ACTIVE_SCORING,
    "scoring_directions": ACTIVE_SCORING_DIRECTIONS,
    "order_by": "score",
    "descending": True,
    "limit": 50,
    "regime_label": "熊市防守",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 2.01,
        "annual_return_pct": 0.35,
        "max_drawdown_pct": -30.34,
        "sharpe": 0.09,
        "win_rate_pct": 38.67,
        "n_trades": 450,
        "active_years": 6,
        "regime_rank": 5,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_limit_up"]
EXIT_SIGNALS = ["signal_limit_up_break"]
STOP_LOSS = -0.06
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 5


class LimitUpMomentumMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"open", "high", "low", "close", "consecutive_limit_ups"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        # 排除不可买一字板
        entry = ~((market.open == market.high) & (market.high == market.low))
        if params.get("use_change_filter", True):
            entry &= (
                matrix_feature(market, "change_pct") > float(params.get("min_change", 5.0)) / 100.0
            )
        if params.get("use_boards_filter", True):
            boards = matrix_feature(market, "consecutive_limit_ups")
            entry &= (boards >= int(params.get("min_boards", 1))) & (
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


MATRIX_STRATEGY = LimitUpMomentumMatrixStrategy()
