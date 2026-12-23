"""VQ32 现金收益率三十股 — 按经营现金流/总市值 (cash_yield_ttm) 从高到低月度轮动。"""
import numpy as np
from _rank_rotation import (
    DEFAULT_BOARDS,
    base_universe_mask,
    build_rotation_signal_matrix,
    equal_weight_rank_score,
    safe_feature,
    vq_basic_filter,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix

META = {
    "id": "vq_cash_yield_value",
    "name": "现金收益率三十股",
    "description": "按最新已公告 TTM 经营现金流净额 / 总市值从高到低月度轮动",
    "tags": ["VibeQuant", "低估值", "现金流", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 30, "min": 1, "max": 100, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 30, "min": 1, "max": 100, "step": 1},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 150.43,
        "annual_return_pct": 17.36,
        "max_drawdown_pct": -23.82,
        "sharpe": 0.91,
        "win_rate_pct": 45.76,
        "n_trades": 271,
        "active_years": 6,
        "regime_rank": 10,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq32_entry"]
EXIT_SIGNALS = ["signal_vq32_exit"]
STOP_LOSS = -0.1
TAKE_PROFIT = 0.25


class VQCashYieldValueStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "raw_close", "total_shares", "cash_yield_ttm"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 5

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        cy = safe_feature(market, "cash_yield_ttm")
        eligible = base_universe_mask(market) & np.isfinite(cy) & (cy > 0.0)
        score = equal_weight_rank_score(eligible, [(cy, 1)])
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 30)),
            keep_n=int(params.get("keep_n", 30)),
            rebalance_mode="monthly",
            entry_signal_id="signal_vq32_entry",
            exit_signal_id="signal_vq32_exit",
        )


MATRIX_STRATEGY = VQCashYieldValueStrategy()
