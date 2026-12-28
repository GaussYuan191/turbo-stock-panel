"""VQ29 低波高活跃二十股 — 240日低波分位 + 7日前高换手分位, z-score 综合评分。"""
import numpy as np
from _rank_rotation import (
    DEFAULT_BOARDS,
    base_universe_mask,
    build_rotation_signal_matrix,
    cross_section_percentile,
    safe_feature,
    vq_basic_filter,
    zscore_blend_score,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix

META = {
    "id": "vq_low_vol_high_activity",
    "name": "低波高活跃二十股",
    "description": "240日波动率最低40%且7日前换手率处于30%~75%分位, 按60/120日低波与低流通市值标准分合成",
    "tags": ["VibeQuant", "低波与风控", "高活跃"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=60),
    "params": [
        {"id": "vol240_pct_max", "label": "240日波动率分位上限", "type": "float", "default": 0.40, "min": 0.05, "max": 1.0, "step": 0.05},
        {"id": "turn_lag7_pct_min", "label": "7日前换手率分位下限", "type": "float", "default": 0.30, "min": 0.0, "max": 0.95, "step": 0.05},
        {"id": "turn_lag7_pct_max", "label": "7日前换手率分位上限", "type": "float", "default": 0.75, "min": 0.20, "max": 1.0, "step": 0.05},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 20, "min": 1, "max": 100, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 35, "min": 1, "max": 100, "step": 1},
        {"id": "rebalance_interval", "label": "调仓间隔(交易日)", "type": "int", "default": 20, "min": 1, "max": 60, "step": 1},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "backtest_regime_states": ["lean_weak", "range", "lean_strong"],
    "regime_label": "牛市进攻",
    "prior_validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 76.53,
        "annual_return_pct": 10.42,
        "max_drawdown_pct": -27.09,
        "sharpe": 0.66,
        "win_rate_pct": 50.23,
        "n_trades": 434,
        "active_years": 6,
        "regime_rank": 7,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq29_entry"]
EXIT_SIGNALS = ["signal_vq29_exit"]
STOP_LOSS = -0.12
TAKE_PROFIT = 0.25


class VQLowVolHighActivityStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "turnover_rate"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 250

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        base = base_universe_mask(market)
        vol240 = safe_feature(market, "vol_240d")
        turn_lag7 = safe_feature(market, "turn_lag_7d")
        vol240_pct = cross_section_percentile(vol240, base, 1)
        turn_pct = cross_section_percentile(turn_lag7, base, 1)
        eligible = (
            base
            & np.isfinite(vol240_pct)
            & (vol240_pct <= float(params.get("vol240_pct_max", 0.40)))
            & np.isfinite(turn_pct)
            & (turn_pct >= float(params.get("turn_lag7_pct_min", 0.30)))
            & (turn_pct <= float(params.get("turn_lag7_pct_max", 0.75)))
        )
        log_mv = safe_feature(market, "log_float_mv")
        vol60 = safe_feature(market, "vol_60d")
        vol120 = safe_feature(market, "vol_120d")
        score = zscore_blend_score(eligible, [(vol60, -1), (vol120, -1), (log_mv, -1)])
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 20)),
            keep_n=int(params.get("keep_n", 35)),
            rebalance_mode="every_n",
            rebalance_interval=int(params.get("rebalance_interval", 20)),
            entry_signal_id="signal_vq29_entry",
            exit_signal_id="signal_vq29_exit",
        )


MATRIX_STRATEGY = VQLowVolHighActivityStrategy()
