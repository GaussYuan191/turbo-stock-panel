from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.national_team import router, service, sources


def test_sample_flows_require_adjacent_complete_observations(monkeypatch):
    monkeypatch.setattr(service, "GROUPS", {"a": ("000001", "000002"), "b": ("000003",)})
    days = [date(2026, 11, day) for day in (19, 20, 23, 24, 25)]
    quotes = {day: 2 for day in days}
    data = {
        "000001": sources.Series(dict(zip(days, (100, 110, 120, 135, 130), strict=True)), quotes),
        "000002": sources.Series({days[0]: 200, days[1]: 190, days[3]: 210, days[4]: 220}, quotes),
        "000003": sources.Series(dict(zip(days, (50, 60, 70, 80, 90), strict=True)), quotes),
    }
    rows = service.aggregate(data, days[1], days[-1])
    assert [row["date"] for row in rows] == days[1:]
    assert rows[0]["groups"]["a"] == {"shares": 300, "size": 600, "flow": 0, "flow_5d": None, "flow_20d": None}
    assert rows[0]["total"]["flow"] == 20
    assert rows[1]["groups"]["a"]["shares"] is None
    assert rows[2]["groups"]["a"]["flow"] is None
    assert rows[2]["groups"]["b"]["flow"] == 20
    assert rows[3]["total"]["flow_5d"] is None


def test_archive_series_enforces_year_and_number_contract():
    stamp = date(2025, 12, 1)
    data = sources.parse_series({"shares": [["2025-12-01", 100000000]], "prices": [["2025-12-01", 2.5]]}, 2025)
    assert data.shares == {stamp: 100000000}
    assert data.prices == {stamp: 2.5}
    with pytest.raises(ValueError):
        sources.parse_series({"shares": [["2025-12-01", float("nan")]], "prices": []}, 2025)
    with pytest.raises(ValueError):
        sources.parse_series({"shares": [["2025-12-01", 10]], "prices": []}, 2026)


def test_holdings_select_reports_within_interval(monkeypatch):
    monkeypatch.setattr(service, "GROUPS", {"沪深300": ("510300",)})
    monkeypatch.setattr(service, "collect", lambda *args: ([
        {
            date(2024, 12, 31): (50, 10),
            date(2025, 6, 30): (100, 20),
            date(2025, 12, 31): (125, 25),
        },
    ], 0))
    result = service.holdings(date(2025, 9, 1), date(2026, 1, 1))
    assert result == {"rows": [{
        "code": "510300", "group": "沪深300", "date": date(2025, 12, 31), "shares": 125, "ratio_pct": 25,
    }], "incomplete": False}


def test_routes_validate_dates_and_report_provider_failure(monkeypatch):
    def unavailable(*args):
        raise sources.ArchiveUnavailableError("test")

    monkeypatch.setattr(service, "daily", unavailable)
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    endpoint = "/api/custom/national-team/daily"
    assert client.get(endpoint, params={"start": "2025-12-31", "end": "2025-12-01"}).status_code == 422
    assert client.get(endpoint, params={"start": "2025-12-01", "end": "2025-12-31"}).status_code == 503
