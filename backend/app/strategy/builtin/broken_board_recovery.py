"""断板反包 — 涨停 + 放量 + 涨幅 >3%"""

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
from app.backtest.matrix import (
    valid_shift as shift,
)

META = {
    "id": "broken_board_recovery",
    "name": "断板反包",
    "description": "连板≥2后断板1-2天, 出现放量反包信号",
    "tags": ["涨停", "反包"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_STOCK,
    "params": [
        {"id": "require_limit_up", "label": "要求近期曾涨停", "type": "bool", "default": True},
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
        {"id": "use_change_filter", "label": "启用涨幅过滤", "type": "bool", "default": True},
        {
            "id": "change_pct_min",
            "label": "最低涨幅",
            "type": "float",
            "default": 0.02,
            "min": 0.0,
            "max": 0.10,
            "step": 0.01,
        },
        {"id": "use_market_regime", "label": "启用市场宽度过滤", "type": "bool", "default": True},
        {"id": "market_breadth_min", "label": "站上MA20占比下限", "type": "float", "default": 0.50, "min": 0.0, "max": 0.9, "step": 0.05},
    ],
    "scoring": ACTIVE_SCORING,
    "scoring_directions": ACTIVE_SCORING_DIRECTIONS,
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "震荡套利",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": -6.66,
        "annual_return_pct": -1.2,
        "max_drawdown_pct": -44.83,
        "sharpe": 0.05,
        "win_rate_pct": 37.43,
        "n_trades": 1146,
        "active_years": 6,
        "regime_rank": 1,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_broken_board_recovery"]
EXIT_SIGNALS = ["signal_ma5_breakdown"]
STOP_LOSS = -0.06
TAKE_PROFIT = 0.22
MAX_HOLD_DAYS = 5


class BrokenBoardRecoveryMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"open", "high", "low", "close", "volume", "raw_close"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        locked = market.limit_up_locked.astype(bool)
        # 真实断板反包: 前2~3日曾涨停, 昨日断板休整(未封板), 今日阳线反包昨日实体上沿且未封死涨停(可买入)
        prior_limit = shift(locked, 2).astype(bool) | shift(locked, 3).astype(bool)
        prev_broken = ~shift(locked, 1).astype(bool)
        prev_body_top = np.fmax(shift(market.open, 1), shift(market.close, 1))
        entry = (
            (market.close > market.open)
            & (~locked)
            & (market.close > prev_body_top)
            & (matrix_feature(market, "close_position") >= 0.5)
        )
        if params.get("require_limit_up", True):
            entry &= prior_limit & prev_broken
        if params.get("use_volume_filter", True):
            entry &= matrix_feature(market, "vol_ratio_5d") >= float(
                params.get("vol_ratio_min", 1.5)
            )
        if params.get("use_change_filter", True):
            entry &= matrix_feature(market, "change_pct") >= float(
                params.get("change_pct_min", 0.02)
            )
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.50))
        ma5 = matrix_feature(market, "ma5")
        exit_ = market.close < ma5 * 0.98
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_broken_board_recovery",),
            exit_signal_ids=("signal_ma5_breakdown",),
        )


MATRIX_STRATEGY = BrokenBoardRecoveryMatrixStrategy()
