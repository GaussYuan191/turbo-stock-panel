"""MACD金叉放量 — MACD金叉当日 + 量能放大"""

import numpy as np
from _tech_helpers import (
    SWING_SCORING,
    SWING_SCORING_DIRECTIONS,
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
    valid_ewm_adjust_false as ewm_adjust_false,
)
from app.backtest.matrix import (
    valid_shift as shift,
)

META = {
    "id": "macd_golden",
    "name": "MACD 金叉放量",
    "description": "MACD金叉当日 + 量能放大",
    "tags": ["MACD", "金叉", "放量"],
    "asset_types": ["stock", "etf"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_ANY,
    "params": [
        {"id": "require_macd_golden", "label": "要求MACD金叉", "type": "bool", "default": True},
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
        {"id": "max_change_pct", "label": "当日涨幅上限%", "type": "float", "default": 5.5, "min": 2.0, "max": 10.0, "step": 0.5},
        {"id": "use_market_regime", "label": "启用市场宽度过滤", "type": "bool", "default": True},
        {"id": "market_breadth_min", "label": "站上MA20占比下限", "type": "float", "default": 0.45, "min": 0.0, "max": 0.9, "step": 0.05},
    ],
    "scoring": SWING_SCORING,
    "scoring_directions": SWING_SCORING_DIRECTIONS,
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 132.48,
        "annual_return_pct": 15.85,
        "max_drawdown_pct": -20.96,
        "sharpe": 0.95,
        "win_rate_pct": 36.66,
        "n_trades": 862,
        "active_years": 6,
        "regime_rank": 12,
    },
}

ENTRY_SIGNALS = ["signal_macd_golden"]
EXIT_SIGNALS = ["signal_macd_dead"]
EXECUTION_BACKEND = "matrix_native"
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 25


class MACDGoldenMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(
        self,
        market: MarketDataMatrix,
        params: dict,
    ) -> SignalMatrix:
        valid = np.isfinite(market.close)
        ema12 = ewm_adjust_false(market.close, valid, span=12)
        ema26 = ewm_adjust_false(market.close, valid, span=26)
        dif = ema12 - ema26
        dif_valid = np.isfinite(dif)
        dea = ewm_adjust_false(dif, dif_valid, span=9)
        previous_dif = shift(dif, 1, dif_valid)
        previous_dea = shift(dea, 1, np.isfinite(dea))
        golden = (dif > dea) & (previous_dif <= previous_dea)
        dead = (dif < dea) & (previous_dif >= previous_dea)

        entry = (
            golden
            if params.get("require_macd_golden", True)
            else np.ones(
                market.shape,
                dtype=bool,
            )
        )
        if params.get("use_volume_filter", True):
            entry &= matrix_feature(market, "vol_ratio_5d") >= float(
                params.get("vol_ratio_min", 1.5)
            )
        entry &= matrix_feature(market, "change_pct") <= float(params.get("max_change_pct", 5.5)) / 100.0
        if params.get("use_market_regime", True):
            entry &= market_breadth_above_ma(market, 20) >= float(params.get("market_breadth_min", 0.45))

        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=dead.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(dead, 0, -1).astype(np.int16),
            entry_signal_ids=("signal_macd_golden",),
            exit_signal_ids=("signal_macd_dead",),
        )


MATRIX_STRATEGY = MACDGoldenMatrixStrategy()
