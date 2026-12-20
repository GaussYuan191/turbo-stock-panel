"""MACD 零下回升 — 股价新低而 DIF 拒绝新低 (底背离简化形态)"""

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
from app.backtest.matrix import (
    valid_shift as shift,
)

META = {
    "id": "macd_below_zero_revival",
    "name": "MACD 零下回升",
    "description": "股价创阶段新低而 MACD DIF 拒绝新低并回升 (底背离简化), 零轴下方动能修复",
    "tags": ["MACD", "背离", "超跌"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_STOCK,
    "params": [
        {
            "id": "low_window",
            "label": "新低回看天数",
            "type": "int",
            "default": 20,
            "min": 10,
            "max": 60,
            "step": 5,
        },
        {
            "id": "revive_days",
            "label": "DIF 回升对比天数",
            "type": "int",
            "default": 10,
            "min": 5,
            "max": 20,
            "step": 1,
        },
        {"id": "use_market_regime", "label": "启用市场宽度过滤", "type": "bool", "default": True},
        {"id": "market_breadth_min", "label": "站上MA20占比下限", "type": "float", "default": 0.40, "min": 0.0, "max": 0.9, "step": 0.05},
    ],
    "scoring": REVERSAL_SCORING,
    "scoring_directions": REVERSAL_SCORING_DIRECTIONS,
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "弱势待优化",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": -2.93,
        "annual_return_pct": -0.52,
        "max_drawdown_pct": -34.42,
        "sharpe": 0.04,
        "win_rate_pct": 49.16,
        "n_trades": 476,
        "active_years": 6,
        "regime_rank": 1,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_macd_below_zero_revival"]
EXIT_SIGNALS = ["signal_macd_golden_above_zero"]
STOP_LOSS = -0.12
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 25


class MACDBelowZeroRevivalMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"open", "close", "volume"})

    def required_warmup_bars(self, params: dict) -> int:
        return int(params.get("low_window", 20)) + 40

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        win = max(5, int(params.get("low_window", 20)))
        revive = max(3, int(params.get("revive_days", 10)))
        dif = matrix_feature(market, "macd_dif")

        # 阶段新低: 今日收盘 <= 前 win 日 (不含今日) 的最低收盘
        prior_min = shift(market.close, 1)
        for k in range(2, win + 1):
            prior_min = np.fmin(prior_min, shift(market.close, k))
        new_low = market.close <= prior_min

        # 零下 + DIF 较 revive 日前抬升 + 收阳企稳 (动能拒绝新低)
        entry = new_low & (dif < 0) & (dif > shift(dif, revive)) & (market.close > market.open)
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.40))

        # 出场: DIF 上穿零轴 (修复完成)
        exit_ = (dif > 0) & (shift(dif, 1) <= 0)
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_macd_below_zero_revival",),
            exit_signal_ids=("signal_macd_golden_above_zero",),
        )


MATRIX_STRATEGY = MACDBelowZeroRevivalMatrixStrategy()
