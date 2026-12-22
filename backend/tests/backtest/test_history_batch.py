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
