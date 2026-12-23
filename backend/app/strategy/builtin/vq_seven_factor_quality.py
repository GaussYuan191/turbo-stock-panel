"""VQ41 盈利成长低杠杆七因子 — ROE/ROA/OCF资产比/毛利率/净利同比/营收同比高 + 资产负债率低。"""
import numpy as np
from _rank_rotation import (
    DEFAULT_BOARDS,
    base_universe_mask,
    build_rotation_signal_matrix,
    equal_weight_rank_score,
    raw_close_matrix,
    safe_feature,
    vq_basic_filter,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix

META = {
    "id": "vq_seven_factor_quality",
    "name": "盈利成长低杠杆七因子",
    "description": "股价 < 30元, 按 ROE/ROA/现金资产比/毛利率/净利同比/营收同比高与负债率低等权合成",
    "tags": ["VibeQuant", "质量成长", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=271),
    "params": [
        {"id": "max_price", "label": "最高股价(元)", "type": "float", "default": 30.0, "min": 5.0, "max": 200.0, "step": 5.0},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 15, "min": 1, "max": 100, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 35, "min": 1, "max": 100, "step": 1},
        {"id": "rebalance_mode", "label": "调仓周期", "type": "select", "options": ["monthly", "weekly", "daily", "every_n"], "default": "monthly"},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "牛市进攻",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 30.1,
        "annual_return_pct": 4.7,
        "max_drawdown_pct": -41.1,
        "sharpe": 0.33,
        "win_rate_pct": 45.49,
        "n_trades": 233,
        "active_years": 6,
        "regime_rank": 12,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq41_entry"]
EXIT_SIGNALS = ["signal_vq41_exit"]
STOP_LOSS = -0.15
TAKE_PROFIT = 0.30


class VQSevenFactorQualityStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({
            "close", "volume", "raw_close", "pb_latest",
            "roe_latest", "roa_ttm", "ocf_assets_ttm", "gross_margin_latest",
            "net_income_yoy_latest", "revenue_yoy_latest", "debt_ratio_latest",
        })

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 65

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        raw_close = raw_close_matrix(market)
        roe = safe_feature(market, "roe_latest")
        pb = safe_feature(market, "pb_latest")
        eligible = (
            base_universe_mask(market)
            & np.isfinite(raw_close)
            & (raw_close < float(params.get("max_price", 30.0)))
            & np.isfinite(roe)
            & (roe > 0.0)
            & np.isfinite(pb)
            & (pb > 0.0)
        )
        terms = [
            (roe, 1),
            (safe_feature(market, "roa_ttm"), 1),
            (safe_feature(market, "ocf_assets_ttm"), 1),
            (safe_feature(market, "gross_margin_latest"), 1),
            (safe_feature(market, "net_income_yoy_latest"), 1),
            (safe_feature(market, "revenue_yoy_latest"), 1),
            (safe_feature(market, "debt_ratio_latest"), -1),
            (safe_feature(market, "vol_60d"), -1),
            (pb, -1),
        ]
        score = equal_weight_rank_score(eligible, terms)
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 15)),
            keep_n=int(params.get("keep_n", 35)),
            rebalance_mode=str(params.get("rebalance_mode", "monthly")),
            entry_signal_id="signal_vq41_entry",
            exit_signal_id="signal_vq41_exit",
        )


MATRIX_STRATEGY = VQSevenFactorQualityStrategy()
