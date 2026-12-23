"""VQ34 低负债三十股 — 按最新已公告资产负债率从低到高月度轮动。"""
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
    "id": "vq_low_leverage",
    "name": "低负债三十股",
    "description": "按最新已公告资产负债率从低到高筛选, 月度轮动",
    "tags": ["VibeQuant", "低波与风控", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 20, "min": 1, "max": 100, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 45, "min": 1, "max": 100, "step": 1},
        {"id": "rebalance_mode", "label": "调仓周期", "type": "select", "options": ["monthly", "weekly", "daily", "every_n"], "default": "monthly"},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 90.26,
        "annual_return_pct": 11.87,
        "max_drawdown_pct": -24.24,
        "sharpe": 0.71,
        "win_rate_pct": 54.73,
        "n_trades": 148,
        "active_years": 6,
        "regime_rank": 23,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq34_entry"]
EXIT_SIGNALS = ["signal_vq34_exit"]
STOP_LOSS = -0.15
TAKE_PROFIT = 0.30


class VQLowLeverageStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "raw_close", "pb_latest", "debt_ratio_latest"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 65

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        debt = safe_feature(market, "debt_ratio_latest")
        pb = safe_feature(market, "pb_latest")
        eligible = (
            base_universe_mask(market)
            & np.isfinite(debt)
            & (debt >= 0.0)
            & np.isfinite(pb)
            & (pb > 0.0)
        )
        score = equal_weight_rank_score(
            eligible,
            [(debt, -1), (safe_feature(market, "vol_60d"), -1), (pb, -1)],
        )
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 20)),
            keep_n=int(params.get("keep_n", 45)),
            rebalance_mode=str(params.get("rebalance_mode", "monthly")),
            entry_signal_id="signal_vq34_entry",
            exit_signal_id="signal_vq34_exit",
        )


MATRIX_STRATEGY = VQLowLeverageStrategy()
