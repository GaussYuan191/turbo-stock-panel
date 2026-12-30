from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from app.backtest.orthogonality import (
    compute_pairwise_orthogonality,
    compute_pool_orthogonality,
    equity_curve_to_daily_returns,
    extract_traded_symbols,
)


def _dates(n: int) -> list[str]:
    base = date(2025, 1, 1)
    return [(base + timedelta(days=i)).isoformat() for i in range(n)]


def test_identical_series_is_flagged_redundant():
    ds = _dates(120)
    rng = np.random.default_rng(42)
    rets = rng.normal(0.0005, 0.012, size=120)
    series = dict(zip(ds, rets.tolist(), strict=True))

    res = compute_pool_orthogonality(
        series,
        {"peer_same": series},
        peer_names={"peer_same": "同质策略"},
        target_symbols={"000001.SZ", "600000.SH"},
        peer_symbols_map={"peer_same": {"000001.SZ", "600000.SH"}},
    )
    assert res["status"] == "ok"
    assert res["verdict"] == "redundant"
    assert res["max_corr"] == 1.0
    assert res["pool_r_squared"] == 1.0
    assert res["max_symbol_jaccard"] == 1.0
    assert res["pool_residual_sharpe"] is None or abs(res["pool_residual_sharpe"]) < 0.05
    assert res["warnings"]


def test_uncorrelated_series_with_positive_alpha_is_orthogonal():
    ds = _dates(250)
    rng = np.random.default_rng(7)
    peer = rng.normal(0.0002, 0.01, size=250)
    target = rng.normal(0.0020, 0.008, size=250)

    res = compute_pool_orthogonality(
        dict(zip(ds, target.tolist(), strict=True)),
        {"peer_a": dict(zip(ds, peer.tolist(), strict=True))},
        peer_names={"peer_a": "无关策略"},
    )
    assert res["status"] == "ok"
    assert res["verdict"] == "orthogonal"
    assert abs(res["max_corr"]) < 0.25
    assert res["pool_residual_sharpe"] > 1.0
    assert res["pool_alpha_tstat"] > 2.0


def test_high_corr_with_strong_independent_alpha_is_moderate_overlap():
    ds = _dates(300)
    rng = np.random.default_rng(123)
    peer = rng.normal(0.0, 0.015, size=300)
    # Strong shared factor (corr > 0.85) + strong positive constant alpha with low noise
    alpha_noise = rng.normal(0.0025, 0.006, size=300)
    target = peer + alpha_noise

    res = compute_pool_orthogonality(
        dict(zip(ds, target.tolist(), strict=True)),
        {"peer_beta": dict(zip(ds, peer.tolist(), strict=True))},
    )
    assert res["status"] == "ok"
    assert res["max_corr"] >= 0.80
    assert res["verdict"] == "moderate_overlap"
    assert res["pool_residual_sharpe"] >= 0.50
    assert res["pool_alpha_tstat"] >= 2.0


def test_active_corr_differs_from_pearson_with_cash_periods_and_jaccard():
    ds = _dates(100)
    rng = np.random.default_rng(9)
    # First 60 days both in cash (0 return); last 40 days oppositely moving
    p = np.zeros(100)
    t = np.zeros(100)
    active_p = rng.normal(0.0, 0.01, size=40)
    p[60:] = active_p
    t[60:] = -0.9 * active_p + rng.normal(0.0, 0.002, size=40)

    pair = compute_pairwise_orthogonality(
        dict(zip(ds, t.tolist(), strict=True)),
        dict(zip(ds, p.tolist(), strict=True)),
        target_symbols={"A", "B", "C"},
        peer_symbols={"B", "C", "D"},
    )
    assert pair is not None
    assert pair["symbol_jaccard"] == 0.5
    assert pair["active_corr"] < -0.80
    assert pair["common_days"] == 100


def test_short_overlap_skips_gracefully_and_helpers():
    ds = _dates(10)
    curve = [{"date": d, "value": 100.0 + i} for i, d in enumerate(ds)]
    rets = equity_curve_to_daily_returns(curve)
    assert len(rets) == 9
    assert extract_traded_symbols([{"symbol": "600000.SH"}, {"symbol": ""}, {}]) == {"600000.SH"}

    pair = compute_pairwise_orthogonality(rets, rets, min_common_days=30)
    assert pair is None

    pool = compute_pool_orthogonality(rets, {"p": rets}, min_common_days=30)
    assert pool["status"] == "skipped"
    assert pool["verdict"] == "insufficient"


def test_select_peer_strategies_supports_list_strategies_dicts():
    from types import SimpleNamespace

    from app.backtest.orthogonality import _select_peer_strategies

    sdefs = {
        "target": SimpleNamespace(meta={"id": "target", "tags": ["回踩"], "asset_types": ["stock"]}, execution_backend="matrix_native", source="ai"),
        "peer_ok": SimpleNamespace(meta={"id": "peer_ok", "tags": ["回踩"], "asset_types": ["stock"]}, execution_backend="matrix_native", source="builtin"),
        "peer_draft": SimpleNamespace(meta={"id": "peer_draft", "tags": ["回踩"], "asset_types": ["stock"], "research_only": True}, execution_backend="matrix_native", source="ai"),
        "peer_comp": SimpleNamespace(meta={"id": "peer_comp", "tags": ["回踩"], "asset_types": ["stock"]}, execution_backend="composite", source="composite"),
    }

    class FakeEngine:
        def list_strategies(self):
            return [{"id": k} for k in sdefs]

        def get(self, sid):
            return sdefs[sid]

    selected = _select_peer_strategies(FakeEngine(), "target", {"回踩"}, asset_type="stock", max_peers=5)
    assert [s.meta["id"] for s in selected] == ["peer_ok"]
