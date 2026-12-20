"""VQ27 主板小盘低价缩量 — 仅沪深主板, 排除大涨, 流通市值/股价/成交量三低。"""
import numpy as np
from _rank_rotation import (
    MAIN_BOARDS,
    base_universe_mask,
    build_rotation_signal_matrix,
    equal_weight_rank_score,
    float_cap_yi,
    raw_close_matrix,
    safe_feature,
    vq_basic_filter,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix

META = {
    "id": "vq_main_small_low_shrink",
    "name": "主板小盘低价缩量",
    "description": "仅主板且当日涨幅 < 9%, 按流通市值、股价与成交量三低每日排名轮动",
    "tags": ["VibeQuant", "多因子组合", "主板", "缩量"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=MAIN_BOARDS, exclude_new_days=1),
    "params": [
        {"id": "max_change_pct", "label": "当日涨幅上限(%)", "type": "float", "default": 9.0, "min": 1.0, "max": 20.0, "step": 0.5},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 5, "min": 1, "max": 30, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 12, "min": 1, "max": 50, "step": 1},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 162.48,
        "annual_return_pct": 18.33,
        "max_drawdown_pct": -34.5,
        "sharpe": 1.18,
        "win_rate_pct": 54.71,
        "n_trades": 1857,
        "active_years": 6,
        "regime_rank": 7,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq27_entry"]
EXIT_SIGNALS = ["signal_vq27_exit"]
STOP_LOSS = -0.08
TAKE_PROFIT = 0.2


class VQMainSmallLowShrinkStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "raw_close", "float_shares"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 10

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        eligible = base_universe_mask(market, boards=MAIN_BOARDS)
        chg = safe_feature(market, "change_pct")
        max_chg = float(params.get("max_change_pct", 9.0)) / 100.0
        eligible &= np.isfinite(chg) & (chg < max_chg)
        fcap = float_cap_yi(market)
        raw_close = raw_close_matrix(market)
        volume = safe_feature(market, "volume")
        score = equal_weight_rank_score(eligible, [(fcap, -1), (raw_close, -1), (volume, -1)])
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 5)),
            keep_n=int(params.get("keep_n", 12)),
            rebalance_mode="daily",
            entry_signal_id="signal_vq27_entry",
            exit_signal_id="signal_vq27_exit",
        )


MATRIX_STRATEGY = VQMainSmallLowShrinkStrategy()
