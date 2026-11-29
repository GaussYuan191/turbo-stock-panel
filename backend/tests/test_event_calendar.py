from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.event_calendar import router, service, sources
from app.custom.stock_research import sources as stock_sources
from app.custom.stock_research.store import ResearchStore

TODAY = date(2026, 11, 29)
NOW = datetime(2026, 11, 29, 8, tzinfo=ZoneInfo("Asia/Shanghai"))
STOCK = "600519.SH"


@pytest.fixture
def calendar(tmp_path, monkeypatch):
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_name_map=lambda symbols: {STOCK: "贵州茅台"},
        resolve_asset_type=lambda symbol: "etf" if symbol == "159915.SZ" else "stock",
    )
    monkeypatch.setattr(service, "cn_now", lambda: NOW)
    monkeypatch.setattr(service.watchlist, "list_symbols", lambda: [{"symbol": "159915.SZ"}, {"symbol": STOCK}])
    monkeypatch.setattr(service.lots, "load_all", lambda _: [
        {"symbol": STOCK, "qty": 100, "remind_date": "2026-12-05", "id": "lot_a"},
    ])
    app = FastAPI()
    app.state.repo = repo
    app.include_router(router)
    return TestClient(app), ResearchStore(tmp_path)


def test_serves_company_macro_and_journal_with_one_window_and_round_trip_cache(calendar, monkeypatch):
    client, store = calendar
    entry = store.save_entry(STOCK, "criterion", {
        "type": "decision_point", "statement": "跟踪产品销量", "due": TODAY.isoformat(), "status": "pending",
    })
    store.save_entry(STOCK, "thesis", {"title": "早前论点", "review_by": "2026-11-28", "status": "active"})

    calls = []

    def report(symbol, spec, **kwargs):
        calls.append(spec.table)
        assert symbol == STOCK
        return {
            "RPT_PUBLIC_BS_APPOIN": [
                {"REPORT_DATE": "2026-09-30", "APPOINT_PUBLISH_DATE": "2026-11-28", "ACTUAL_PUBLISH_DATE": None},
                {"REPORT_DATE": "2026-12-31", "APPOINT_PUBLISH_DATE": "2026-12-01", "ACTUAL_PUBLISH_DATE": None},
            ],
            "RPT_LIFT_STAGE": [{"FREE_DATE": "2026-12-02", "ABLE_FREE_SHARES": 1.5}],
            "RPT_SHAREBONUS_DET": [{"EX_DIVIDEND_DATE": "2026-12-03", "PRETAX_BONUS_RMB": 65, "IT_RATIO": 1}],
        }[spec.table]

    monkeypatch.setattr(sources, "report_rows", report)
    monkeypatch.setattr(sources, "macro_week", lambda *_: [{
        "date": TODAY.isoformat(), "kind": "macro", "symbol": None, "name": "中国",
        "title": "制造业 PMI", "detail": ["预期 0"], "time": "09:30",
    }])
    result = client.get("/api/custom/event-calendar?days=7").json()
    assert result["window"] == {"from": "2026-11-29", "to": "2026-12-06", "days": 7}
    assert [row["kind"] for row in result["events"]] == [
        "criterion", "macro", "disclosure", "lockup", "dividend", "action",
    ]
    assert result["events"][4]["detail"] == ["每 10 股派 65 元（税前）", "每 10 股转增 1 股"]
    assert result["events"][4]["fetched_at"]
    assert {row["kind"] for row in result["overdue"]} == {"disclosure", "review"}
    assert result["symbols"][0]["origins"] == ["持有", "自选"]
    assert any("159915.SZ" in gap for gap in result["gaps"])
    assert result["verdicts"]["due"][0]["entry"]["id"] == entry["id"]
    assert result["verdicts"]["calibration"][0]["due"] == 1
    assert len(calls) == 3
    assert client.get("/api/custom/event-calendar?days=7").json()["events"] == result["events"]
    assert len(calls) == 3
    assert client.get("/api/custom/event-calendar?days=8").status_code == 422


def test_refresh_retains_sources_and_distinguishes_gaps(calendar, monkeypatch):
    client, store = calendar
    store.save_snapshots([(STOCK, "calendar.dividend", [
        {"EX_DIVIDEND_DATE": "2026-12-02", "PRETAX_BONUS_RMB": 1},
    ])], saved_at="2026-11-27T10:00:00+00:00")

    def failed(*_, **__):
        raise httpx.ConnectError("unavailable")

    monkeypatch.setattr(sources, "report_rows", failed)
    monkeypatch.setattr(sources, "macro_week", failed)
    result = client.post("/api/custom/event-calendar?days=7").json()
    assert [row["kind"] for row in result["events"]] == ["dividend", "action"]
    assert result["events"][0]["fetched_at"] == "2026-11-27T10:00:00+00:00"
    assert any("沿用已保存" in gap for gap in result["gaps"])
    assert any("宏观" in gap and "暂未取到" in gap for gap in result["gaps"])


def test_eastmoney_empty_report_is_not_an_invalid_field(monkeypatch):
    payload = {"success": False, "code": 9201, "message": "返回数据为空", "result": None}
    monkeypatch.setattr(stock_sources._HTTP, "get", lambda *_args, **_kwargs: httpx.Response(
        200, json=payload, request=httpx.Request("GET", "https://example.invalid"),
    ))
    assert sources.report_rows(STOCK, sources.DIVIDENDS) == []
    payload.update(code=9501, message="字段不存在")
    with pytest.raises(sources.SourceError, match="报表获取失败"):
        sources.report_rows(STOCK, sources.DIVIDENDS)


def test_macro_uses_beijing_day_and_keeps_numeric_zero(monkeypatch):
    row = {"public_date": NOW.replace(hour=0, minute=4).timestamp(),
           "importance": 3, "country": "中国", "title": "宏观事件", "forecast": 0, "unit": "%"}
    items = [row, {**row, "importance": 0}, {**row, "importance": 2},
             {**row, "public_date": NOW.replace(hour=12, minute=2).timestamp()}]
    monkeypatch.setattr(sources._HTTP, "get", lambda *_args, **_kwargs: httpx.Response(
        200, json={"code": 20000, "data": {"items": items}},
        request=httpx.Request("GET", "https://example.invalid"),
    ))
    rows = sources.macro_week(TODAY, TODAY)
    assert [(event["date"], event["time"], event["detail"]) for event in rows] == [
        (TODAY.isoformat(), "00:04", ["预期 0%"]), (TODAY.isoformat(), None, ["预期 0%"]),
    ]


def test_facts_only_include_the_journal_period(calendar, monkeypatch):
    client, _ = calendar
    monkeypatch.setattr(service, "get_stock_messages", lambda *_: [
        {"id": "1", "published_at": "2026-11-28", "title": "公告"},
        {"id": "2", "published_at": "2026-11-24", "title": "更早公告"},
        {"id": "3", "published_at": "2026-12-01", "title": "非历史公告"},
    ])
    result = client.get(f"/api/custom/event-calendar/facts/{STOCK}?since=2026-11-26").json()
    assert result["total"] == 1
    assert result["items"][0]["title"] == "公告"
