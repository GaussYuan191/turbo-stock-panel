"""VQ17 小市值低换手双排 — 总市值低 + 250日均换手低, 每5日轮动。"""
from _rank_rotation import (
    DEFAULT_BOARDS,
    base_universe_mask,
    build_rotation_signal_matrix,
    equal_weight_rank_score,
    safe_feature,
    total_cap_yi,
    vq_basic_filter,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix

META = {
    "id": "vq_small_cap_low_turnover",
    "name": "小市值低换手双排",
    "description": "总市值与 250 日平均换手率等权双低排名, 每 5 个交易日轮动",
    "tags": ["VibeQuant", "多因子组合", "小市值", "低换手"],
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
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 583.18,
        "annual_return_pct": 39.81,
        "max_drawdown_pct": -34.02,
        "sharpe": 1.47,
        "win_rate_pct": 53.45,
        "n_trades": 653,
        "active_years": 6,
        "regime_rank": 2,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq17_entry"]
EXIT_SIGNALS = ["signal_vq17_exit"]
STOP_LOSS = -0.1
TAKE_PROFIT = 0.25


class VQSmallCapLowTurnoverStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "raw_close", "total_shares", "turnover_rate"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 255

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        eligible = base_universe_mask(market)
        tcap = total_cap_yi(market)
        turn250 = safe_feature(market, "turn_mean_250d")
        score = equal_weight_rank_score(eligible, [(tcap, -1), (turn250, -1)])
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 10)),
            keep_n=int(params.get("keep_n", 10)),
            rebalance_mode="every_n",
            rebalance_interval=int(params.get("rebalance_interval", 5)),
            entry_signal_id="signal_vq17_entry",
            exit_signal_id="signal_vq17_exit",
        )


MATRIX_STRATEGY = VQSmallCapLowTurnoverStrategy()
