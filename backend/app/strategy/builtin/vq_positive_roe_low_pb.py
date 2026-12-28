"""VQ22 正盈利低市净率 — PB > 0 且 ROE > 0, 按 PB 从低到高月度轮动。"""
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
    "id": "vq_positive_roe_low_pb",
    "name": "正盈利低市净率",
    "description": "最新已公告 ROE > 0 且 PB > 0, 按市净率从低到高月度轮动",
    "tags": ["VibeQuant", "低估值", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "require_ma60", "label": "研究 · 收盘不低于60日均线", "type": "bool", "default": False},
        {"id": "rebalance_only_entry", "label": "仅在调仓日开仓（关闭恢复旧版逐日补位）", "type": "bool", "default": True},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 20, "min": 1, "max": 100, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 20, "min": 1, "max": 100, "step": 1},
        {"id": "rebalance_mode", "label": "调仓周期", "type": "select", "options": ["monthly", "weekly", "daily", "every_n"], "default": "monthly"},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "熊市防守",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 18.8,
        "annual_return_pct": 3.05,
        "max_drawdown_pct": -30.43,
        "sharpe": 0.25,
        "win_rate_pct": 36.49,
        "n_trades": 296,
        "active_years": 6,
        "regime_rank": 4,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq22_entry"]
EXIT_SIGNALS = ["signal_vq22_exit"]
STOP_LOSS = -0.1
TAKE_PROFIT = 0.25


class VQPositiveROELowPBStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "raw_close", "pb_latest", "roe_latest"})

    def required_warmup_bars(self, params: dict) -> int:
        return 60 if params.get("require_ma60", False) else 5

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        pb = safe_feature(market, "pb_latest")
        roe = safe_feature(market, "roe_latest")
        eligible = (
            base_universe_mask(market, basic_filter=META["basic_filter"])
            & np.isfinite(pb)
            & (pb > 0.0)
            & np.isfinite(roe)
            & (roe > 0.0)
        )
        if params.get("require_ma60", False):
            ma60 = safe_feature(market, "ma60")
            eligible &= np.isfinite(ma60) & (market.close >= ma60)
        score = equal_weight_rank_score(eligible, [(pb, -1)])
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 20)),
            keep_n=int(params.get("keep_n", 20)),
            rebalance_mode=str(params.get("rebalance_mode", "monthly")),
            rebalance_only_entry=bool(params.get("rebalance_only_entry", True)),
            entry_signal_id="signal_vq22_entry",
            exit_signal_id="signal_vq22_exit",
        )


MATRIX_STRATEGY = VQPositiveROELowPBStrategy()
