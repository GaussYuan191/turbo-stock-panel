"""VQ37 小盘价值与区间反转 — 流通市值低 + PB低(BP高) + 60日动量低 + 40日振幅低。"""
import numpy as np
from _rank_rotation import (
    DEFAULT_BOARDS,
    base_universe_mask,
    build_rotation_signal_matrix,
    equal_weight_rank_score,
    float_cap_yi,
    safe_feature,
    vq_basic_filter,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix

META = {
    "id": "vq_small_value_reversal",
    "name": "小盘价值与区间反转",
    "description": "PB > 0, 按流通市值低、BP高、60日收益低与40日价格区间窄四因子等权月度轮动",
    "tags": ["VibeQuant", "多因子组合", "反转", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 30, "min": 1, "max": 100, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 30, "min": 1, "max": 100, "step": 1},
        {"id": "rebalance_mode", "label": "调仓周期", "type": "select", "options": ["monthly", "weekly", "daily", "every_n"], "default": "monthly"},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "牛市进攻",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 53.13,
        "annual_return_pct": 7.71,
        "max_drawdown_pct": -50.57,
        "sharpe": 0.41,
        "win_rate_pct": 47.48,
        "n_trades": 914,
        "active_years": 6,
        "regime_rank": 11,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq37_entry"]
EXIT_SIGNALS = ["signal_vq37_exit"]
STOP_LOSS = -0.08
TAKE_PROFIT = 0.2


class VQSmallValueReversalStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "high", "low", "volume", "raw_close", "float_shares", "pb_latest"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 65

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        pb = safe_feature(market, "pb_latest")
        fcap = float_cap_yi(market)
        ret60 = safe_feature(market, "momentum_60d")
        rng40 = safe_feature(market, "range_40d")
        eligible = base_universe_mask(market) & np.isfinite(pb) & (pb > 0.0)
        score = equal_weight_rank_score(
            eligible,
            [(fcap, -1), (pb, -1), (ret60, -1), (rng40, -1)],
        )
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 30)),
            keep_n=int(params.get("keep_n", 30)),
            rebalance_mode=str(params.get("rebalance_mode", "monthly")),
            entry_signal_id="signal_vq37_entry",
            exit_signal_id="signal_vq37_exit",
        )


MATRIX_STRATEGY = VQSmallValueReversalStrategy()
