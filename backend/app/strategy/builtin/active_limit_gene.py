"""涨停基因活跃股 — 近期多次涨停的活跃标的池 (股性筛选, 非追板)"""

import numpy as np
from _tech_helpers import (
    SWING_SCORING,
    SWING_SCORING_DIRECTIONS,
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
    "id": "active_limit_gene",
    "name": "涨停基因活跃股",
    "description": "近60日涨停次数达标的活跃标的, 且当日未涨停、缩量休整 — 股性筛选池",
    "tags": ["涨停", "活跃", "股性"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_STOCK,
    "params": [
        {
            "id": "min_limit_count",
            "label": "近60日最少涨停次数",
            "type": "int",
            "default": 3,
            "min": 2,
            "max": 10,
            "step": 1,
        },
        {
            "id": "vol_ratio_max",
            "label": "当日量比上限 (休整)",
            "type": "float",
            "default": 1.2,
            "min": 0.5,
            "max": 3.0,
            "step": 0.1,
        },
        {
            "id": "max_change_pct",
            "label": "当日涨幅上限% (排除涨停)",
            "type": "float",
            "default": 7.0,
            "min": 3.0,
            "max": 15.0,
            "step": 0.5,
        },
        {"id": "use_market_regime", "label": "启用市场宽度过滤", "type": "bool", "default": True},
        {"id": "market_breadth_min", "label": "站上MA20占比下限", "type": "float", "default": 0.40, "min": 0.0, "max": 0.9, "step": 0.05},
    ],
    "scoring": SWING_SCORING,
    "scoring_directions": SWING_SCORING_DIRECTIONS,
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "backtest_regime_states": ["lean_weak", "range", "lean_strong"],
    "regime_label": "熊市防守",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 393.99,
        "annual_return_pct": 32.12,
        "max_drawdown_pct": -21.36,
        "sharpe": 1.51,
        "win_rate_pct": 50.14,
        "n_trades": 700,
        "active_years": 6,
        "regime_rank": 3,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_active_limit_gene"]
EXIT_SIGNALS = ["signal_active_gene_cool"]
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 25


class ActiveLimitGeneMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "consecutive_limit_ups"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 70

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        ma20 = matrix_feature(market, "ma20")
        chg = matrix_feature(market, "change_pct")
        entry = matrix_feature(market, "limit_up_count_60d") >= int(params.get("min_limit_count", 3))
        # 当日未涨停 (休整日而非情绪顶点)、未破位急跌、站上MA20且量能收敛
        entry &= (chg >= -0.03) & (chg < float(params.get("max_change_pct", 7.0)) / 100.0)
        entry &= market.close > ma20
        entry &= matrix_feature(market, "vol_ratio_5d") <= float(params.get("vol_ratio_max", 1.2))
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.40))

        # 出场: 股性冷却或有效跌破 MA20
        exit_ = (
            matrix_feature(market, "limit_up_count_60d") < int(params.get("min_limit_count", 3)) - 1
        ) | (market.close < ma20 * 0.96)
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_active_limit_gene",),
            exit_signal_ids=("signal_active_gene_cool",),
        )


MATRIX_STRATEGY = ActiveLimitGeneMatrixStrategy()
