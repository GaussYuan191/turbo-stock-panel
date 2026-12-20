"""VQ01 小盘均线回归 — 流通市值前8名中按20日均线乖离率低位轮动。"""
from _rank_rotation import (
    DEFAULT_BOARDS,
    apply_shortlist_mask,
    base_universe_mask,
    build_rotation_signal_matrix,
    equal_weight_rank_score,
    float_cap_yi,
    safe_feature,
    vq_basic_filter,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix

META = {
    "id": "vq_small_cap_ma_reversion",
    "name": "小盘均线回归",
    "description": "流通市值最小前 N 只股票中, 选 20 日乖离率最低标的周度轮动",
    "tags": ["VibeQuant", "量价信号", "小盘", "均线回归"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "shortlist_n", "label": "小盘候选池数量", "type": "int", "default": 8, "min": 4, "max": 50, "step": 1},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 4, "min": 1, "max": 30, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 8, "min": 1, "max": 50, "step": 1},
        {"id": "rebalance_mode", "label": "调仓周期", "type": "select", "options": ["weekly", "monthly", "daily", "every_n"], "default": "weekly"},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 369.51,
        "annual_return_pct": 30.96,
        "max_drawdown_pct": -33.03,
        "sharpe": 1.43,
        "win_rate_pct": 51.23,
        "n_trades": 689,
        "active_years": 6,
        "regime_rank": 4,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq01_entry"]
EXIT_SIGNALS = ["signal_vq01_exit"]
STOP_LOSS = -0.08
TAKE_PROFIT = 0.2


class VQSmallCapMAReversionStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "raw_close", "float_shares"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 25

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        base = base_universe_mask(market)
        fcap = float_cap_yi(market)
        bias20 = safe_feature(market, "ma20_bias")
        shortlisted = apply_shortlist_mask(base, fcap, -1, int(params.get("shortlist_n", 8)))
        score = equal_weight_rank_score(shortlisted, [(bias20, -1)])
        return build_rotation_signal_matrix(
            market,
            shortlisted,
            score,
            top_n=int(params.get("top_n", 4)),
            keep_n=int(params.get("keep_n", 8)),
            rebalance_mode=str(params.get("rebalance_mode", "weekly")),
            entry_signal_id="signal_vq01_entry",
            exit_signal_id="signal_vq01_exit",
        )


MATRIX_STRATEGY = VQSmallCapMAReversionStrategy()
