"""高换手拉升 — 换手率 > 5% 且涨幅 > 3%, 资金活跃"""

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

META = {
    "id": "high_turnover_surge",
    "name": "高换手拉升",
    "description": "换手率 > 5% 且涨幅 > 3%, 资金活跃",
    "tags": ["换手率", "放量", "资金"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_STOCK,
    "params": [
        {"id": "use_turnover_filter", "label": "启用换手率过滤", "type": "bool", "default": True},
        {
            "id": "min_turnover",
            "label": "最低换手率%",
            "type": "float",
            "default": 5.0,
            "min": 1.0,
            "max": 20.0,
            "step": 0.5,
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
        {"id": "max_turnover", "label": "最高换手率%", "type": "float", "default": 15.0, "min": 5.0, "max": 40.0, "step": 1.0},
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
        "total_return_pct": 54.98,
        "annual_return_pct": 7.94,
        "max_drawdown_pct": -32.84,
        "sharpe": 0.47,
        "win_rate_pct": 41.69,
        "n_trades": 866,
        "active_years": 6,
        "regime_rank": 29,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_volume_surge"]
EXIT_SIGNALS = ["signal_ma10_breakdown"]
STOP_LOSS = -0.08
TAKE_PROFIT = 0.20
MAX_HOLD_DAYS = 15


class HighTurnoverSurgeMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"open", "high", "low", "close", "turnover_rate"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        turn = matrix_feature(market, "turnover_rate")
        chg = matrix_feature(market, "change_pct")
        entry = (market.close > market.open) & (matrix_feature(market, "close_position") >= 0.5)
        if params.get("use_turnover_filter", True):
            entry &= (turn > float(params.get("min_turnover", 5.0))) & (
                turn <= float(params.get("max_turnover", 15.0))
            )
        if params.get("use_change_filter", True):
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
            entry_signal_ids=("signal_volume_surge",),
            exit_signal_ids=("signal_ma10_breakdown",),
        )


MATRIX_STRATEGY = HighTurnoverSurgeMatrixStrategy()
