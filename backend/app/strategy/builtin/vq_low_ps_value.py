"""VQ33 全市场低市销率 — ps_ttm > 0, 按市销率从低到高月度轮动。"""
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
    "id": "vq_low_ps_value",
    "name": "全市场低市销率",
    "description": "最新已公告 PS_TTM > 0, 按市销率从低到高月度轮动",
    "tags": ["VibeQuant", "低估值", "PIT财务"],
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
    "backtest_regime_states": ["strong", "lean_strong"],
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 114.29,
        "annual_return_pct": 14.22,
        "max_drawdown_pct": -26.22,
        "sharpe": 0.75,
        "win_rate_pct": 39.78,
        "n_trades": 274,
        "active_years": 6,
        "regime_rank": 16,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq33_entry"]
EXIT_SIGNALS = ["signal_vq33_exit"]
STOP_LOSS = -0.1
TAKE_PROFIT = 0.25


class VQLowPSValueStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "raw_close", "total_shares", "ps_ttm"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 5

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        ps = safe_feature(market, "ps_ttm")
        eligible = base_universe_mask(market) & np.isfinite(ps) & (ps > 0.0)
        score = equal_weight_rank_score(eligible, [(ps, -1)])
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 30)),
            keep_n=int(params.get("keep_n", 30)),
            rebalance_mode="monthly",
            entry_signal_id="signal_vq33_entry",
            exit_signal_id="signal_vq33_exit",
        )


MATRIX_STRATEGY = VQLowPSValueStrategy()
