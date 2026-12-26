"""Tests for cross-session experiment ledger & DSR multiple-testing correction."""
from __future__ import annotations

from app.backtest import research_ledger as rl


def test_ledger_record_dedup_and_clear(tmp_path):
    rl.record_experiment(
        tmp_path,
        strategy_id="strat_a",
        source="backtest_run",
        config={"start": "2024-01-01", "end": "2025-01-01", "p": 1},
        n_trials_added=1,
        sharpe=1.2,
        total_return=0.25,
        n_obs=250,
    )
    # 相同 config 重复运行不额外虚增 effective_trials
    rl.record_experiment(
        tmp_path,
        strategy_id="strat_a",
        source="backtest_run",
        config={"start": "2024-01-01", "end": "2025-01-01", "p": 1},
        n_trials_added=1,
        sharpe=1.2,
        total_return=0.25,
        n_obs=250,
    )
    # 不同 config 累加 effective_trials
    rl.record_experiment(
        tmp_path,
        strategy_id="strat_a",
        source="robust_opt",
        config={"start": "2024-01-01", "end": "2025-01-01", "p": 2},
        n_trials_added=12,
        sharpe=0.3,
        total_return=0.05,
        n_obs=250,
    )
    rl.record_experiment(
        tmp_path,
        strategy_id="strat_b",
        source="backtest_run",
        config={"start": "2024-01-01", "end": "2025-01-01"},
        sharpe=0.8,
        n_obs=200,
    )

    sum_a = rl.summarize_strategy_ledger(tmp_path, "strat_a")
    assert sum_a["total_runs"] == 3
    assert sum_a["distinct_configs"] == 2
    assert sum_a["effective_trials"] == 13
    assert sum_a["dsr"]["n_trials"] == 13
    assert sum_a["dsr"]["expected_max_sharpe"] > 0.0
    assert sum_a["dsr"]["dsr_probability"] is not None

    all_rows = rl.list_ledger_summaries(tmp_path)
    assert {r["strategy_id"] for r in all_rows} == {"strat_a", "strat_b"}

    deleted = rl.clear_strategy_ledger(tmp_path, "strat_a")
    assert deleted == 3
    assert rl.summarize_strategy_ledger(tmp_path, "strat_a")["total_runs"] == 0
    assert rl.summarize_strategy_ledger(tmp_path, "strat_b")["total_runs"] == 1


def test_compute_dsr_report_penalizes_more_trials():
    r_one = rl.compute_dsr_report(sharpe=1.0, n_obs=252, n_trials=1, trial_sharpes=[1.0])
    r_many = rl.compute_dsr_report(
        sharpe=1.0, n_obs=252, n_trials=100, trial_sharpes=[0.1, 0.4, 0.8, 1.0, -0.2]
    )
    assert r_one["expected_max_sharpe"] == 0.0
    # 年化 SR=1.0, T=252 => z ≈ 1.0 (理论 PSR ≈ 0.841), 而非未缩放时的 1.0
    assert 0.78 < r_one["dsr_probability"] < 0.90
    assert r_many["expected_max_sharpe"] > 0.0
    assert r_many["dsr_probability"] < 0.55
    assert r_many["dsr_probability"] < r_one["dsr_probability"]
    assert r_many["variance_source"] == "empirical"


def test_compute_dsr_report_handles_insufficient_obs():
    rep = rl.compute_dsr_report(sharpe=1.2, n_obs=3, n_trials=5)
    assert rep["dsr_probability"] is None
    assert rep["risk_level"] == "insufficient"


def test_one_trial_can_have_high_psr_but_cannot_certify_selection_risk():
    report = rl.compute_dsr_report(sharpe=8, n_obs=65, n_trials=1)
    assert report["dsr_probability"] > 0.9 and report["risk_level"] == "insufficient"


def test_replaying_one_grid_does_not_create_zero_variance_across_its_trials(tmp_path):
    for _ in range(2):
        rl.record_experiment(tmp_path, strategy_id="one_grid", source="lab", config={"p": 42},
                             n_trials_added=10, sharpe=2, n_obs=260)
    dsr = rl.summarize_strategy_ledger(tmp_path, "one_grid", current_sharpe=2)["dsr"]
    assert dsr["variance_source"] == "prior_default" and dsr["expected_max_sharpe"] > 0
