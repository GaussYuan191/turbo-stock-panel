"""VQ21 单季营收利润双增长 — 单季营收/净利同比双 > 25%, 按单季净利同比排序。"""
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
    "id": "vq_quarterly_dual_growth",
    "name": "单季营收利润双增",
    "description": "最新已公告单季营收与归母净利同比均 > 25%, 按单季净利同比高排序月度轮动",
    "tags": ["VibeQuant", "质量成长", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "min_q_profit_yoy", "label": "单季净利同比下限(%)", "type": "float", "default": 25.0, "min": 0.0, "max": 200.0, "step": 5.0},
        {"id": "min_q_sales_yoy", "label": "单季营收同比下限(%)", "type": "float", "default": 25.0, "min": 0.0, "max": 200.0, "step": 5.0},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 15, "min": 1, "max": 50, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 35, "min": 1, "max": 100, "step": 1},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "backtest_regime_states": ["lean_weak", "range", "lean_strong"],
    "regime_label": "牛市进攻",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 69.79,
        "annual_return_pct": 9.67,
        "max_drawdown_pct": -31.5,
        "sharpe": 0.58,
        "win_rate_pct": 50.5,
        "n_trades": 299,
        "active_years": 6,
        "regime_rank": 9,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq21_entry"]
EXIT_SIGNALS = ["signal_vq21_exit"]
STOP_LOSS = -0.15
TAKE_PROFIT = 0.30


class VQQuarterlyDualGrowthStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "raw_close", "pb_latest", "q_profit_yoy", "q_sales_yoy"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 65

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        qp = safe_feature(market, "q_profit_yoy")
        qs = safe_feature(market, "q_sales_yoy")
        pb = safe_feature(market, "pb_latest")
        eligible = (
            base_universe_mask(market)
            & np.isfinite(qp)
            & (qp > float(params.get("min_q_profit_yoy", 25.0)))
            & np.isfinite(qs)
            & (qs > float(params.get("min_q_sales_yoy", 25.0)))
            & np.isfinite(pb)
            & (pb > 0.0)
        )
        score = equal_weight_rank_score(
            eligible,
            [(qp, 1), (safe_feature(market, "vol_60d"), -1), (pb, -1)],
        )
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 15)),
            keep_n=int(params.get("keep_n", 35)),
            rebalance_mode="monthly",
            entry_signal_id="signal_vq21_entry",
            exit_signal_id="signal_vq21_exit",
        )


MATRIX_STRATEGY = VQQuarterlyDualGrowthStrategy()
