from datetime import date, datetime, timedelta
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom import research_flow
from app.custom.research_flow.storage import archive_events, read_archive, read_labels, save_label
from app.custom.research_flow.trend import _classify, read_trends, workbench_trend
from app.custom.research_flow.trend_events import replay_events
from app.market_time import CN_TZ


def test_trend_excludes_intraday_bar_and_keeps_unsupported_symbols():
    class Repo:
        def get_etf_symbol_set(self):
            return {"510300.SH"}

        def get_index_symbol_set(self):
            return {"000300.SH"}

        def get_daily_batch(self, symbols, _start, end, columns):
            assert symbols == ["600519.SH", "000001.SZ"]
            assert end == date(2026, 11, 30)
            return pl.DataFrame([
                {
                    "symbol": "600519.SH",
                    "date": end - timedelta(days=70 - i),
                    "close": 100.0 + i,
                    "ma5": 98.0 + i,
                    "ma10": 95.0 + i,
                    "ma20": 90.0 + i,
                    "ma60": 70.0 + i,
                    "turnover_rate": 2.0,
                    "macd_dea": 1.0,
                }
                for i in range(72)
            ]).select(columns)

        def get_index_daily(self, symbol, _start, end, columns):
            assert symbol == "000300.SH"
            return pl.DataFrame({"date": [end - timedelta(days=i) for i in range(72)], "close": [4000.0] * 72}).select(columns)

    result = read_trends(
        Repo(), ["600519.SH", "510300.SH", "000001.SZ"], datetime(2026, 12, 1, 13, tzinfo=CN_TZ),
    )
    assert result["600519.SH"] == {
        "state": "strong", "score": 95, "score_date": "2026-11-30",
        "bars": 71, "coverage_pct": 100, "delta_5d": 0,
    }
    assert result["510300.SH"]["state"] == "unsupported"
    assert result["000001.SZ"]["state"] == "insufficient"
    assert result["000001.SZ"]["score"] is None


def test_trend_state_priority():
    assert _classify(72, True, 3) == "strengthening"
    assert _classify(72, True, -8) == "weakening"
    assert _classify(72, False, -8) == "broken"
    assert _classify(65, None, None) == "stable"


def test_workbench_uses_same_date_benchmark_and_keeps_missing_points():
    start = date(2026, 1, 1)
    bars = [
        {
            "date": start + timedelta(days=i), "close": 100 + i, "ma5": 98 + i, "ma10": 95 + i,
            "ma20": 90 + i, "ma60": 70 + i, "turnover_rate": 2, "macd_dea": 1,
        }
        for i in range(70)
    ]
    benchmark = {bar["date"]: 100 for bar in bars}
    snapshot = workbench_trend(bars, benchmark, supported=True)
    assert snapshot["excess_20d"] == pytest.approx(169 / 149 - 1)
    assert snapshot["delta_20d"] is not None
    assert len(snapshot["history"]) == 30
    assert snapshot["history"][-1]["score"] == snapshot["score"]
    assert set(snapshot["dimensions"]) == {
        "ma_alignment",
        "above_ma60",
        "relative_strength",
        "drawdown_control",
        "activity",
        "macd_momentum",
        "above_ma20",
    }
    assert snapshot["metrics"]["close"] == 169
    assert snapshot["metrics"]["ma20"] == 159
    assert snapshot["metrics"]["ma60"] == 139
    assert snapshot["metrics"]["dist_ma20"] == pytest.approx(169 / 159 - 1)
    assert snapshot["metrics"]["dist_ma60"] == pytest.approx(169 / 139 - 1)
    assert snapshot["metrics"]["drawdown_20d"] == pytest.approx(0.0)
    del benchmark[bars[-21]["date"]]
    assert workbench_trend(bars, benchmark, supported=True)["excess_20d"] is None


def test_daily_events_recover_and_archive_without_overwriting_first_observation(tmp_path):
    start = date(2026, 1, 1)
    prices = [100] * 62 + [106, 108, 92, 91, 101]
    bars = [{"date": start + timedelta(days=i), "close": price, "ma60": 100} for i, price in enumerate(prices)]
    recent = replay_events("600519.SH", bars, bars[-1]["date"])
    assert [event["rule"] for event in recent] == ["above_high20", "below_ma60", "down_5pct"]
    assert [event["threshold"] for event in recent] == [100, 100, pytest.approx(102.6)]
    assert [event["state"] for event in recent] == ["active", "recovered", "active"]
    stale = replay_events("600519.SH", bars, bars[-1]["date"] + timedelta(days=1))
    assert all(event["state"] == "unknown" and event["change_since"] is None for event in stale)
    assert archive_events(tmp_path, recent) == 3
    assert archive_events(tmp_path, stale) == 0
    assert {event["id"]: event["state"] for event in read_archive(tmp_path)} == {
        event["id"]: event["state"] for event in recent
    }


def test_observation_classification_does_not_overwrite_other_symbols(tmp_path):
    save_label(tmp_path, "600519.SH", "消费", "白酒")
    save_label(tmp_path, "000001.SZ", "金融", "银行")
    save_label(tmp_path, "600519.SH", "", "")
    assert read_labels(tmp_path) == {"000001.SZ": {"category": "金融", "track": "银行"}}


def test_classification_route_writes_only_to_current_observation_members(monkeypatch, tmp_path):
    app = FastAPI()
    app.include_router(research_flow.router)
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(research_flow.watchlist, "read_quote_selection", lambda _group: ([], None, ["600519.SH"]))
    client = TestClient(app)
    prefix = "/api/custom/research-flow/observation-labels"
    body = {"category": " 消费 ", "track": "白酒"}
    assert client.put(f"{prefix}/000001.SZ", json=body).status_code == 404
    assert client.put(f"{prefix}/600519.SH", json=body).status_code == 200
    assert client.get(prefix).json() == {"items": {"600519.SH": {"category": "消费", "track": "白酒"}}}
