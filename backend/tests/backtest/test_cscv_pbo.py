"""CSCV / PBO（回测过拟合概率）与诊断模块测试。"""
from __future__ import annotations

from app.backtest.diagnostics import (
    compute_daily_return_moments,
    compute_return_concentration,
)
from app.backtest.stats_v2 import compute_cscv_pbo


def test_cscv_pbo_true_signal_zero_overfit():
    # 参数 0 在每一段都显著领先，样本内选出来的永远是样本外冠军 -> PBO = 0
    matrix = [
        [2.0, 0.5, 0.1],
        [1.8, 0.4, -0.2],
        [2.2, 0.3, 0.0],
        [1.9, 0.6, 0.2],
    ]
    res = compute_cscv_pbo(matrix)
    assert res["status"] == "ok"
    assert res["pbo"] == 0.0
    assert res["n_splits"] == 6
    assert res["risk_level"] == "low"
    assert len(res["logit_histogram"]) == 10


def test_cscv_pbo_overfit_matrix():
    # 两段极高、两段极低（镜像反相关），IS 选中的冠军在 OOS 恰好垫底 -> PBO 高
    matrix = [
        [10.0, 0.0],
        [10.0, 0.0],
        [0.0, 10.0],
        [0.0, 10.0],
    ]
    res = compute_cscv_pbo(matrix)
    assert res["status"] == "ok"
    assert res["pbo"] > 0.5
    assert res["risk_level"] == "high"


def test_cscv_pbo_constant_ties_and_insufficient():
    ties = [[1.0, 1.0, 1.0]] * 4
    res = compute_cscv_pbo(ties)
    assert res["status"] == "ok"
    assert res["pbo"] == 1.0

    small = [[1.0, 2.0]] * 3
    res_small = compute_cscv_pbo(small)
    assert res_small["status"] == "insufficient"
    assert res_small["pbo"] is None


def test_diagnostics_moments_and_concentration():
    eq = [{"date": f"2025-01-{i:02d}", "value": 100.0 + i * 1.5} for i in range(1, 21)]
    n_obs, skew, kurt = compute_daily_return_moments(eq)
    assert n_obs == 19
    assert skew is not None and kurt is not None

    trades = [
        {"symbol": "000001.SZ", "name": "平安", "pnl_amount": 80000.0, "entry_date": "2025-01-02", "exit_date": "2025-01-05"},
        {"symbol": "000002.SZ", "name": "万科", "pnl_amount": 10000.0, "entry_date": "2025-01-06", "exit_date": "2025-01-08"},
        {"symbol": "000003.SZ", "name": "国农", "pnl_amount": 5000.0, "entry_date": "2025-01-09", "exit_date": "2025-01-10"},
        {"symbol": "000004.SZ", "name": "国华", "pnl_amount": 5000.0, "entry_date": "2025-01-11", "exit_date": "2025-01-12"},
    ]
    conc = compute_return_concentration(trades, eq, 1_000_000.0)
    assert conc["total_pnl"] == 100000.0
    assert conc["pnl_ex_top3_trades"] == 5000.0
    assert conc["top3_trades_share"] == 0.95
    assert conc["best_month"] == "2025-01"
