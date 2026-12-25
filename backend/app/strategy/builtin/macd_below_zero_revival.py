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
    "description": "近3日盘中触及阶段新低而 MACD DIF 拒绝新低并在零轴下方拐头回升 (底背离简化), 收阳企稳确认动能修复",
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
EXIT_SIGNALS = ["signal_macd_dead"]
STOP_LOSS = -0.08
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 25


class MACDBelowZeroRevivalMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"open", "low", "close", "volume"})

    def required_warmup_bars(self, params: dict) -> int:
        return int(params.get("low_window", 20)) + 40

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        win = max(5, int(params.get("low_window", 20)))
        revive = max(3, int(params.get("revive_days", 10)))
        dif = matrix_feature(market, "macd_dif")
        dea = matrix_feature(market, "macd_dea")
        hist = matrix_feature(market, "macd_hist")
        ma5 = matrix_feature(market, "ma5")

        # 阶段新低: 盘中最低价触及前 win 个有效交易日低点, 允许近 3 个有效交易日内完成止跌回升确认
        prior_min_low = shift(market.low, 1)
        for k in range(2, win + 1):
            prior_min_low = np.fmin(prior_min_low, shift(market.low, k))
        touch_low = market.low <= prior_min_low
        valid_low = np.isfinite(market.low)
        touch_low_f = np.where(valid_low, touch_low.astype(np.float32), np.nan)
        recent_low = (
            touch_low
            | (shift(touch_low_f, 1, valid_low) == 1.0)
            | (shift(touch_low_f, 2, valid_low) == 1.0)
        )

        # 零下 + DIF 较 revive 日前抬升且当日拐头向上 + 柱状图改善 + 收阳且高于昨收企稳
        entry = (
            recent_low
            & (dif < 0)
            & (dif > shift(dif, revive))
            & (dif > shift(dif, 1))
            & (hist > shift(hist, 1))
            & (market.close > market.open)
            & (market.close > shift(market.close, 1))
        )
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.40))

        # 出场: MACD 死叉 / 下穿 MA5*0.97 / 动能再度破位新低
        macd_dead = (dif < dea) & (shift(dif, 1) >= shift(dea, 1))
        ma5_fail = (market.close < ma5 * 0.97) & (shift(market.close, 1) >= shift(ma5, 1) * 0.97)
        prior_2d_low_close = np.fmin(shift(market.close, 1), shift(market.close, 2))
        momentum_fail = (market.close < prior_2d_low_close * 0.97) & (dif < shift(dif, 1))
        exit_ = macd_dead | ma5_fail | momentum_fail
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_macd_below_zero_revival",),
            exit_signal_ids=("signal_macd_dead",),
        )


MATRIX_STRATEGY = MACDBelowZeroRevivalMatrixStrategy()
