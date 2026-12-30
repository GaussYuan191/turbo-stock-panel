"""Tests for the Overfit Lab L2 extension (synthetic markets, matrix slicing, API)."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import numpy as np
import polars as pl
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.overfit_lab import engine as lab_engine
from app.custom.overfit_lab import router as lab_router


def test_generate_synthetic_random_panel_zero_drift_and_limits():
    p1 = lab_engine._generate_synthetic_random_panel(n_days=120, n_stocks=30, seed=7)
    p2 = lab_engine._generate_synthetic_random_panel(n_days=120, n_stocks=30, seed=7)
    assert p1.equals(p2)
    assert p1.height == 120 * 30
    assert {"ma5", "ma20", "vol_ratio_5d", "rsi14", "macd_dif", "boll_upper"}.issubset(set(p1.columns))

    chg = p1["change_pct"].to_numpy()
    assert float(np.max(np.abs(chg))) <= 0.10
    # 对偶路径成对抵消漂移，严格因果且无事后去均值前视
    p_anti = lab_engine._generate_synthetic_random_panel(n_days=120, n_stocks=30, seed=7, antithetic=True)
    assert float(np.max(np.abs(p_anti["change_pct"].to_numpy()))) <= 0.10
    paired_mean = 0.5 * (float(np.mean(chg)) + float(np.mean(p_anti["change_pct"].to_numpy())))
    assert abs(paired_mean) < 0.002


def test_equal_weight_benchmark_and_param_neighbors():
    from app.backtest.matrix import (
        build_market_data_matrix,
        build_market_matrix_from_signals,
        make_signal_matrix,
    )

    panel = lab_engine._generate_synthetic_random_panel(n_days=100, n_stocks=15, seed=19)
    market = build_market_data_matrix(panel, field_columns={"signal_limit_up", "signal_limit_down"})
    sig = make_signal_matrix(
        market.shape,
        entry=np.zeros(market.shape, dtype=np.uint8),
        exit=np.zeros(market.shape, dtype=np.uint8),
    )
    mm = build_market_matrix_from_signals(market, sig, entry_delay_bars=1, exit_delay_bars=1)
    bench = lab_engine._compute_equal_weight_benchmark(mm)
    assert bench["bars"] == 100
    assert bench["regime"] in ("bull", "bear", "range")
    assert bench["is_short_sample"] is True
    assert len(bench["labels"]) == 100

    fake_strat = SimpleNamespace(
        meta={
            "params": [
                {"id": "win", "label": "窗口", "type": "int", "default": 20, "min": 5, "max": 60, "step": 1},
                {"id": "thr", "label": "阈值", "type": "float", "default": 1.5, "min": 0.5, "max": 3.0, "step": 0.1},
                {"id": "flag", "label": "开关", "type": "bool", "default": True},
            ]
        }
    )
    neighbors = lab_engine._build_param_perturbation_neighbors(
        fake_strat, {"win": 20, "thr": 1.5, "flag": True}, max_neighbors=4
    )
    assert len(neighbors) == 4
    assert all(p["win"] != 20 or p["thr"] != 1.5 for _, p in neighbors)


def test_verdict_distinguishes_bear_alpha_from_overfit():
    common = dict(
        random_placebo={"p_value_sharpe": 0.02, "z_score_sharpe": 2.3},
        synthetic={"status": "ok", "n_ok": 20, "mean_sharpe": -0.2, "leak_suspect": False},
        concentration={"total_pnl": 50_000, "pnl_ex_top3_trades": 30_000, "top3_symbols_share": 0.25},
        basis_audit={"qfq_vs_hfq_sharpe_diff": 0.05},
        dsr_ledger={"dsr": {"dsr_probability": 0.72, "n_trials": 2}},
    )
    # 熊市跑赢大盘 +22% 的策略不应被错杀为高危过拟合
    v_bear_alpha = lab_engine._compute_verdict(
        baselines={
            "fill_sharpe_decay_pct": 0.10,
            "slippage_sharpe_decay_pct": 0.10,
            "open_t1": {"sharpe": 0.05, "total_return": 0.01, "excess_return": 0.22, "info_ratio": 0.90, "ir_dsr": 0.85},
            "open_high_slip": {"sharpe": -0.05, "total_return": -0.01, "excess_return": 0.20, "info_ratio": 0.82},
        },
        market_context={"regime": "bear", "bars": 238},
        temporal_oos={
            "status": "ok",
            "is_window": {"sharpe": 1.1},
            "oos_window": {"sharpe": 0.05, "total_return": 0.01, "benchmark_return": -0.20, "excess_return": 0.21, "info_ratio": 0.88},
            "sharpe_retention": 0.05,
            "fold_beat_benchmark_ratio": 0.75,
        },
        param_robustness={"status": "ok", "plateau_survival_ratio": 0.80, "cscv": {"pbo": 0.15}},
        random_windows={"n_trials": 40, "positive_ratio": 0.50, "beat_benchmark_ratio": 0.80, "excess_return_quantiles": {"p50": 0.06}, "sharpe_quantiles": {"p50": 0.1}},
        random_universes={"n_trials": 40, "positive_ratio": 0.45, "beat_benchmark_ratio": 0.85, "excess_return_quantiles": {"p50": 0.15}, "return_cv": 0.5},
        **common,
    )
    assert v_bear_alpha["status"] in ("passed", "watch")
    assert v_bear_alpha["score"] >= 80

    # 真正跑输大盘 + 参数孤峰的策略必须判为高危过拟合
    v_overfit = lab_engine._compute_verdict(
        baselines={
            "fill_sharpe_decay_pct": 0.65,
            "slippage_sharpe_decay_pct": 0.55,
            "open_t1": {"sharpe": -0.5, "total_return": -0.28, "excess_return": -0.07, "info_ratio": -0.4, "ir_dsr": 0.2},
            "open_high_slip": {"sharpe": -0.8, "total_return": -0.35, "excess_return": -0.14, "info_ratio": -0.6},
        },
        market_context={"regime": "bear", "bars": 238},
        temporal_oos={
            "status": "ok",
            "is_window": {"sharpe": 1.4},
            "oos_window": {"sharpe": -0.6, "total_return": -0.22, "benchmark_return": -0.15, "excess_return": -0.07, "info_ratio": -0.4},
            "sharpe_retention": -0.4,
            "fold_beat_benchmark_ratio": 0.25,
        },
        param_robustness={"status": "ok", "plateau_survival_ratio": 0.20, "cscv": {"pbo": 0.72}},
        random_windows={"n_trials": 40, "positive_ratio": 0.20, "beat_benchmark_ratio": 0.30, "excess_return_quantiles": {"p50": -0.05}, "sharpe_quantiles": {"p50": -0.6}},
        random_universes={"n_trials": 40, "positive_ratio": 0.15, "beat_benchmark_ratio": 0.30, "excess_return_quantiles": {"p50": -0.08}, "return_cv": 1.2},
        **common,
    )
    assert v_overfit["status"] == "high_risk"
    assert v_overfit["score"] < 50


def test_slice_market_matrix_time_and_symbols():
    from app.backtest.matrix import (
        build_market_data_matrix,
        build_market_matrix_from_signals,
        make_signal_matrix,
    )

    panel = lab_engine._generate_synthetic_random_panel(n_days=80, n_stocks=12, seed=11)
    market = build_market_data_matrix(
        panel,
        field_columns={"signal_limit_up", "signal_limit_down"},
    )
    sig = make_signal_matrix(
        market.shape,
        entry=np.zeros(market.shape, dtype=np.uint8),
        exit=np.zeros(market.shape, dtype=np.uint8),
    )
    mm = build_market_matrix_from_signals(market, sig, entry_delay_bars=1, exit_delay_bars=1)

    t_sliced = lab_engine._slice_market_matrix_time(mm, 10, 50)
    assert t_sliced.close.shape == (40, 12)
    assert len(t_sliced.timestamp_labels) == 40

    s_sliced = lab_engine._slice_market_matrix_symbols(mm, np.array([0, 3, 5, 9]))
    assert s_sliced.close.shape == (80, 4)
    assert len(s_sliced.symbols) == 4


def test_concentration_audit_and_yearly_breakdown():
    trades = [
        {"symbol": "600001.SH", "name": "甲", "pnl_amount": 50_000, "exit_date": "2024-05-01"},
        {"symbol": "600001.SH", "name": "甲", "pnl_amount": 20_000, "exit_date": "2024-06-01"},
        {"symbol": "600002.SZ", "name": "乙", "pnl_amount": 10_000, "exit_date": "2025-02-01"},
        {"symbol": "600003.SZ", "name": "丙", "pnl_amount": -5_000, "exit_date": "2025-04-01"},
        {"symbol": "600004.SZ", "name": "丁", "pnl_amount": 5_000, "exit_date": "2025-08-01"},
    ]
    eq = [
        {"date": "2024-01-02", "value": 1_000_000},
        {"date": "2024-06-01", "value": 1_070_000},
        {"date": "2024-12-30", "value": 1_070_000},
        {"date": "2025-02-01", "value": 1_080_000},
        {"date": "2025-04-01", "value": 1_075_000},
        {"date": "2025-08-01", "value": 1_080_000},
    ]
    c = lab_engine._compute_concentration(trades, eq, 1_000_000)
    assert c["total_pnl"] == 80_000
    assert c["top3_symbols"][0]["symbol"] == "600001.SH"
    assert len(c["yearly_breakdown"]) == 2
    assert c["yearly_breakdown"][0]["year"] == "2024"


def test_overfit_lab_api_strategies_ledger_and_report(tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    lab_engine.save_latest_report(
        tmp_path,
        "custom_demo",
        {
            "run_id": "r1",
            "ts": 123456,
            "strategy_id": "custom_demo",
            "config": {"start": "2024-01-01", "end": "2025-01-01"},
            "verdict": {"score": 82, "status": "passed"},
        },
    )

    app = FastAPI()
    app.include_router(lab_router)
    app.state.strategy_engine = SimpleNamespace(
        list_strategies=lambda: [
            {"id": "builtin_a", "name": "内置A", "source": "builtin", "execution_backend": "matrix_native", "timeframes": ["1d"]},
            {"id": "custom_demo", "name": "自定义示例", "source": "custom", "execution_backend": "polars_expr", "timeframes": ["1d"]},
            {"id": "min_only", "name": "分钟策略", "source": "custom", "execution_backend": "minute_filter", "timeframes": ["1m"]},
        ]
    )
    client = TestClient(app)

    resp = client.get("/api/custom/overfit-lab/strategies")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert [it["id"] for it in items] == ["custom_demo", "builtin_a"]
    assert items[0]["last_report"]["score"] == 82

    rep = client.get("/api/custom/overfit-lab/reports/custom_demo")
    assert rep.status_code == 200
    assert rep.json()["verdict"]["status"] == "passed"
    assert client.get("/api/custom/overfit-lab/reports/missing").status_code == 404

    led = client.get("/api/custom/overfit-lab/ledger?strategy_id=custom_demo")
    assert led.status_code == 200
    assert led.json()["total_runs"] == 0

    del_resp = client.delete("/api/custom/overfit-lab/ledger/custom_demo")
    assert del_resp.status_code == 200
    assert del_resp.json()["ok"] is True


def test_run_synthetic_single_polars_expr():
    from tivelo_backtest.legacy.simulator import LegacySimulator, MatcherConfig

    panel = lab_engine._generate_synthetic_random_panel(n_days=90, n_stocks=20, seed=5)
    fake_strategy = SimpleNamespace(
        id="demo_polars",
        execution_backend="polars_expr",
        meta={"id": "demo_polars", "scoring": {}},
        basic_filter={},
        filter_fn=lambda df, params: pl.col("close") > pl.col("ma20"),
    )
    fake_se = SimpleNamespace(resolve_params=lambda s, p: {})
    mcfg = MatcherConfig(
        entry_fill="open_t+1",
        exit_fill="open_t+1",
        matching="open_t+1",
        max_positions=5,
        commission_pct=0.0002,
        stamp_tax_pct=0.001,
        slippage_bps=5.0,
    )
    st = lab_engine._run_synthetic_single(
        fake_strategy, fake_se, {}, panel, mcfg, LegacySimulator()
    )
    assert "total_return" in st
    assert "n_trades" in st
    assert st["n_trades"] >= 0
    assert date(2022, 1, 3) <= panel["date"].min()


def test_omitted_checks_cannot_turn_one_pass_into_a_certificate():
    args = dict(baselines={}, market_context={}, temporal_oos={}, param_robustness={},
                random_windows={}, random_universes={}, concentration={}, basis_audit={}, dsr_ledger={},
                random_placebo={}, synthetic={"status": "ok", "n_ok": 20, "mean_sharpe": -0.2})
    verdict = lab_engine._compute_verdict(**args)
    assert verdict["status"] == "insufficient"
    assert verdict["evidence_coverage"] == {"completed": 1, "total": 8}
    assert "证据不足" in verdict["summary"]


def test_daily_excess_returns_exclude_calendar_gaps():
    labels = ["2025-01-06", "2025-01-07", "2025-01-08", "2025-01-09"]
    eq = [{"date": k, "value": v} for k, v in zip((labels[0], labels[2], labels[3]), (100, 150, 165))]
    strat, bench = lab_engine._curve_daily_returns_aligned(eq, labels, np.array([0., .2, .25, .10]))
    np.testing.assert_allclose(strat, [.1])
    np.testing.assert_allclose(bench, [.1])


def test_equal_weight_index_keeps_suspended_sleeve_and_large_valid_return():
    # Day 1 owns 50% each. Day 2 B is suspended: book stays at last close.
    # Day 3 B reopens at 60% of previous close: that loss must hit the benchmark.
    mm = SimpleNamespace(close=np.array([[10., 10.], [10., np.nan], [10., 6.]]),
                         tradable=np.array([[1, 1], [1, 0], [1, 1]], dtype=bool),
                         timestamp_labels=["2025-01-06", "2025-01-07", "2025-01-08"])
    bench = lab_engine._compute_equal_weight_benchmark(mm)
    np.testing.assert_allclose(bench["daily_returns"], [0., 0., -.2])
    assert lab_engine._sub_universe_bench_return(mm) == -.2
    assert lab_engine._slice_bench_return(np.array([1., 1.3, 1.43]), 1, 3) == .1


def test_formal_holdout_cannot_substitute_automatic_split():
    n = 150
    panel = lab_engine._generate_synthetic_random_panel(n_days=n, n_stocks=4, seed=2)
    from app.backtest.matrix import build_market_data_matrix, build_market_matrix_from_signals, make_signal_matrix
    m = build_market_data_matrix(panel, field_columns={"signal_limit_up", "signal_limit_down"})
    mm = build_market_matrix_from_signals(m, make_signal_matrix(m.shape, entry=np.zeros(m.shape, np.uint8),
        exit=np.zeros(m.shape, np.uint8)), entry_delay_bars=1, exit_delay_bars=1)
    result = lab_engine._compute_temporal_oos(mm, None, None, lab_engine._compute_equal_weight_benchmark(mm),
        purge_bars=5, holdout_cutoff=date.fromisoformat(mm.timestamp_labels[-3][:10]),
        holdout_mode="evaluate_holdout", rng=np.random.default_rng(1))
    assert result["status"] == "skipped" and result["split_type"] == "insufficient"
    assert result["oos_window"] is None


def test_old_cached_report_cannot_certify_new_signal_code(tmp_path):
    import json
    p = lab_engine._reports_dir(tmp_path) / "old.json"
    p.parent.mkdir(parents=True)
    original = json.dumps({"strategy_id": "old", "verdict": {"status": "passed", "score": 99}})
    p.write_text(original)
    stored = lab_engine.load_latest_report(tmp_path, "old")["verdict"]
    assert stored["historical_score"] == 99 and stored["status"] == "insufficient" and stored["score"] is None
    assert lab_engine.list_report_summaries(tmp_path)["old"]["score"] is None
    assert p.read_text() == original


def test_regime_label_does_not_use_the_return_credited_to_it():
    dates = [str(np.datetime64("2024-01-01") + np.timedelta64(i, "D")) for i in range(65)]
    eq = np.ones(65)
    eq[61:] = 2
    bench = {"equity": eq, "labels": dates, "daily_returns": np.r_[0, np.diff(eq)/eq[:-1]]}
    curve = [{"date": d, "value": v} for d, v in zip(dates, eq)]
    by = {r["regime"]: r for r in lab_engine._prior_regime_attribution(curve, bench)["rows"]}
    assert by["range"]["days"] == 1  # the shock was not bullish *before* its open
    assert by["bull"]["days"] == 3 and by["bull"]["mean_daily_excess"] == 0.0
    assert by["bear"]["days"] == 0 and by["bear"]["mean_daily_excess"] is None


def test_cscv_requires_ordered_dates_and_all_valuations():
    from datetime import timedelta
    days = [str(date(2025, 1, 1) + timedelta(days=d)) for d in range(12)]
    a = [{"date": d, "value": 100 + i} for i, d in enumerate(days)]
    assert lab_engine._cscv_candidate_returns(a)[0] == tuple(days)
    assert lab_engine._cscv_candidate_returns([*a[:-1], a[0]]) is None
    assert lab_engine._cscv_candidate_returns([*a[:-1], {"date": days[-1], "value": None}]) is None


def test_verdict_includes_orthogonality_as_ninth_check_when_provided():
    base_kwargs = dict(
        baselines={
            "fill_sharpe_decay_pct": 0.1,
            "slippage_sharpe_decay_pct": 0.1,
            "open_t1": {"sharpe": 1.0, "total_return": 0.3, "excess_return": 0.2, "info_ratio": 1.0, "ir_dsr": 0.9},
            "open_high_slip": {"sharpe": 0.9, "total_return": 0.25, "excess_return": 0.15, "info_ratio": 0.9},
        },
        market_context={"regime": "bull", "bars": 500},
        temporal_oos={
            "status": "ok",
            "is_window": {"sharpe": 1.0},
            "oos_window": {"sharpe": 0.8, "total_return": 0.2, "benchmark_return": 0.1, "excess_return": 0.1, "info_ratio": 0.8},
            "sharpe_retention": 0.8,
            "fold_beat_benchmark_ratio": 0.8,
        },
        param_robustness={"status": "ok", "plateau_survival_ratio": 0.85, "cscv": {"pbo": 0.10}},
        random_windows={"n_trials": 40, "positive_ratio": 0.8, "beat_benchmark_ratio": 0.7, "excess_return_quantiles": {"p50": 0.05}, "sharpe_quantiles": {"p50": 0.8}},
        random_universes={"n_trials": 40, "positive_ratio": 0.8, "beat_benchmark_ratio": 0.7, "excess_return_quantiles": {"p50": 0.05}, "return_cv": 0.4},
        random_placebo={"p_value_sharpe": 0.01, "z_score_sharpe": 2.5},
        synthetic={"status": "ok", "n_ok": 20, "mean_sharpe": 0.0, "leak_suspect": False},
        concentration={"total_pnl": 100_000, "pnl_ex_top3_trades": 60_000, "top3_symbols_share": 0.2},
        basis_audit={"qfq_vs_hfq_sharpe_diff": 0.05},
        dsr_ledger={"dsr": {"dsr_probability": 0.92, "n_trials": 4}},
    )

    v8 = lab_engine._compute_verdict(**base_kwargs)
    assert len(v8["checks"]) == 8

    v_pass = lab_engine._compute_verdict(
        **base_kwargs,
        orthogonality={"status": "ok", "verdict": "orthogonal", "max_corr": 0.32, "pool_r_squared": 0.15, "most_similar_strategy_name": "A"},
    )
    assert len(v_pass["checks"]) == 9
    assert v_pass["checks"][-1]["id"] == "orthogonality"
    assert v_pass["checks"][-1]["status"] == "pass"

    v_warn = lab_engine._compute_verdict(
        **base_kwargs,
        orthogonality={"status": "ok", "verdict": "moderate_overlap", "max_corr": 0.72, "pool_r_squared": 0.55, "pool_residual_sharpe": 0.6, "pool_alpha_tstat": 2.2, "most_similar_strategy_name": "B"},
    )
    assert v_warn["checks"][-1]["status"] == "warn"

    v_fail = lab_engine._compute_verdict(
        **base_kwargs,
        orthogonality={"status": "ok", "verdict": "redundant", "max_corr": 0.91, "pool_r_squared": 0.85, "most_similar_strategy_name": "C"},
    )
    assert v_fail["checks"][-1]["status"] == "fail"


def test_synthetic_random_market_supports_market_cap_and_swing_scoring():
    from app.backtest.matrix import make_signal_matrix, matrix_feature
    from tivelo_backtest.legacy.simulator import LegacySimulator, MatcherConfig

    panel = lab_engine._generate_synthetic_random_panel(n_days=160, n_stocks=40, seed=42)
    assert {"float_shares", "total_shares", "raw_close", "listing_date"}.issubset(set(panel.columns))

    class _AboveMa20:
        def required_fields(self):
            return frozenset({"close", "volume"})

        def required_warmup_bars(self, params):
            return 20

        def compute_signals(self, market, params):
            ma20 = matrix_feature(market, "ma20")
            entry = np.isfinite(ma20) & (market.close > ma20)
            exit_ = np.isfinite(ma20) & (market.close < ma20)
            return make_signal_matrix(
                market.shape,
                entry=entry.astype(np.uint8),
                exit=exit_.astype(np.uint8),
            )

    fake_strat = SimpleNamespace(
        id="synthetic_probe",
        execution_backend="matrix_native",
        matrix_strategy=_AboveMa20(),
        basic_filter={
            "price_min": 2,
            "market_cap_min": 1e9,
            "exclude_st": True,
            "exclude_new_days": 60,
            "boards": ["沪主板", "深主板"],
        },
        meta={
            "scoring": {"log_float_mv": 0.5, "turnover_rate": 0.5},
            "scoring_directions": {"log_float_mv": "low", "turnover_rate": "low"},
            "order_by": "score",
            "descending": True,
        },
    )
    fake_engine = SimpleNamespace(resolve_params=lambda strat, params: {})
    matcher = MatcherConfig(
        initial_capital=200_000.0,
        max_positions=10,
        commission_pct=0.0002,
        stamp_tax_pct=0.001,
        slippage_bps=5.0,
        entry_fill="open_t+1",
        exit_fill="open_t+1",
        matching="open_t+1",
    )
    res = lab_engine._run_synthetic_single(
        fake_strat, fake_engine, {}, panel, matcher, LegacySimulator()
    )
    assert res["n_trades"] > 0
    assert res["total_return"] is not None
