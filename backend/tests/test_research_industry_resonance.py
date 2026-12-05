import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.research_flow import constituent_resonance, industry_resonance, router
from app.custom.research_flow.import_resonance import import_snapshots
from app.custom.research_flow.resonance import read_benchmark
from app.data_providers.base import ProviderRequestError
from app.plugins.public_cn.industry_minutes import fetch_industry_sessions

DAY = date(2026, 11, 30)
DAY_ISO = DAY.isoformat()
NEXT_ISO = (DAY + timedelta(days=1)).isoformat()


def test_parse_industry_close_and_validate_symbol():
    records = [
        f"{DAY_ISO} 09:30,100,101,102,99,42,1000,101",
        f"{DAY_ISO} 12:00,100,500,102,99,42,1000,101",
        f"{NEXT_ISO} 15:00,103,104,104,102,42,1000,104",
    ]
    payload = {"rc": 0, "data": {"code": "BK1283", "trends": records}}
    get = lambda *_: SimpleNamespace(json=lambda: payload)  # noqa: E731
    assert fetch_industry_sessions(get, "BK1283") == {
        DAY_ISO: [["09:30", 101.0]],
        NEXT_ISO: [["15:00", 104.0]],
    }
    payload["data"]["code"] = "BK1205"
    with pytest.raises(ProviderRequestError, match="BK1283"):
        fetch_industry_sessions(get, "BK1283")


def _full(price):
    minutes = [*range(570, 691), *range(781, 901)]
    return [[f"{minute // 60:02d}:{minute % 60:02d}", price] for minute in minutes]


def test_resonance_recovers_missing_industry_and_retains_other_dates(tmp_path, monkeypatch):
    codes = {"BK1283": "银行", "BK1205": "机械设备"}
    monkeypatch.setattr(industry_resonance, "INDUSTRIES", codes)
    monkeypatch.setattr(industry_resonance, "cn_now", lambda: datetime(2026, 12, 4, 19))
    monkeypatch.setattr(industry_resonance, "_REQUEST_INTERVAL", 0)
    monkeypatch.setattr(industry_resonance.custom, "provider_has_dataset", lambda *_: True)
    calls = []

    def fetch(code, *, history):
        assert history
        calls.append(code)
        if code == "BK1205" and calls.count(code) == 1:
            raise ProviderRequestError("temporary")
        return {DAY_ISO: _full(100), NEXT_ISO: _full(105)}

    monkeypatch.setattr(industry_resonance.custom, "get_provider", lambda _: SimpleNamespace(get_industry_minute_sessions=fetch))
    assert industry_resonance.begin_industry_acquisition(tmp_path, DAY)[1]
    assert not industry_resonance.begin_industry_acquisition(tmp_path, DAY + timedelta(days=1))[1]
    industry_resonance.acquire_industries(tmp_path, DAY)
    assert calls == ["BK1205", "BK1283", "BK1205"]
    result = industry_resonance.read_industries(tmp_path, DAY + timedelta(days=1))
    assert result["dates"] == [DAY_ISO, NEXT_ISO]
    assert result["progress"]["status"] == "complete"
    assert all(item["daily_change"] == pytest.approx(0.05) for item in result["items"])
    assert all(len(item["points"]) == 241 for item in result["items"])
    assert all(not item["points"] for item in industry_resonance.read_industries(tmp_path, DAY - timedelta(days=1))["items"])


def test_resonance_route_records_unavailable_history_without_substituting(tmp_path, monkeypatch):
    monkeypatch.setattr(industry_resonance, "INDUSTRIES", {"BK1283": "银行", "BK1205": "机械设备", "BK0486": "传媒"})
    monkeypatch.setattr(industry_resonance, "_REQUEST_INTERVAL", 0)
    monkeypatch.setattr(industry_resonance.custom, "provider_has_dataset", lambda *_: True)
    calls = []

    def fetch(code, *, history):
        calls.append(code)
        return {NEXT_ISO: _full(105)}

    monkeypatch.setattr(industry_resonance.custom, "get_provider", lambda _: SimpleNamespace(get_industry_minute_sessions=fetch))
    app = FastAPI()
    app.include_router(router)
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path), latest_daily_date=lambda: DAY)
    client = TestClient(app)
    url = f"/api/custom/research-flow/resonance-industries?trade_date={DAY_ISO}"
    started = client.post(url)
    assert started.status_code == 200 and started.json()["status"] == "running"
    data = client.get(url).json()
    assert data["date"] == DAY_ISO
    assert data["progress"]["status"] == "unavailable" and data["progress"]["available_dates"] == [NEXT_ISO]
    assert all(not item["points"] for item in data["items"])
    assert len(calls) == 2


def test_imports_verified_archive_as_relative_levels(tmp_path):
    archive = tmp_path / "original.db"
    trade_date = "20261130"
    points = [{"time": "09:30", "change": 2}, {"time": "15:00", "change": 3}]
    row = {"tradeDate": trade_date, "points": points}
    content = json.dumps({
        "tradeDate": trade_date,
        "sectors": [{**row, "code": "BK1283", "upCount": 8, "downCount": 1, "flatCount": 1}],
        "benchmarks": [{**row, "code": "1.000300"}],
    })
    with sqlite3.connect(archive) as connection:
        connection.execute("CREATE TABLE market_resonance_daily_snapshots(trade_date TEXT, snapshot_json TEXT, snapshot_sha256 TEXT)")
        connection.execute("INSERT INTO market_resonance_daily_snapshots VALUES (?, ?, ?)",
                           (trade_date, content, hashlib.sha256(content.encode()).hexdigest()))
        connection.execute("INSERT INTO market_resonance_daily_snapshots VALUES (?, ?, ?)", ("20261128", content, "invalid"))
    destination = tmp_path / "current"
    assert import_snapshots(archive, destination) == {DAY_ISO: {"industries": 1, "benchmarks": 1}}
    result = industry_resonance.read_industries(destination, DAY)
    bank = next(item for item in result["items"] if item["code"] == "BK1283")
    assert bank["daily_change"] == pytest.approx(0.03)
    assert bank["breadth"] == {"up": 8, "covered": 10}
    assert read_benchmark(destination, "000300.SH", DAY)["basis"] == "previous_close_relative"


def test_constituent_baskets_rank_past_turnover_and_require_shared_times(tmp_path, monkeypatch):
    prior = DAY - timedelta(days=3)
    bars = pl.DataFrame({"date": [prior] * 3, "symbol": ["000001.SZ", "000002.SZ", "000003.SZ"], "amount": [5.0, 60.0, 10.0]})
    members = pl.DataFrame({"_sym_up": ["000001", "000002", "000003"], "industry": ["银行"] * 3})
    monkeypatch.setattr("app.custom.research_flow.short_term._mapping", lambda *_: members)

    def history(start, end, columns):
        assert end < DAY
        return bars

    repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path), get_persisted_enriched_range=history)
    assert constituent_resonance._baskets(repo, DAY) == {"银行": ["000002.SZ", "000003.SZ", "000001.SZ"]}
    series = {
        "first": {f"10:{minute:02d}": 100 + minute for minute in range(32)},
        "second": {f"10:{minute:02d}": 200 + minute for minute in range(1, 33)},
    }
    curve = constituent_resonance._curve(series)
    assert len(curve) == 31 and curve[0] == ["10:01", 1]
    assert curve[-1] == ["10:31", pytest.approx((131 / 101 + 231 / 201) / 2)]
    del series["second"]["10:02"]
    assert constituent_resonance._curve(series) == []
