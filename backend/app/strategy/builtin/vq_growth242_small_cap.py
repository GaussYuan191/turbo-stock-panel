"""VQ39/40 双增长现金流小盘 — 合并 242日双增长净利率小盘(VQ39)与利润跳升现金流(VQ40)。"""
import numpy as np
from _rank_rotation import (
    MAIN_GEM_BOARDS,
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
    "id": "vq_growth242_small_cap",
    "name": "双增长现金流小盘",
    "description": "合并 VQ39/40: 242日 TTM 营收/净利/现金流成长过滤后的小流通市值轮动",
    "tags": ["VibeQuant", "小市值", "成长", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=MAIN_GEM_BOARDS, exclude_new_days=253),
    "params": [
        {"id": "min_float_cap_yi", "label": "最小流通市值(亿)", "type": "float", "default": 5.0, "min": 0.0, "max": 500.0, "step": 1.0},
        {"id": "max_float_cap_yi", "label": "最大流通市值(亿, 0不限)", "type": "float", "default": 0.0, "min": 0.0, "max": 1000.0, "step": 5.0},
        {"id": "max_price", "label": "最高股价(元, 0不限)", "type": "float", "default": 20.0, "min": 0.0, "max": 200.0, "step": 1.0},
        {"id": "max_float_shares_yi", "label": "最大流通股本(亿股, 0不限)", "type": "float", "default": 1.0, "min": 0.0, "max": 50.0, "step": 0.5},
        {"id": "min_sales_growth_242d", "label": "242日营收增幅下限(%)", "type": "float", "default": 10.0, "min": 0.0, "max": 500.0, "step": 5.0},
        {"id": "min_profit_growth_242d", "label": "242日净利增幅下限(%)", "type": "float", "default": 10.0, "min": 0.0, "max": 2000.0, "step": 10.0},
        {"id": "min_ocf_growth_242d", "label": "242日现金流增幅下限(%)", "type": "float", "default": 0.0, "min": 0.0, "max": 500.0, "step": 5.0},
        {"id": "min_net_margin", "label": "净利率下限(%)", "type": "float", "default": 5.0, "min": -50.0, "max": 100.0, "step": 1.0},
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
        "total_return_pct": 78.09,
        "annual_return_pct": 10.59,
        "max_drawdown_pct": -20.47,
        "sharpe": 0.87,
        "win_rate_pct": 55.22,
        "n_trades": 364,
        "active_years": 6,
        "regime_rank": 25,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq_growth242_entry"]
EXIT_SIGNALS = ["signal_vq_growth242_exit"]
STOP_LOSS = -0.1
TAKE_PROFIT = 0.25


class VQGrowth242SmallCapStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({
            "close", "volume", "raw_close", "float_shares",
            "sales_growth_242d", "profit_growth_242d", "ocf_growth_242d", "net_margin_latest",
        })

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 250

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        eligible = base_universe_mask(market, boards=MAIN_GEM_BOARDS)
        fcap = float_cap_yi(market)
        eligible &= np.isfinite(fcap) & (fcap > float(params.get("min_float_cap_yi", 5.0)))
        max_fcap = float(params.get("max_float_cap_yi", 0.0))
        if max_fcap > 0.0:
            eligible &= fcap <= max_fcap
        max_price = float(params.get("max_price", 20.0))
        if max_price > 0.0:
            raw_close = raw_close_matrix(market)
            eligible &= np.isfinite(raw_close) & (raw_close < max_price)
        max_fs = float(params.get("max_float_shares_yi", 1.0))
        if max_fs > 0.0:
            fshares_yi = safe_feature(market, "float_shares") / 1e8
            eligible &= np.isfinite(fshares_yi) & (fshares_yi < max_fs)

        min_sg = float(params.get("min_sales_growth_242d", 10.0))
        if min_sg > 0.0:
            sg = safe_feature(market, "sales_growth_242d")
            eligible &= np.isfinite(sg) & (sg > min_sg)
        min_pg = float(params.get("min_profit_growth_242d", 10.0))
        if min_pg > 0.0:
            pg = safe_feature(market, "profit_growth_242d")
            eligible &= np.isfinite(pg) & (pg > min_pg)
        min_og = float(params.get("min_ocf_growth_242d", 0.0))
        if min_og > 0.0:
            og = safe_feature(market, "ocf_growth_242d")
            eligible &= np.isfinite(og) & (og > min_og)
        min_nm = float(params.get("min_net_margin", 5.0))
        if min_nm > 0.0:
            nm = safe_feature(market, "net_margin_latest")
            eligible &= np.isfinite(nm) & (nm > min_nm)

        score = equal_weight_rank_score(eligible, [(fcap, -1)])
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 5)),
            keep_n=int(params.get("keep_n", 12)),
            rebalance_mode="weekly",
            entry_signal_id="signal_vq_growth242_entry",
            exit_signal_id="signal_vq_growth242_exit",
        )


MATRIX_STRATEGY = VQGrowth242SmallCapStrategy()
