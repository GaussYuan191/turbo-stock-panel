from __future__ import annotations

import threading
from datetime import date
from types import SimpleNamespace

import pytest

from app.api.backtest import HistoryBatchRequest, StrategyBacktestRequest
from app.backtest.history_batch import (
    HistoryBatchConfig,
    build_stock_summaries,
    compute_period_returns,
    run_history_batch,
)
from app.backtest.strategy import StrategyBacktestConfig, StrategyBacktestResult


def test_default_max_positions_is_five():
    assert StrategyBacktestConfig(
        strategy_id="demo", symbols=None, start=date(2026, 1, 1), end=date(2026, 3, 1),
    ).max_positions == 5
    assert StrategyBacktestRequest(strategy_id="demo").max_positions == 5
    assert HistoryBatchConfig(start=date(2026, 1, 1), end=date(2026, 3, 1)).max_positions == 5
    assert HistoryBatchRequest().max_positions == 5


def test_default_fill_modes_are_close_t():
    sc = StrategyBacktestConfig(
        strategy_id="demo", symbols=None, start=date(2026, 1, 1), end=date(2026, 3, 1),
    )
    assert sc.matching == "close_t"
    assert sc.entry_fill == "close_t"
    assert sc.exit_fill == "close_t"

    sr = StrategyBacktestRequest(strategy_id="demo")
    assert sr.matching == "close_t"

    hc = HistoryBatchConfig(start=date(2026, 1, 1), end=date(2026, 3, 1))
    assert hc.matching == "close_t"
    assert hc.entry_fill == "close_t"
    assert hc.exit_fill == "close_t"

    hr = HistoryBatchRequest()
    assert hr.matching == "close_t"
    assert hr.entry_fill == "close_t"
    assert hr.exit_fill == "close_t"


def test_compute_period_returns_empty_and_invalid():
    assert compute_period_returns([], 1_000_000) == {
        "as_of": None, "day": None, "week": None, "month": None,
    }
    assert compute_period_returns([{"date": "2026-12-22", "value": 1_010_000}], 0) == {
        "as_of": None, "day": None, "week": None, "month": None,
    }


def test_compute_period_returns_multi_month_boundaries():
    # 2026-12-22 is Tuesday; week starts Monday 2026-12-21; month starts 2026-12-01.
    curve = [
        {"date": "2026-11-30", "value": 1_000_000.0},
        {"date": "2026-12-18", "value": 1_050_000.0},
        {"date": "2026-12-21", "value": 1_060_000.0},
        {"date": "2026-12-22", "value": 1_081_200.0},
    ]
    out = compute_period_returns(curve, 1_000_000.0)
    assert out["as_of"] == "2026-12-22"
    assert out["day"]["return"] == pytest.approx((1_081_200 - 1_060_000) / 1_060_000)
    assert out["day"]["pnl"] == pytest.approx(21_200.0)
    assert out["week"]["return"] == pytest.approx((1_081_200 - 1_050_000) / 1_050_000)
    assert out["week"]["partial"] is False
    assert out["month"]["return"] == pytest.approx(0.0812)
    assert out["month"]["partial"] is False


def test_compute_period_returns_single_day_partial():
    out = compute_period_returns([{"date": "2026-12-22", "value": 1_020_000.0}], 1_000_000.0)
    assert out["day"]["return"] == pytest.approx(0.02)
    assert out["week"]["partial"] is True
    assert out["month"]["partial"] is True
    assert out["month"]["return"] == pytest.approx(0.02)


def test_build_stock_summaries_merges_and_flags_holding():
    per_symbol = [
        {"symbol": "600519.SH", "n_trades": 2, "total_return": 0.12, "win_rate": 1.0, "best": 0.08, "worst": 0.04},
        {"symbol": "000001.SZ", "n_trades": 1, "total_return": -0.03, "win_rate": 0.0, "best": -0.03, "worst": -0.03},
    ]
    trades = [
        {"symbol": "600519.SH", "name": "贵州茅台", "entry_date": "2026-12-01", "exit_date": "2026-12-10", "pnl_pct": 0.08, "pnl_amount": 16000, "duration": 9, "exit_reason": "take_profit"},
        {"symbol": "600519.SH", "name": "贵州茅台", "entry_date": "2026-12-18", "exit_date": "2026-12-22", "pnl_pct": 0.04, "pnl_amount": 8000, "duration": 4, "exit_reason": "end"},
        {"symbol": "000001.SZ", "name": "平安银行", "entry_date": "2026-12-05", "exit_date": "2026-12-12", "pnl_pct": -0.03, "pnl_amount": -6000, "duration": 7, "exit_reason": "stop_loss"},
    ]
    out = build_stock_summaries(per_symbol, trades)
    assert [row["symbol"] for row in out] == ["600519.SH", "000001.SZ"]
    assert out[0]["is_holding"] is True
    assert out[0]["pnl_amount"] == pytest.approx(24000.0)
    assert out[0]["avg_duration"] == pytest.approx(6.5)
    assert out[1]["is_holding"] is False
    assert out[1]["pnl_amount"] == pytest.approx(-6000.0)


def _fake_strategy(sid: str, name: str, *, timeframes=("1d",), backend="matrix_native"):
    return SimpleNamespace(
        id=sid,
        source="builtin",
        execution_backend=backend,
        meta={"id": sid, "name": name, "description": f"{name} desc", "asset_types": ["stock"], "timeframes": list(timeframes)},
    )


def _fake_engine(strategies):
    by_id = {s.id: s for s in strategies}
    return SimpleNamespace(
        list_strategies=lambda: [dict(s.meta) for s in strategies],
        get=lambda sid: by_id[sid],
    )


def test_match_regime_label_is_opt_in_and_preserves_other_strategies(tmp_path):
    import json

    strategies = [_fake_strategy(n, n) for n in ("牛市进攻", "熊市防守", "稳健策略", "other")]
    for strat in strategies[:-1]:
        strat.meta["regime_label"] = strat.id
    seen = []

    def run(cfg, **kwargs):
        seen.append(cfg.regime_filter)
        return StrategyBacktestResult(
            run_id="run", config={}, stats={"total_return": 0.08, "n_trades": 1, "profit_factor": 1.2},
            equity_curve=[{"date": "2026-02-02", "value": 1_080_000}],
        )

    store = SimpleNamespace(data_dir=tmp_path)
    service = SimpleNamespace(run=run, engine=SimpleNamespace(repo=SimpleNamespace(store=store)))
    cfg = HistoryBatchConfig(start=date(2026, 1, 1), end=date(2026, 2, 2))
    run_history_batch(cfg, service, _fake_engine(strategies))
    assert seen == [None] * 4
    seen.clear()
    cfg.match_regime_label = True
    result = run_history_batch(cfg, service, _fake_engine(strategies))
    assert result["config"]["match_regime_label"] is True
    assert seen == [{"states": ["strong", "lean_strong"]}, {"states": ["weak", "lean_weak"]}, None, None]
    assert result["items"][0]["matched_regime_states"] == seen[0]["states"]
    assert result["items"][1]["matched_regime_states"] == seen[1]["states"]
    assert not result["items"][2].get("matched_regime_states")
    assert result["items"][0]["stats"]["profit_loss_ratio"] == 1.2
    assert result["items"][0]["stats"]["total_trades"] == 1
    ledger = tmp_path / "user_data" / "research_ledger.jsonl"
    rows = [json.loads(line) for line in ledger.read_text(encoding="utf8").splitlines()]
    assert len(rows) == 8
    assert rows[0]["config_sig"] != rows[4]["config_sig"]
    assert rows[2]["config_sig"] == rows[6]["config_sig"]


def test_formal_and_batch_share_experiment_signature_but_separate_slippage(tmp_path, monkeypatch):
    import json
    from dataclasses import replace

    from app.api import backtest

    monkeypatch.setattr(backtest.settings, "data_dir", tmp_path)
    configs = []

    def run(cfg, **kwargs):
        configs.append(cfg)
        return StrategyBacktestResult(
            run_id="trial", config={}, stats={"total_return": 0.04, "n_trades": 1},
            equity_curve=[{"date": "2026-02-02", "value": 1_040_000}],
        )

    store = SimpleNamespace(data_dir=tmp_path)
    service = SimpleNamespace(run=run, engine=SimpleNamespace(repo=SimpleNamespace(store=store)))
    cfg = HistoryBatchConfig(start=date(2026, 1, 1), end=date(2026, 2, 2), slippage_bps=5.0)
    run_history_batch(cfg, service, _fake_engine([_fake_strategy("demo", "sample")]))
    backtest._record_backtest_ledger(configs[0], {"stats": {"total_return": 0.04}})
    backtest._record_backtest_ledger(replace(configs[0], slippage_bps=15.0), {"stats": {"total_return": 0.01}})
    ledger = tmp_path / "user_data" / "research_ledger.jsonl"
    batch, formal, stress = [json.loads(line) for line in ledger.read_text(encoding="utf8").splitlines()]
    assert batch["config_sig"] == formal["config_sig"]
    assert formal["config_sig"] != stress["config_sig"]


def test_history_style_rejects_manual_filter_and_preserves_worker_config(tmp_path):
    from app.backtest.worker import _decode_history_batch_config, make_worker_task

    opts = dict(start=date(2026, 1, 1), end=date(2026, 2, 2), match_regime_label=True)
    assert HistoryBatchRequest(**opts).match_regime_label
    with pytest.raises(ValueError, match="手动"):
        HistoryBatchConfig(**opts, regime_filter={"states": ["range"]})
    cfg = HistoryBatchConfig(**opts)
    task = make_worker_task("history_batch", tmp_path, cfg)
    assert _decode_history_batch_config(task["config"]) == cfg


def test_manual_and_style_filter_conflict_is_http_error(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import backtest

    monkeypatch.setattr(backtest.settings, "data_dir", tmp_path)
    app = FastAPI()
    app.include_router(backtest.router)
    client = TestClient(app)
    responses = [
        client.post("/api/backtest/history-batch/run", json={
            "match_regime_label": True, "regime_filter": {"states": ["range"]},
        }),
        client.get("/api/backtest/history-batch/stream", params={
            "match_regime_label": "true", "regime_filter": '{"min_score": 40}',
        }),
    ]
    for response in responses:
        assert response.status_code == 400
        assert "手动" in response.json()["detail"]


def test_independent_sample_returns_are_not_account_profit():
    def run(*args, **kwargs):
        return StrategyBacktestResult(
            run_id="sample", config={}, stats={"n_trades": 1, "total_return": 0.02},
            equity_curve=[{"date": "2026-02-02", "value": 1.02}],
            benchmark_curve=[{"value": 1.0}, {"value": 1.5}],
        )

    cfg = HistoryBatchConfig(start=date(2026, 2, 1), end=date(2026, 2, 2), mode="full")
    engine = _fake_engine([_fake_strategy("demo", "sample")])
    item = run_history_batch(cfg, SimpleNamespace(run=run), engine)["items"][0]
    assert item["stats"]["excess_return"] is None
    for key in ("day", "week", "month"):
        assert item["period_returns"][key]["return"] == pytest.approx(0.02)
        assert item["period_returns"][key]["pnl"] is None


def test_missing_open_quotes_cannot_be_ranked_as_zero_return():
    def run(*args, **kwargs):
        return StrategyBacktestResult(
            run_id="blocked", config={}, stats={
                "n_trades": 0, "total_return": 0, "execution": {"buy_open_quote_unknown": 3054},
            },
        )

    cfg = HistoryBatchConfig(start=date(2026, 2, 1), end=date(2026, 2, 2), entry_fill="open_t+1")
    engine = _fake_engine([_fake_strategy("demo", "sample")])
    item = run_history_batch(cfg, SimpleNamespace(run=run), engine)["items"][0]
    assert item["status"] == "error" and "3054" in item["error"] and "开盘" in item["error"]
    assert item["stats"].get("annual_return") is None


def test_run_history_batch_isolates_errors_and_skips_minute():
    strategies = [
        _fake_strategy("ok_strat", "稳健策略"),
        _fake_strategy("bad_strat", "异常策略"),
        _fake_strategy("min_strat", "分钟策略", timeframes=("1m",), backend="minute_filter"),
    ]
    engine = _fake_engine(strategies)
    seen_max_pos = []

    class FakeService:
        def run(self, config, cancel_event=None, result_policy=None):
            seen_max_pos.append(config.max_positions)
            if config.strategy_id == "bad_strat":
                raise RuntimeError("boom")
            return StrategyBacktestResult(
                run_id="r1",
                config={},
                stats={"total_return": 0.08, "max_drawdown": -0.04, "win_rate": 0.5, "total_trades": 1},
                equity_curve=[
                    {"date": "2026-11-30", "value": 1_000_000.0},
                    {"date": "2026-12-21", "value": 1_050_000.0},
                    {"date": "2026-12-22", "value": 1_080_000.0},
                ],
                trades=[
                    {"symbol": "600519.SH", "name": "贵州茅台", "entry_date": "2026-12-18", "exit_date": "2026-12-22", "pnl_pct": 0.08, "pnl_amount": 80_000.0, "duration": 4, "exit_reason": "end"},
                ],
                per_symbol_stats=[{"symbol": "600519.SH", "n_trades": 1, "total_return": 0.08, "win_rate": 1.0, "best": 0.08, "worst": 0.08}],
                elapsed_ms=12.5,
            )

    progress_events = []
    cfg = HistoryBatchConfig(start=date(2026, 11, 1), end=date(2026, 12, 22))
    out = run_history_batch(cfg, FakeService(), engine, progress_cb=progress_events.append)

    assert seen_max_pos == [5, 5]
    assert out["error"] is None
    assert out["summary"]["total_strategies"] == 2
    assert out["summary"]["succeeded"] == 1
    assert out["summary"]["failed"] == 1
    assert out["summary"]["skipped_minute"] == 1
    assert out["as_of"] == "2026-12-22"
    assert out["summary"]["month"]["avg_return"] == pytest.approx(0.08)
    ok_item = next(it for it in out["items"] if it["strategy_id"] == "ok_strat")
    assert ok_item["holding_count"] == 1
    assert ok_item["stocks"][0]["symbol"] == "600519.SH"
    bad_item = next(it for it in out["items"] if it["strategy_id"] == "bad_strat")
    assert bad_item["status"] == "error" and "boom" in bad_item["error"]
    assert any(ev.get("item") is not None for ev in progress_events)


def test_run_history_batch_cancellation():
    strategies = [_fake_strategy("s1", "S1"), _fake_strategy("s2", "S2")]
    engine = _fake_engine(strategies)
    cancel = threading.Event()
    cancel.set()

    class NeverService:
        def run(self, *_args, **_kwargs):
            raise AssertionError("should not run when cancelled")

    cfg = HistoryBatchConfig(start=date(2026, 11, 1), end=date(2026, 12, 22))
    out = run_history_batch(cfg, NeverService(), engine, cancel_event=cancel)
    assert out["error"] == "cancelled"
    assert out["items"] == []


def test_allow_last_bar_open_entry_settles_at_close():
    import numpy as np
    import polars as pl
    from tivelo_backtest.legacy.simulator import LegacySimulator, MatcherConfig

    from app.backtest.matrix import (
        build_market_data_matrix,
        build_market_matrix_from_signals,
        make_signal_matrix,
    )

    panel = pl.DataFrame({
        "symbol": ["000001.SZ", "000001.SZ"],
        "name": ["平安银行", "平安银行"],
        "date": [date(2026, 12, 21), date(2026, 12, 22)],
        "open": [10.0, 10.0],
        "high": [10.5, 11.2],
        "low": [9.8, 9.9],
        "close": [10.2, 11.0],
        "volume": [1e6, 1e6],
        "signal_limit_up": [False, False],
        "signal_limit_down": [False, False],
    })
    market = build_market_data_matrix(panel, field_columns={"signal_limit_up", "signal_limit_down"})
    signals = make_signal_matrix(
        market.shape,
        entry=np.array([[1], [0]], dtype=np.uint8),
        exit=np.array([[0], [0]], dtype=np.uint8),
        score=np.array([[10.0], [0.0]], dtype=np.float32),
        entry_signal_code=np.array([[0], [-1]], dtype=np.int16),
        entry_signal_ids=("sig_a",),
    )
    mm = build_market_matrix_from_signals(market, signals, entry_delay_bars=1, exit_delay_bars=1)

    sim = LegacySimulator()
    # Default False: does not enter on last bar
    res_default = sim.simulate_market_matrix(
        mm,
        MatcherConfig(entry_fill="open_t+1", exit_fill="open_t+1", max_positions=5, commission_pct=0.0, stamp_tax_pct=0.0, slippage_bps=0.0),
    )
    assert res_default.trades == []

    # Opt-in True: enters at 2026-12-22 open (10.0) from 2026-12-21 signal and settles at close (11.0)
    res_single = sim.simulate_market_matrix(
        mm,
        MatcherConfig(
            entry_fill="open_t+1",
            exit_fill="close_t",
            max_positions=5,
            commission_pct=0.0,
            stamp_tax_pct=0.0,
            slippage_bps=0.0,
            allow_last_bar_open_entry=True,
        ),
    )
    assert len(res_single.trades) == 1
    t = res_single.trades[0]
    assert t.entry_signal_date == "2026-12-21"
    assert t.entry_date == "2026-12-22"
    assert t.exit_date == "2026-12-22"
    assert t.exit_reason == "end"
    assert t.entry_price == pytest.approx(10.0)
    assert t.exit_price == pytest.approx(11.0)
    assert t.pnl_pct == pytest.approx(0.10, abs=1e-4)


def test_run_history_batch_single_day_mode_handles_no_signals():
    strategies = [_fake_strategy("s1", "S1")]
    engine = _fake_engine(strategies)
    seen_cfgs = []

    class FakeService:
        def run(self, scfg, cancel_event=None, result_policy=None):
            seen_cfgs.append(scfg)
            return SimpleNamespace(error="在指定区间内未产生买入信号")

    cfg = HistoryBatchConfig(start=date(2026, 12, 22), end=date(2026, 12, 22))
    out = run_history_batch(cfg, FakeService(), engine)
    assert out["summary"]["single_day"] is True
    assert out["summary"]["target_date"] == "2026-12-22"
    assert out["summary"]["signal_date"] == "2026-12-21"
    assert seen_cfgs[0].allow_last_bar_open_entry is True
    assert seen_cfgs[0].exit_fill == "close_t"
    assert out["items"][0]["status"] == "ok"
    assert out["items"][0]["period_returns"]["day"] is None
