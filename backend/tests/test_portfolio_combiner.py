"""Unit tests for T09 multi-strategy portfolio backtest combiner."""
from __future__ import annotations

import math
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import backtest as backtest_api
from app.backtest.portfolio_combiner import combine_strategy_results


def _make_curve(start: date, values: list[float], exposures: list[float] | None = None) -> list[dict]:
    out = []
    for i, val in enumerate(values):
        row = {"date": (start + timedelta(days=i)).isoformat(), "value": val}
        if exposures is not None:
            row["exposure"] = exposures[i]
        out.append(row)
    return out


def test_equal_weights_and_correlation_identical_vs_opposite():
    d0 = date(2026, 1, 2)
    # 10 days of alternating gains and losses
    rets_a = [0.02, -0.01, 0.015, -0.012, 0.025, -0.018, 0.01, -0.008, 0.022, -0.015]
    vals_a = [100.0]
    vals_b = [100.0]
    for r in rets_a:
        vals_a.append(vals_a[-1] * (1 + r))
        vals_b.append(vals_b[-1] * (1 - r))  # exact opposite -> corr == -1.0

    result = combine_strategy_results(
        [
            {"strategy_id": "s1", "strategy_name": "策略A", "equity_curve": _make_curve(d0, vals_a, [0.8] * len(vals_a)), "stats": {"n_trades": 5}},
            {"strategy_id": "s2", "strategy_name": "策略B", "equity_curve": _make_curve(d0, vals_b, [0.6] * len(vals_b)), "stats": {"n_trades": 7}},
        ],
        allocation_mode="equal",
        initial_capital=1_000_000.0,
    )

    assert len(result["members"]) == 2
    assert math.isclose(result["members"][0]["weight"], 0.5, rel_tol=1e-6)
    assert math.isclose(result["members"][1]["weight"], 0.5, rel_tol=1e-6)
    # Opposite daily returns cancel out -> flat portfolio NAV & zero drawdown
    assert math.isclose(result["portfolio_curve"][-1]["value"], 1_000_000.0, rel_tol=1e-3)
    assert result["stats"]["max_drawdown"] == 0.0
    # Drawdown improvement is positive (portfolio 0.0 - avg single negative dd)
    assert result["improvement"]["drawdown_improvement"] > 0
    assert math.isclose(result["stats"]["peak_exposure"], 0.7, rel_tol=1e-4)

    corr = result["correlation"]["matrix"]
    assert corr[0][0] == 1.0
    assert corr[1][1] == 1.0
    assert corr[0][1] == -1.0
    assert corr[1][0] == -1.0
    assert len(result["correlation"]["high_corr_pairs"]) == 1
    assert result["correlation"]["high_corr_pairs"][0]["correlation"] == -1.0


def test_fixed_weights_normalization_and_validation():
    d0 = date(2026, 2, 1)
    c1 = _make_curve(d0, [100, 102, 101, 104, 103, 106, 108])
    c2 = _make_curve(d0, [100, 101, 102, 103, 104, 105, 106])
    members = [
        {"strategy_id": "a", "strategy_name": "A", "equity_curve": c1, "stats": {}},
        {"strategy_id": "b", "strategy_name": "B", "equity_curve": c2, "stats": {}},
    ]

    res = combine_strategy_results(
        members,
        allocation_mode="fixed",
        weights={"a": 3.0, "b": 1.0},
        initial_capital=500_000.0,
    )
    assert math.isclose(res["members"][0]["weight"], 0.75, rel_tol=1e-6)
    assert math.isclose(res["members"][1]["weight"], 0.25, rel_tol=1e-6)

    with pytest.raises(ValueError, match="权重"):
        combine_strategy_results(members, allocation_mode="fixed", weights={"a": 1.0})

    with pytest.raises(ValueError, match="权重"):
        combine_strategy_results(members, allocation_mode="fixed", weights={"a": 1.0, "b": 0.0})


def test_risk_parity_favors_lower_volatility_and_handles_zero_vol():
    d0 = date(2026, 3, 1)
    low_vol = [100, 100.5, 100.2, 100.7, 100.4, 100.9, 100.6, 101.0]
    high_vol = [100, 106, 98, 108, 95, 109, 96, 105]
    flat = [100, 100, 100, 100, 100, 100, 100, 100]

    res = combine_strategy_results(
        [
            {"strategy_id": "low", "strategy_name": "低波", "equity_curve": _make_curve(d0, low_vol), "stats": {}},
            {"strategy_id": "high", "strategy_name": "高波", "equity_curve": _make_curve(d0, high_vol), "stats": {}},
        ],
        allocation_mode="risk_parity",
    )
    w_low = next(m["weight"] for m in res["members"] if m["strategy_id"] == "low")
    w_high = next(m["weight"] for m in res["members"] if m["strategy_id"] == "high")
    assert w_low > w_high
    assert math.isclose(w_low + w_high, 1.0, rel_tol=1e-6)

    # Zero-variance member should not raise ZeroDivisionError
    res_flat = combine_strategy_results(
        [
            {"strategy_id": "f1", "strategy_name": "平1", "equity_curve": _make_curve(d0, flat), "stats": {}},
            {"strategy_id": "f2", "strategy_name": "平2", "equity_curve": _make_curve(d0, low_vol), "stats": {}},
        ],
        allocation_mode="risk_parity",
    )
    assert math.isclose(sum(m["weight"] for m in res_flat["members"]), 1.0, rel_tol=1e-6)


def test_insufficient_overlap_returns_none_correlation():
    d1 = date(2026, 4, 1)
    d2 = date(2026, 5, 1)
    res = combine_strategy_results(
        [
            {"strategy_id": "s1", "strategy_name": "S1", "equity_curve": _make_curve(d1, [100, 101, 102]), "stats": {}},
            {"strategy_id": "s2", "strategy_name": "S2", "equity_curve": _make_curve(d2, [100, 99, 101]), "stats": {}},
        ],
        allocation_mode="equal",
    )
    assert res["correlation"]["matrix"][0][1] is None
    assert res["correlation"]["pair_counts"][0][1] == 0


def test_portfolio_api_rejects_fewer_than_two_strategies():
    app = FastAPI()
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir="."), latest_enriched_date=lambda _: date(2026, 12, 25))
    app.state.strategy_engine = SimpleNamespace()
    app.include_router(backtest_api.router)
    client = TestClient(app)
    resp = client.post("/api/backtest/portfolio/run", json={"strategy_ids": ["only_one"]})
    assert resp.status_code == 400
    assert "2 个策略" in resp.json()["detail"]


def test_stocks_trades_overlap_and_diversification_aggregation():
    d0 = date(2026, 1, 2)
    vals_a = [100, 102, 101, 103, 105, 104, 106, 108]
    vals_b = [100, 102.1, 101.2, 103.1, 105.2, 104.1, 106.3, 108.1]  # high corr with A

    trades_a = [
        {"symbol": "600519.SH", "name": "贵州茅台", "entry_date": "2026-01-02", "exit_date": "2026-01-06", "entry_price": 1500, "exit_price": 1560, "pnl_pct": 0.04, "pnl_amount": 6000, "duration": 4, "exit_reason": "take_profit"},
        {"symbol": "000858.SZ", "name": "五粮液", "entry_date": "2026-01-03", "exit_date": "2026-01-08", "entry_price": 140, "exit_price": 133, "pnl_pct": -0.05, "pnl_amount": -2000, "duration": 5, "exit_reason": "stop_loss"},
    ]
    trades_b = [
        {"symbol": "600519.SH", "name": "贵州茅台", "entry_date": "2026-01-03", "exit_date": "2026-01-07", "entry_price": 1510, "exit_price": 1540, "pnl_pct": 0.02, "pnl_amount": 3000, "duration": 4, "exit_reason": "end_of_period"},
    ]

    res = combine_strategy_results(
        [
            {"strategy_id": "s1", "strategy_name": "策略A", "equity_curve": _make_curve(d0, vals_a), "stats": {}, "trades": trades_a},
            {"strategy_id": "s2", "strategy_name": "策略B", "equity_curve": _make_curve(d0, vals_b), "stats": {}, "trades": trades_b},
        ],
        allocation_mode="equal",
    )

    assert res["total_stocks_count"] == 2
    assert res["overlap_stocks_count"] == 1
    assert res["total_trades_count"] == 3
    assert res["diversification"]["level"] == "high_overlap"
    assert "相关性偏高" in res["diversification"]["advice"]

    top_stock = res["stocks"][0]
    assert top_stock["symbol"] == "600519.SH"
    assert top_stock["strategy_count"] == 2
    assert top_stock["holding"] is True
    # Equal weights (0.5 each): 6000*0.5 + 3000*0.5 = 4500
    assert math.isclose(top_stock["weighted_pnl_amount"], 4500.0, rel_tol=1e-6)
    assert res["members"][0]["win_rate"] == 0.5
    assert res["members"][0]["n_trades"] == 2
