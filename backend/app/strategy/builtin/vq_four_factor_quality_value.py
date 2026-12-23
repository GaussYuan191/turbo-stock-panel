"""VQ35 规模估值盈利低波四因子 — 流通市值低 + PB低 + ROE高 + 20日低波。"""
import numpy as np
from _rank_rotation import (
    MAIN_GEM_BOARDS,
    base_universe_mask,
    build_rotation_signal_matrix,
    equal_weight_rank_score,
    float_cap_yi,
    safe_feature,
    vq_basic_filter,
)

from app.backtest.matrix import MarketDataMatrix, SignalMatrix

META = {
    "id": "vq_four_factor_quality_value",
    "name": "规模估值盈利低波四因子",
    "description": "主板与创业板, 流通市值>=20亿且20日均换手>=0.5%, 按规模/PB/ROE/20日波动率等权合成",
    "tags": ["VibeQuant", "多因子组合", "PIT财务"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=MAIN_GEM_BOARDS, exclude_new_days=165),
    "params": [
        {"id": "min_float_cap_yi", "label": "最小流通市值(亿)", "type": "float", "default": 20.0, "min": 0.0, "max": 500.0, "step": 5.0},
        {"id": "min_turn_20d", "label": "20日均换手率下限(%)", "type": "float", "default": 0.5, "min": 0.0, "max": 10.0, "step": 0.1},
        {"id": "top_n", "label": "持仓数量", "type": "int", "default": 20, "min": 1, "max": 100, "step": 1},
        {"id": "keep_n", "label": "保留名次阈值", "type": "int", "default": 20, "min": 1, "max": 100, "step": 1},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "backtest_regime_states": ["strong", "lean_strong"],
    "regime_label": "牛市进攻",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 123.52,
        "annual_return_pct": 15.06,
        "max_drawdown_pct": -20.52,
        "sharpe": 0.76,
        "win_rate_pct": 52.39,
        "n_trades": 523,
        "active_years": 6,
        "regime_rank": 4,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_vq35_entry"]
EXIT_SIGNALS = ["signal_vq35_exit"]
STOP_LOSS = -0.1
TAKE_PROFIT = 0.25


class VQFourFactorQualityValueStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({
            "close", "volume", "raw_close", "float_shares", "turnover_rate",
            "pb_latest", "roe_latest",
        })

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 25

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        fcap = float_cap_yi(market)
        turn20 = safe_feature(market, "turnover_mean_20d")
        pb = safe_feature(market, "pb_latest")
        roe = safe_feature(market, "roe_latest")
        vol20 = safe_feature(market, "annual_vol_20d")
        eligible = (
            base_universe_mask(market, boards=MAIN_GEM_BOARDS)
            & np.isfinite(fcap)
            & (fcap >= float(params.get("min_float_cap_yi", 20.0)))
            & np.isfinite(turn20)
            & (turn20 >= float(params.get("min_turn_20d", 0.5)))
            & np.isfinite(pb)
            & (pb > 0.0)
            & np.isfinite(roe)
            & (roe > 0.0)
        )
        score = equal_weight_rank_score(
            eligible,
            [(fcap, -1), (pb, -1), (roe, 1), (vol20, -1)],
        )
        return build_rotation_signal_matrix(
            market,
            eligible,
            score,
            top_n=int(params.get("top_n", 20)),
            keep_n=int(params.get("keep_n", 20)),
            rebalance_mode="monthly",
            entry_signal_id="signal_vq35_entry",
            exit_signal_id="signal_vq35_exit",
        )


MATRIX_STRATEGY = VQFourFactorQualityValueStrategy()
