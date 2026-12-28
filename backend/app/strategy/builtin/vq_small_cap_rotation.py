"""VQ02/04/16/24/25/26 参数化小市值轮动 — 支持总市值/流通市值、价格与成交额门槛及周期切换。"""
import numpy as np
from _rank_rotation import (
    DEFAULT_BOARDS,
    base_universe_mask,
    build_rotation_signal_matrix,
    equal_weight_rank_score,
    float_cap_yi,
    raw_close_matrix,
    safe_feature,
    total_cap_yi,
    vq_basic_filter,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix

META = {
    "id": "vq_small_cap_rotation",
    "name": "小市值轮动",
    "description": "合并 VQ02/04/16/24/25/26: 可切换总/流通市值、最低价、成交额门槛与轮动频率",
    "tags": ["VibeQuant", "小市值", "轮动"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "rank_low_vol", "label": "研究 · 等权加入20日低波动排名", "type": "bool", "default": False},
        {"id": "rebalance_only_entry", "label": "仅在调仓日开仓（关闭恢复旧版逐日补位）", "type": "bool", "default": True},
        {"id": "cap_type", "label": "市值口径", "type": "select", "options": ["total", "float"], "default": "total"},
        {"id": "min_price", "label": "最低股价(元)", "type": "float", "default": 0.0, "min": 0.0, "max": 20.0, "step": 0.5},
        {"id": "min_amount_20d_yi", "label": "20日均成交额下限(亿)", "type": "float", "default": 0.0, "min": 0.0, "max": 5.0, "step": 0.05},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 10, "min": 1, "max": 400, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 10, "min": 1, "max": 400, "step": 1},
        {"id": "rebalance_mode", "label": "调仓周期", "type": "select", "options": ["monthly", "weekly", "daily", "every_n"], "default": "monthly"},
        {"id": "rebalance_interval", "label": "N日调仓间隔", "type": "int", "default": 5, "min": 1, "max": 60, "step": 1},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "牛市进攻",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 777.89,
        "annual_return_pct": 46.06,
        "max_drawdown_pct": -43.17,
        "sharpe": 1.37,
        "win_rate_pct": 49.62,
        "n_trades": 651,
        "active_years": 6,
        "regime_rank": 1,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq_small_cap_entry"]
EXIT_SIGNALS = ["signal_vq_small_cap_exit"]
STOP_LOSS = -0.1
TAKE_PROFIT = 0.25


class VQSmallCapRotationStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "amount", "raw_close", "total_shares", "float_shares"})

    def coverage_fields(self, params: dict) -> tuple[str, ...]:
        """Non-optional economic observations for explaining an empty run."""
        return ("float_shares",) if params.get("cap_type") == "float" else ("total_shares",)

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 25

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        eligible = base_universe_mask(market, basic_filter=META["basic_filter"])
        raw_close = raw_close_matrix(market)
        min_price = float(params.get("min_price", 0.0))
        if min_price > 0.0:
            eligible &= np.isfinite(raw_close) & (raw_close > min_price)
        min_amt = float(params.get("min_amount_20d_yi", 0.0))
        if min_amt > 0.0:
            amt20 = safe_feature(market, "amount_mean_20d")
            eligible &= np.isfinite(amt20) & (amt20 >= min_amt)
        cap_type = str(params.get("cap_type", "total"))
        cap = float_cap_yi(market) if cap_type == "float" else total_cap_yi(market)
        eligible &= np.isfinite(cap)
        terms = [(cap, -1)]
        if params.get("rank_low_vol", False):
            terms.append((safe_feature(market, "annual_vol_20d"), -1))
        score = equal_weight_rank_score(eligible, terms)
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 10)),
            keep_n=int(params.get("keep_n", 10)),
            rebalance_mode=str(params.get("rebalance_mode", "monthly")),
            rebalance_interval=int(params.get("rebalance_interval", 5)),
            rebalance_only_entry=bool(params.get("rebalance_only_entry", True)),
            entry_signal_id="signal_vq_small_cap_entry",
            exit_signal_id="signal_vq_small_cap_exit",
        )


MATRIX_STRATEGY = VQSmallCapRotationStrategy()
