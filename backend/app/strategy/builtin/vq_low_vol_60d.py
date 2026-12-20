"""VQ05 月度低波动 — 60日收益率波动率最低轮动。"""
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
    "id": "vq_low_vol_60d",
    "name": "月度低波动",
    "description": "20日均成交额 >= 2000万, 按 60 日收益率波动率从低到高月度轮动",
    "tags": ["VibeQuant", "低波与风控", "轮动"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=120),
    "params": [
        {"id": "min_amount_20d_yi", "label": "20日均成交额下限(亿)", "type": "float", "default": 0.2, "min": 0.0, "max": 5.0, "step": 0.05},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 6, "min": 1, "max": 50, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 12, "min": 1, "max": 100, "step": 1},
        {"id": "rebalance_mode", "label": "调仓周期", "type": "select", "options": ["monthly", "weekly", "daily", "every_n"], "default": "monthly"},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "backtest_regime_states": ["weak", "lean_weak"],
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 70.03,
        "annual_return_pct": 9.7,
        "max_drawdown_pct": -14.19,
        "sharpe": 0.91,
        "win_rate_pct": 55.37,
        "n_trades": 242,
        "active_years": 6,
        "regime_rank": 27,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq05_entry"]
EXIT_SIGNALS = ["signal_vq05_exit"]
STOP_LOSS = -0.1
TAKE_PROFIT = 0.25


class VQLowVol60dStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "amount"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 65

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        eligible = base_universe_mask(market)
        min_amt = float(params.get("min_amount_20d_yi", 0.2))
        if min_amt > 0.0:
            amt20 = safe_feature(market, "amount_mean_20d")
            eligible &= np.isfinite(amt20) & (amt20 >= min_amt)
        vol60 = safe_feature(market, "vol_60d")
        score = equal_weight_rank_score(eligible, [(vol60, -1)])
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 6)),
            keep_n=int(params.get("keep_n", 12)),
            rebalance_mode=str(params.get("rebalance_mode", "monthly")),
            entry_signal_id="signal_vq05_entry",
            exit_signal_id="signal_vq05_exit",
        )


MATRIX_STRATEGY = VQLowVol60dStrategy()
