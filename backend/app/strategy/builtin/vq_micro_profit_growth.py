"""VQ20 微盘盈利增长双排 — 正盈利, 流通市值低 + 净利润增速高每日轮动。"""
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
    "id": "vq_micro_profit_growth",
    "name": "微盘盈利增长双排",
    "description": "PE_TTM > 0, 按流通市值从低到高与净利同比增速从高到低等权周度轮动",
    "tags": ["VibeQuant", "质量成长", "微盘", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=250),
    "params": [
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 10, "min": 1, "max": 50, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 20, "min": 1, "max": 100, "step": 1},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "牛市进攻",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 94.1,
        "annual_return_pct": 12.26,
        "max_drawdown_pct": -43.95,
        "sharpe": 0.55,
        "win_rate_pct": 46.39,
        "n_trades": 1274,
        "active_years": 6,
        "regime_rank": 5,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq20_entry"]
EXIT_SIGNALS = ["signal_vq20_exit"]
STOP_LOSS = -0.08
TAKE_PROFIT = 0.2


class VQMicroProfitGrowthStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({
            "close", "volume", "raw_close", "total_shares", "float_shares",
            "pe_ttm", "net_income_yoy_latest",
        })

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 5

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        pe = safe_feature(market, "pe_ttm")
        fcap = float_cap_yi(market)
        growth = safe_feature(market, "net_income_yoy_latest")
        eligible = base_universe_mask(market) & np.isfinite(pe) & (pe > 0.0)
        score = equal_weight_rank_score(eligible, [(fcap, -1), (growth, 1)])
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 10)),
            keep_n=int(params.get("keep_n", 20)),
            rebalance_mode="weekly",
            entry_signal_id="signal_vq20_entry",
            exit_signal_id="signal_vq20_exit",
        )


MATRIX_STRATEGY = VQMicroProfitGrowthStrategy()
