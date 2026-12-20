"""红利质量现金牛 — 高股息 + 高ROE + 强现金回报 + 低PB低负债 月度轮动。"""
import numpy as np
from _rank_rotation import (
    DEFAULT_BOARDS,
    base_universe_mask,
    build_rotation_signal_matrix,
    equal_weight_rank_score,
    safe_feature,
    vq_basic_filter,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix

META = {
    "id": "dividend_quality_value",
    "name": "红利质量现金牛",
    "description": "连续分红、股息率 >= 3%、ROE >= 8%、经营现金流为正, 按股息率/EP/现金收益率/低PB/低波综合轮动",
    "tags": ["红利", "高股息", "质量价值", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "min_div_years", "label": "近3年最少分红年数", "type": "int", "default": 2, "min": 1, "max": 3, "step": 1},
        {"id": "min_div_yield", "label": "股息率TTM下限(%)", "type": "float", "default": 3.0, "min": 0.5, "max": 10.0, "step": 0.5},
        {"id": "max_div_yield", "label": "股息率TTM上限(%)", "type": "float", "default": 20.0, "min": 5.0, "max": 50.0, "step": 1.0},
        {"id": "min_roe", "label": "ROE下限(%)", "type": "float", "default": 8.0, "min": 0.0, "max": 30.0, "step": 1.0},
        {"id": "min_amount_20d_yi", "label": "20日均成交额下限(亿)", "type": "float", "default": 0.3, "min": 0.0, "max": 5.0, "step": 0.1},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 15, "min": 1, "max": 100, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 35, "min": 1, "max": 100, "step": 1},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 48.91,
        "annual_return_pct": 7.19,
        "max_drawdown_pct": -27.4,
        "sharpe": 0.48,
        "win_rate_pct": 49.38,
        "n_trades": 243,
        "active_years": 6,
        "regime_rank": 28,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_dividend_quality_entry"]
EXIT_SIGNALS = ["signal_dividend_quality_exit"]
STOP_LOSS = -0.15
TAKE_PROFIT = 0.30


class DividendQualityValueStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({
            "close", "volume", "amount", "raw_close", "total_shares",
            "dividend_yield_ttm", "dividend_years_3y",
            "roe_latest", "ocf_margin_ttm", "cash_yield_ttm",
            "ep_ttm", "pb_latest",
        })

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 65

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        div_y = safe_feature(market, "dividend_yield_ttm")
        div_yrs = safe_feature(market, "dividend_years_3y")
        roe = safe_feature(market, "roe_latest")
        ocf_margin = safe_feature(market, "ocf_margin_ttm")
        cash_y = safe_feature(market, "cash_yield_ttm")
        ep = safe_feature(market, "ep_ttm")
        pb = safe_feature(market, "pb_latest")
        vol60 = safe_feature(market, "vol_60d")
        eligible = (
            base_universe_mask(market)
            & np.isfinite(div_yrs)
            & (div_yrs >= float(params.get("min_div_years", 2)))
            & np.isfinite(div_y)
            & (div_y >= float(params.get("min_div_yield", 3.0)))
            & (div_y <= float(params.get("max_div_yield", 20.0)))
            & np.isfinite(roe)
            & (roe >= float(params.get("min_roe", 8.0)))
            & np.isfinite(ocf_margin)
            & (ocf_margin > 0.0)
            & np.isfinite(ep)
            & (ep > 0.0)
            & np.isfinite(pb)
            & (pb > 0.0)
        )
        min_amt = float(params.get("min_amount_20d_yi", 0.3))
        if min_amt > 0.0:
            amt20 = safe_feature(market, "amount_mean_20d")
            eligible &= np.isfinite(amt20) & (amt20 >= min_amt)

        score = equal_weight_rank_score(
            eligible,
            [(div_y, 1), (ep, 1), (cash_y, 1), (pb, -1), (vol60, -1)],
        )
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 15)),
            keep_n=int(params.get("keep_n", 35)),
            rebalance_mode="monthly",
            entry_signal_id="signal_dividend_quality_entry",
            exit_signal_id="signal_dividend_quality_exit",
        )


MATRIX_STRATEGY = DividendQualityValueStrategy()
