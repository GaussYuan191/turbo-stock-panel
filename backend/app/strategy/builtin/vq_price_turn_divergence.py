"""VQ36 价换背离 — 20日收盘价与换手率相关系数最低月度轮动。"""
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
    "id": "vq_price_turn_divergence",
    "name": "价换背离",
    "description": "按近20日价换相关系数低、20日均换手低与低流通市值三因子等权月度轮动",
    "tags": ["VibeQuant", "量价信号", "背离"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "rank_low_vol", "label": "研究 · 等权加入20日低波动排名", "type": "bool", "default": False},
        {"id": "rebalance_only_entry", "label": "仅在调仓日开仓（关闭恢复旧版逐日补位）", "type": "bool", "default": True},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 20, "min": 1, "max": 100, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 40, "min": 1, "max": 100, "step": 1},
        {"id": "rebalance_mode", "label": "调仓周期", "type": "select", "options": ["monthly", "weekly", "daily", "every_n"], "default": "monthly"},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "牛市进攻",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 328.49,
        "annual_return_pct": 28.89,
        "max_drawdown_pct": -40.96,
        "sharpe": 1.07,
        "win_rate_pct": 55.51,
        "n_trades": 708,
        "active_years": 6,
        "regime_rank": 2,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq36_entry"]
EXIT_SIGNALS = ["signal_vq36_exit"]
STOP_LOSS = -0.12
TAKE_PROFIT = 0.25


class VQPriceTurnDivergenceStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "raw_close", "volume", "turnover_rate"})

    def coverage_fields(self, params: dict) -> tuple[str, ...]:
        """Non-optional economic observations for explaining an empty run."""
        return ("turnover_rate",)

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 25

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        eligible = base_universe_mask(market, basic_filter=META["basic_filter"])
        corr = safe_feature(market, "turn_corr_20d")
        turn20 = safe_feature(market, "turnover_mean_20d")
        log_mv = safe_feature(market, "log_float_mv")
        terms = [(corr, -1), (turn20, -1), (log_mv, -1)]
        if params.get("rank_low_vol", False):
            terms.append((safe_feature(market, "annual_vol_20d"), -1))
        score = equal_weight_rank_score(eligible, terms)
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 20)),
            keep_n=int(params.get("keep_n", 40)),
            rebalance_mode=str(params.get("rebalance_mode", "monthly")),
            rebalance_only_entry=bool(params.get("rebalance_only_entry", True)),
            entry_signal_id="signal_vq36_entry",
            exit_signal_id="signal_vq36_exit",
        )


MATRIX_STRATEGY = VQPriceTurnDivergenceStrategy()
