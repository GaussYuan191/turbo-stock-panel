"""VQ10 低换手冷门股 — 20日平均换手率最低月度轮动。"""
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
    "id": "vq_low_turnover_20d",
    "name": "低换手冷门股",
    "description": "20日均成交额 >= 1000万, 按 20 日平均换手率从低到高月度轮动",
    "tags": ["VibeQuant", "量价信号", "低换手"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "rank_low_vol", "label": "研究 · 等权加入20日低波动排名", "type": "bool", "default": False},
        {"id": "rebalance_only_entry", "label": "仅在调仓日开仓（关闭恢复旧版逐日补位）", "type": "bool", "default": True},
        {"id": "min_amount_20d_yi", "label": "20日均成交额下限(亿)", "type": "float", "default": 0.1, "min": 0.0, "max": 5.0, "step": 0.05},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 6, "min": 1, "max": 50, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 12, "min": 1, "max": 100, "step": 1},
        {"id": "rebalance_mode", "label": "调仓周期", "type": "select", "options": ["monthly", "weekly", "daily", "every_n"], "default": "monthly"},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "稳健策略",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 146.21,
        "annual_return_pct": 17.01,
        "max_drawdown_pct": -16.32,
        "sharpe": 1.3,
        "win_rate_pct": 53.39,
        "n_trades": 251,
        "active_years": 6,
        "regime_rank": 11,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq10_entry"]
EXIT_SIGNALS = ["signal_vq10_exit"]
STOP_LOSS = -0.1
TAKE_PROFIT = 0.25


class VQLowTurnover20dStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "amount", "turnover_rate"})

    def coverage_fields(self, params: dict) -> tuple[str, ...]:
        """Non-optional economic observations for explaining an empty run."""
        return ("turnover_rate",)

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 25

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        eligible = base_universe_mask(market, basic_filter=META["basic_filter"])
        min_amt = float(params.get("min_amount_20d_yi", 0.1))
        if min_amt > 0.0:
            amt20 = safe_feature(market, "amount_mean_20d")
            eligible &= np.isfinite(amt20) & (amt20 >= min_amt)
        turn20 = safe_feature(market, "turnover_mean_20d")
        terms = [(turn20, -1)]
        if params.get("rank_low_vol", False):
            terms.append((safe_feature(market, "annual_vol_20d"), -1))
        score = equal_weight_rank_score(eligible, terms)
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 6)),
            keep_n=int(params.get("keep_n", 12)),
            rebalance_mode=str(params.get("rebalance_mode", "monthly")),
            rebalance_only_entry=bool(params.get("rebalance_only_entry", True)),
            entry_signal_id="signal_vq10_entry",
            exit_signal_id="signal_vq10_exit",
        )


MATRIX_STRATEGY = VQLowTurnover20dStrategy()
