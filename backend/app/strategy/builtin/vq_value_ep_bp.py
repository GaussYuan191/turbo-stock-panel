"""VQ06/12/14 低估值 EP+BP — 支持 EP+BP 双排、百亿市值低PB、低PE低PB 参数切换。"""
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
    "id": "vq_value_ep_bp",
    "name": "低估值 EP+BP",
    "description": "合并 VQ06/12/14: 可切换 EP+BP 双因子或纯 BP, 支持流通市值下限与 PE 上限过滤",
    "tags": ["VibeQuant", "低估值", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=120),
    "params": [
        {"id": "require_ma60", "label": "研究 · 收盘不低于60日均线", "type": "bool", "default": False},
        {"id": "rebalance_only_entry", "label": "仅在调仓日开仓（关闭恢复旧版逐日补位）", "type": "bool", "default": True},
        {"id": "rank_mode", "label": "排序方式", "type": "select", "options": ["ep_bp", "bp_only"], "default": "ep_bp"},
        {"id": "min_float_cap_yi", "label": "最小流通市值(亿)", "type": "float", "default": 0.0, "min": 0.0, "max": 1000.0, "step": 10.0},
        {"id": "max_pe", "label": "PE上限(0为不限)", "type": "float", "default": 0.0, "min": 0.0, "max": 200.0, "step": 5.0},
        {"id": "min_amount_20d_yi", "label": "20日均成交额下限(亿)", "type": "float", "default": 0.2, "min": 0.0, "max": 5.0, "step": 0.05},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 6, "min": 1, "max": 50, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 12, "min": 1, "max": 100, "step": 1},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "熊市防守",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 26.43,
        "annual_return_pct": 4.17,
        "max_drawdown_pct": -18.79,
        "sharpe": 0.36,
        "win_rate_pct": 42.71,
        "n_trades": 199,
        "active_years": 6,
        "regime_rank": 3,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq_value_entry"]
EXIT_SIGNALS = ["signal_vq_value_exit"]
STOP_LOSS = -0.1
TAKE_PROFIT = 0.25


class VQValueEPBPStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({
            "close", "volume", "amount", "raw_close", "total_shares", "float_shares",
            "pe_ttm", "ep_ttm", "pb_latest",
        })

    def required_warmup_bars(self, params: dict) -> int:
        return 60 if params.get("require_ma60", False) else 25

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        eligible = base_universe_mask(market, basic_filter=META["basic_filter"])
        pb = safe_feature(market, "pb_latest")
        pe = safe_feature(market, "pe_ttm")
        ep = safe_feature(market, "ep_ttm")
        eligible &= np.isfinite(pb) & (pb > 0.0) & np.isfinite(pe) & (pe > 0.0)

        min_fcap = float(params.get("min_float_cap_yi", 0.0))
        if min_fcap > 0.0:
            fcap = float_cap_yi(market)
            eligible &= np.isfinite(fcap) & (fcap > min_fcap)
        max_pe = float(params.get("max_pe", 0.0))
        if max_pe > 0.0:
            eligible &= pe < max_pe
        min_amt = float(params.get("min_amount_20d_yi", 0.2))
        if min_amt > 0.0:
            amt20 = safe_feature(market, "amount_mean_20d")
            eligible &= np.isfinite(amt20) & (amt20 >= min_amt)

        terms = [(pb, -1)] if str(params.get("rank_mode", "ep_bp")) == "bp_only" else [(ep, 1), (pb, -1)]
        if params.get("require_ma60", False):
            ma60 = safe_feature(market, "ma60")
            eligible &= np.isfinite(ma60) & (market.close >= ma60)
        score = equal_weight_rank_score(eligible, terms)
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 6)),
            keep_n=int(params.get("keep_n", 12)),
            rebalance_mode="monthly",
            rebalance_only_entry=bool(params.get("rebalance_only_entry", True)),
            entry_signal_id="signal_vq_value_entry",
            exit_signal_id="signal_vq_value_exit",
        )


MATRIX_STRATEGY = VQValueEPBPStrategy()
