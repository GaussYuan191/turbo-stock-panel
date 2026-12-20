"""红利低波防守 — 高股息短名单中优选 60/240日低波动标的 (仿中证红利低波构造)。"""
import numpy as np
from _rank_rotation import (
    DEFAULT_BOARDS,
    apply_shortlist_mask,
    base_universe_mask,
    build_rotation_signal_matrix,
    equal_weight_rank_score,
    safe_feature,
    vq_basic_filter,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix

META = {
    "id": "dividend_low_vol",
    "name": "红利低波防守",
    "description": "连续分红盈利股中筛选股息率最高前100只, 再按60/240日低波动与高股息综合月度轮动",
    "tags": ["红利", "高股息", "低波动", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=120),
    "params": [
        {"id": "min_div_years", "label": "近3年最少分红年数", "type": "int", "default": 2, "min": 1, "max": 3, "step": 1},
        {"id": "min_div_yield", "label": "股息率TTM下限(%)", "type": "float", "default": 2.5, "min": 0.5, "max": 10.0, "step": 0.5},
        {"id": "max_div_yield", "label": "股息率TTM上限(%)", "type": "float", "default": 20.0, "min": 5.0, "max": 50.0, "step": 1.0},
        {"id": "min_amount_20d_yi", "label": "20日均成交额下限(亿)", "type": "float", "default": 0.3, "min": 0.0, "max": 5.0, "step": 0.1},
        {"id": "shortlist_n", "label": "高股息初筛池数量", "type": "int", "default": 100, "min": 20, "max": 500, "step": 10},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 20, "min": 1, "max": 100, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 40, "min": 1, "max": 100, "step": 1},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 93.16,
        "annual_return_pct": 12.17,
        "max_drawdown_pct": -13.49,
        "sharpe": 0.89,
        "win_rate_pct": 59.15,
        "n_trades": 142,
        "active_years": 6,
        "regime_rank": 17,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_dividend_low_vol_entry"]
EXIT_SIGNALS = ["signal_dividend_low_vol_exit"]
STOP_LOSS = -0.12
TAKE_PROFIT = 0.28


class DividendLowVolStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({
            "close", "volume", "amount", "raw_close", "total_shares",
            "dividend_yield_ttm", "dividend_years_3y", "roe_latest", "ep_ttm",
        })

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 245

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        div_y = safe_feature(market, "dividend_yield_ttm")
        div_yrs = safe_feature(market, "dividend_years_3y")
        roe = safe_feature(market, "roe_latest")
        ep = safe_feature(market, "ep_ttm")
        eligible = (
            base_universe_mask(market)
            & np.isfinite(div_yrs)
            & (div_yrs >= float(params.get("min_div_years", 2)))
            & np.isfinite(div_y)
            & (div_y >= float(params.get("min_div_yield", 2.5)))
            & (div_y <= float(params.get("max_div_yield", 20.0)))
            & np.isfinite(roe)
            & (roe > 0.0)
            & np.isfinite(ep)
            & (ep > 0.0)
        )
        min_amt = float(params.get("min_amount_20d_yi", 0.3))
        if min_amt > 0.0:
            amt20 = safe_feature(market, "amount_mean_20d")
            eligible &= np.isfinite(amt20) & (amt20 >= min_amt)

        shortlist = apply_shortlist_mask(
            eligible,
            div_y,
            1,
            int(params.get("shortlist_n", 100)),
        )
        vol60 = safe_feature(market, "vol_60d")
        vol240 = safe_feature(market, "vol_240d")
        score = equal_weight_rank_score(shortlist, [(vol60, -1), (vol240, -1), (div_y, 1)])
        return build_rotation_signal_matrix(
            market,
            shortlist,
            score,
            top_n=int(params.get("top_n", 20)),
            keep_n=int(params.get("keep_n", 40)),
            rebalance_mode="monthly",
            entry_signal_id="signal_dividend_low_vol_entry",
            exit_signal_id="signal_dividend_low_vol_exit",
        )


MATRIX_STRATEGY = DividendLowVolStrategy()
