"""VQ09/30 小市值盈利成长 — 合并盈利小盘(VQ09)与双增三成小盘(VQ30)。"""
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
    "id": "vq_small_cap_profitable",
    "name": "小市值盈利成长",
    "description": "合并 VQ09/30: 正盈利小市值轮动, 可配置营收/净利增速、PE/PB上限与市值口径",
    "tags": ["VibeQuant", "小市值", "成长", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "require_double_growth", "label": "研究 · 营收和净利同比均为正", "type": "bool", "default": False},
        {"id": "rebalance_only_entry", "label": "仅在调仓日开仓（关闭恢复旧版逐日补位）", "type": "bool", "default": True},
        {"id": "cap_type", "label": "市值口径", "type": "select", "options": ["float", "total"], "default": "float"},
        {"id": "min_price", "label": "最低股价(元)", "type": "float", "default": 3.0, "min": 0.0, "max": 20.0, "step": 0.5},
        {"id": "min_amount_20d_yi", "label": "20日均成交额下限(亿)", "type": "float", "default": 0.1, "min": 0.0, "max": 5.0, "step": 0.05},
        {"id": "require_roe_pos", "label": "要求ROE>0", "type": "bool", "default": True},
        {"id": "min_sales_yoy", "label": "营收同比下限(%)", "type": "float", "default": 0.0, "min": -50.0, "max": 200.0, "step": 5.0},
        {"id": "min_profit_yoy", "label": "净利同比下限(%)", "type": "float", "default": 0.0, "min": -50.0, "max": 200.0, "step": 5.0},
        {"id": "max_pe", "label": "PE上限(0为不限)", "type": "float", "default": 0.0, "min": 0.0, "max": 200.0, "step": 5.0},
        {"id": "max_pb", "label": "PB上限(0为不限)", "type": "float", "default": 0.0, "min": 0.0, "max": 50.0, "step": 0.5},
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
        "total_return_pct": 216.53,
        "annual_return_pct": 22.26,
        "max_drawdown_pct": -37.06,
        "sharpe": 0.95,
        "win_rate_pct": 45.57,
        "n_trades": 474,
        "active_years": 6,
        "regime_rank": 1,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq_small_profitable_entry"]
EXIT_SIGNALS = ["signal_vq_small_profitable_exit"]
STOP_LOSS = -0.1
TAKE_PROFIT = 0.25


class VQSmallCapProfitableStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({
            "close", "volume", "amount", "raw_close", "total_shares", "float_shares",
            "pe_ttm", "pb_latest", "roe_latest", "revenue_yoy_latest", "net_income_yoy_latest",
        })

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 25

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        eligible = base_universe_mask(market, basic_filter=META["basic_filter"])
        raw_close = raw_close_matrix(market)
        pe = safe_feature(market, "pe_ttm")
        eligible &= np.isfinite(pe) & (pe > 0.0)
        min_price = float(params.get("min_price", 3.0))
        if min_price > 0.0:
            eligible &= np.isfinite(raw_close) & (raw_close > min_price)
        min_amt = float(params.get("min_amount_20d_yi", 0.1))
        if min_amt > 0.0:
            amt20 = safe_feature(market, "amount_mean_20d")
            eligible &= np.isfinite(amt20) & (amt20 >= min_amt)
        if bool(params.get("require_roe_pos", True)):
            roe = safe_feature(market, "roe_latest")
            eligible &= np.isfinite(roe) & (roe > 0.0)
        double_growth = params.get("require_double_growth", False)
        min_sy = float(params.get("min_sales_yoy", 0.0))
        if double_growth or min_sy > 0.0:
            sy = safe_feature(market, "revenue_yoy_latest")
            eligible &= np.isfinite(sy) & (sy > max(min_sy, 0.0))
        min_py = float(params.get("min_profit_yoy", 0.0))
        if double_growth or min_py > 0.0:
            py = safe_feature(market, "net_income_yoy_latest")
            eligible &= np.isfinite(py) & (py > max(min_py, 0.0))
        max_pe = float(params.get("max_pe", 0.0))
        if max_pe > 0.0:
            eligible &= pe < max_pe
        max_pb = float(params.get("max_pb", 0.0))
        if max_pb > 0.0:
            pb = safe_feature(market, "pb_latest")
            eligible &= np.isfinite(pb) & (pb < max_pb)

        cap = float_cap_yi(market) if str(params.get("cap_type", "float")) == "float" else total_cap_yi(market)
        score = equal_weight_rank_score(eligible, [(cap, -1)])
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 6)),
            keep_n=int(params.get("keep_n", 12)),
            rebalance_mode="weekly",
            rebalance_only_entry=bool(params.get("rebalance_only_entry", True)),
            entry_signal_id="signal_vq_small_profitable_entry",
            exit_signal_id="signal_vq_small_profitable_exit",
        )


MATRIX_STRATEGY = VQSmallCapProfitableStrategy()
