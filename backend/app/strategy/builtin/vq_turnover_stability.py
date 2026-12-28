"""VQ38 换手率稳定八股 — 20日换手率原始标准差最低, 每4日轮动。"""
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
    "id": "vq_turnover_stability",
    "name": "换手率稳定八股",
    "description": "按近 20 日换手率原始标准差从低到高筛选, 每 4 个交易日轮动",
    "tags": ["VibeQuant", "低波与风控", "换手稳定"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=251),
    "params": [
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 8, "min": 1, "max": 50, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 8, "min": 1, "max": 100, "step": 1},
        {"id": "rebalance_interval", "label": "调仓间隔(交易日)", "type": "int", "default": 4, "min": 1, "max": 60, "step": 1},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "熊市防守",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 119.78,
        "annual_return_pct": 14.72,
        "max_drawdown_pct": -13.27,
        "sharpe": 1.12,
        "win_rate_pct": 53.13,
        "n_trades": 973,
        "active_years": 6,
        "regime_rank": 15,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq38_entry"]
EXIT_SIGNALS = ["signal_vq38_exit"]
STOP_LOSS = -0.08
TAKE_PROFIT = 0.2


class VQTurnoverStabilityStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "turnover_rate"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 25

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        eligible = base_universe_mask(market)
        tstd = safe_feature(market, "turn_std_raw_20d")
        score = equal_weight_rank_score(eligible, [(tstd, -1)])
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 8)),
            keep_n=int(params.get("keep_n", 8)),
            rebalance_mode="every_n",
            rebalance_interval=int(params.get("rebalance_interval", 4)),
            entry_signal_id="signal_vq38_entry",
            exit_signal_id="signal_vq38_exit",
        )


MATRIX_STRATEGY = VQTurnoverStabilityStrategy()
