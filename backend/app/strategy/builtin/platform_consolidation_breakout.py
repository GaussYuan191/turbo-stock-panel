"""平台缩量整理突破 — 窄幅横盘蓄势后放量突破平台上沿"""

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
from app.backtest.matrix import (
    valid_shift as shift,
)

META = {
    "id": "platform_consolidation_breakout",
    "name": "平台整理突破",
    "description": "近N日窄幅横盘 (振幅收敛) 后放量突破平台上沿, 蓄势变盘",
    "tags": ["形态", "平台", "突破"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_STOCK,
    "params": [
        {
            "id": "platform_days",
            "label": "平台天数",
            "type": "int",
            "default": 10,
            "min": 5,
            "max": 30,
            "step": 1,
        },
        {
            "id": "range_pct_max",
            "label": "平台振幅上限%",
            "type": "float",
            "default": 8.0,
            "min": 3.0,
            "max": 20.0,
            "step": 0.5,
        },
        {
            "id": "vol_ratio_min",
            "label": "突破日最低量比",
            "type": "float",
            "default": 1.5,
            "min": 1.0,
            "max": 5.0,
            "step": 0.1,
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
        "total_return_pct": 187.33,
        "annual_return_pct": 20.21,
        "max_drawdown_pct": -21.68,
        "sharpe": 1.32,
        "win_rate_pct": 52.06,
        "n_trades": 582,
        "active_years": 6,
        "regime_rank": 7,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_platform_breakout"]
EXIT_SIGNALS = ["signal_platform_fail_ma20"]
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 20


class PlatformConsolidationBreakoutMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"high", "low", "close", "volume"})

    def required_warmup_bars(self, params: dict) -> int:
        return int(params.get("platform_days", 10)) + 10

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        days = max(4, int(params.get("platform_days", 10)))

        # 平台区间: 前 days 日 (不含今日) 的最高/最低 (滚动窗口平移)
        prior_high = shift(market.high, 1)
        prior_low = shift(market.low, 1)
        for k in range(2, days + 1):
            prior_high = np.fmax(prior_high, shift(market.high, k))
            prior_low = np.fmin(prior_low, shift(market.low, k))
        range_pct = (prior_high - prior_low) / market.close * 100.0

        # 平台成立 + 今日放量突破平台上沿
        ma20 = matrix_feature(market, "ma20")
        entry = range_pct <= float(params.get("range_pct_max", 8.0))
        entry &= market.close > prior_high
        entry &= market.close > ma20
        entry &= matrix_feature(market, "vol_ratio_5d") >= float(params.get("vol_ratio_min", 1.5))
        entry &= matrix_feature(market, "change_pct") <= float(params.get("max_change_pct", 5.5)) / 100.0
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.45))

        exit_ = market.close < ma20 * 0.97
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_platform_breakout",),
            exit_signal_ids=("signal_platform_fail_ma20",),
        )


MATRIX_STRATEGY = PlatformConsolidationBreakoutMatrixStrategy()
