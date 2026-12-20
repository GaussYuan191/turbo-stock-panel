"""VQ28 六十日量价背离 — 60日量价相关系数最低轮动。"""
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
    "id": "vq_pv_divergence_60d",
    "name": "六十日量价背离",
    "description": "按 60 日价格变化与对数放量幅度的相关系数从低到高轮动, 捕捉量价背离机会",
    "tags": ["VibeQuant", "量价信号", "背离"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 10, "min": 1, "max": 50, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 10, "min": 1, "max": 100, "step": 1},
        {"id": "rebalance_interval", "label": "调仓间隔(交易日)", "type": "int", "default": 5, "min": 1, "max": 60, "step": 1},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "牛市进攻",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 65.18,
        "annual_return_pct": 9.15,
        "max_drawdown_pct": -32.69,
        "sharpe": 0.49,
        "win_rate_pct": 49.17,
        "n_trades": 1511,
        "active_years": 6,
        "regime_rank": 10,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq28_entry"]
EXIT_SIGNALS = ["signal_vq28_exit"]
STOP_LOSS = -0.08
TAKE_PROFIT = 0.2


class VQPVDivergence60dStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 65

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        eligible = base_universe_mask(market)
        corr = safe_feature(market, "pv_corr_60d")
        score = equal_weight_rank_score(eligible, [(corr, -1)])
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 10)),
            keep_n=int(params.get("keep_n", 10)),
            rebalance_mode="every_n",
            rebalance_interval=int(params.get("rebalance_interval", 5)),
            entry_signal_id="signal_vq28_entry",
            exit_signal_id="signal_vq28_exit",
        )


MATRIX_STRATEGY = VQPVDivergence60dStrategy()
