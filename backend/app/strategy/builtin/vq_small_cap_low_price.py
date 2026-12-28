"""VQ08 小市值低股价 — 流通市值与未复权收盘价双低周度轮动。"""
import numpy as np
from _rank_rotation import (
    DEFAULT_BOARDS,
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
    "id": "vq_small_cap_low_price",
    "name": "小市值低股价",
    "description": "剔除 2 元以下低价股, 按流通市值与股价等权双低周度轮动",
    "tags": ["VibeQuant", "多因子组合", "小市值", "低股价"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "rank_low_vol", "label": "研究 · 等权加入20日低波动排名", "type": "bool", "default": False},
        {"id": "rebalance_only_entry", "label": "仅在调仓日开仓（关闭恢复旧版逐日补位）", "type": "bool", "default": True},
        {"id": "min_price", "label": "最低股价(元)", "type": "float", "default": 2.0, "min": 0.0, "max": 10.0, "step": 0.5},
        {"id": "min_amount_20d_yi", "label": "20日均成交额下限(亿)", "type": "float", "default": 0.1, "min": 0.0, "max": 5.0, "step": 0.05},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 6, "min": 1, "max": 50, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 12, "min": 1, "max": 100, "step": 1},
        {"id": "rebalance_mode", "label": "调仓周期", "type": "select", "options": ["weekly", "monthly", "daily", "every_n"], "default": "weekly"},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "稳健策略",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 900.0,
        "annual_return_pct": 49.42,
        "max_drawdown_pct": -29.08,
        "sharpe": 1.7,
        "win_rate_pct": 46.2,
        "n_trades": 606,
        "active_years": 6,
        "regime_rank": 1,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq08_entry"]
EXIT_SIGNALS = ["signal_vq08_exit"]
STOP_LOSS = -0.1
TAKE_PROFIT = 0.25


class VQSmallCapLowPriceStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "amount", "raw_close", "float_shares"})

    def coverage_fields(self, params: dict) -> tuple[str, ...]:
        """Non-optional economic observations for explaining an empty run."""
        return ("float_shares",)

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 25

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        eligible = base_universe_mask(market, basic_filter=META["basic_filter"])
        raw_close = raw_close_matrix(market)
        eligible &= np.isfinite(raw_close) & (raw_close > float(params.get("min_price", 2.0)))
        min_amt = float(params.get("min_amount_20d_yi", 0.1))
        if min_amt > 0.0:
            amt20 = safe_feature(market, "amount_mean_20d")
            eligible &= np.isfinite(amt20) & (amt20 >= min_amt)
        fcap = float_cap_yi(market)
        terms = [(fcap, -1), (raw_close, -1)]
        if params.get("rank_low_vol", False):
            terms.append((safe_feature(market, "annual_vol_20d"), -1))
        score = equal_weight_rank_score(eligible, terms)
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 6)),
            keep_n=int(params.get("keep_n", 12)),
            rebalance_mode=str(params.get("rebalance_mode", "weekly")),
            rebalance_only_entry=bool(params.get("rebalance_only_entry", True)),
            entry_signal_id="signal_vq08_entry",
            exit_signal_id="signal_vq08_exit",
        )


MATRIX_STRATEGY = VQSmallCapLowPriceStrategy()
