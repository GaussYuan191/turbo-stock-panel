from datetime import date, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.stock_research import analysis, router, service, sources
from app.custom.stock_research.store import ResearchStore

SYMBOL = "002436.SZ"


def test_earnings_matches_only_pre_disclosure_forecasts_and_deduplicates_reactions():
    disclosures = [
        {"REPORT_DATE": "2025-12-31", "ACTUAL_PUBLISH_DATE": "2026-04-25"},
        {"REPORT_DATE": "2026-03-31", "ACTUAL_PUBLISH_DATE": "2026-04-25"},
        {"REPORT_DATE": "2026-06-30", "APPOINT_PUBLISH_DATE": "2026-08-21"},
    ]
    before = {"REPORT_DATE": "2025-12-31", "NOTICE_DATE": "2026-04-01", "PREDICT_AMT_LOWER": 100,
              "PREDICT_AMT_UPPER": 120, "PREDICT_FINANCE": "归属于上市公司股东的净利润"}
    after = {**before, "NOTICE_DATE": "2026-05-01", "PREDICT_AMT_LOWER": 400}
    income = [{"REPORT_DATE": "2025-12-31", "NOTICE_DATE": "2026-04-25", "PARENT_NETPROFIT": 132}]
    result = analysis.earnings(disclosures, [{"year": 2026, "mean": .37}], [before, after], income,
                               {"2026-04-24": 10, "2026-04-27": 11}, "2026-08-01")
    assert result["upcoming"]["date"] == "2026-08-21"
    assert result["consensus"]["mean"] == .37
    assert result["reaction"]["prior_n"] == 0
    report = result["history"][1]
    assert report["reaction_date"] == "2026-04-27"
    assert report["change"] == pytest.approx(.1)
    assert report["surprise"]["ratio"] == pytest.approx(.2)
    assert report["surprise"]["notice_date"] == "2026-04-01"


def test_event_windows_exclude_missing_prices_and_only_show_available_horizons():
    days = [(date(2026, 1, 1) + timedelta(days=n)).isoformat() for n in range(180)]
    benchmark = dict.fromkeys(days, 100.)
    stock = {day: 100 * 1.01 ** i for i, day in enumerate(days)}
    rows = [{"TRADE_DATE": days[i], "EXPLANATION": "上榜理由", "BILLBOARD_NET_AMT": 10}
            for i in range(12, 108, 12)]
    rows += [{"TRADE_DATE": days[-3], "EXPLANATION": "近期上榜", "BILLBOARD_NET_AMT": -10}]
    events, upcoming, _ = analysis.collect_events("dragon_tiger", rows, days[-1])
    result = analysis.event_study("dragon_tiger", events, upcoming, stock, benchmark)
    recent = result["events"][0]
    assert recent["day0"] == days[-2]
    assert recent["horizons"]["pre"] == pytest.approx(.05)
    assert recent["horizons"]["d0_1"] == pytest.approx(.02)
    assert recent["horizons"]["d0_5"] is None
    assert result["trend"]["n"] == 8
    assert result["summary"][0]["horizons"]["d0_20"]["mean"] == pytest.approx(.21)
    stock.pop(days[23])
    suspended = analysis.event_study("dragon_tiger", events, upcoming, stock, benchmark)
    assert suspended["trend"] is None
    assert suspended["summary"][0]["horizons"]["d0_20"]["mean"] is None
    assert any(event["halted_days"] for event in suspended["events"])


def test_event_grouping_keeps_future_lockup_without_prices_and_combines_buckets():
    rows = [{"FREE_DATE": "2026-12-01", "TOTAL_RATIO": .006}, {"FREE_DATE": "2026-12-01", "TOTAL_RATIO": .004}]
    past, upcoming, notes = analysis.collect_events("lockup", rows, "2026-11-29")
    result = analysis.event_study("lockup", past, upcoming, {}, {})
    assert not past and not notes and not result["events"]
    assert result["upcoming"][0]["group"] == "large"


def test_sources_reject_wrong_symbol_and_parse_only_the_consensus_table(monkeypatch):
    payload = {"success": True, "result": {"pages": 1, "data": [{"SECURITY_CODE": "600000"}]}}
    response = httpx.Response(200, json=payload, request=httpx.Request("GET", "https://example.test"))
    monkeypatch.setattr(sources._HTTP, "get", lambda *args, **kwargs: response)
    with pytest.raises(sources.SourceError, match="其他标的"):
        sources.report_rows(SYMBOL, sources.DISCLOSURES)
    html = """<table><tr><th>年度</th><th>预测机构数</th><th>最小值</th><th>均值</th><th>最大值</th></tr>
      <tr><td>2026</td><td>8</td><td>0.26</td><td><b>0.37</b></td><td>0.49</td></tr></table>"""
    assert sources.parse_consensus(html) == [{"year": 2026, "mean": .37, "low": .26, "high": .49, "count": 8}]


@pytest.fixture
def client(tmp_path):
    app = FastAPI()
    app.include_router(router)
    app.state.repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        resolve_asset_type=lambda symbol: "index" if symbol == "000300.SH" else "stock",
    )
    app.state.capabilities = None
    return TestClient(app)


def test_journal_reopens_with_entries_and_rejects_cross_stock_links_and_stale_edits(client):
    base = f"/api/custom/stock-research/{SYMBOL}/journal"
    body = {"kind": "thesis", "title": "研究假设", "statement": "跟踪季度变化", "review_by": "2026-12-15"}
    first = client.post(base, json=body)
    assert first.status_code == 201
    original = first.json()
    assert client.get(base).json() == [original]
    criterion = {"kind": "criterion", "type": "decision_point", "statement": "核对年度数据",
                 "thesis_id": original["id"], "due": "2026-12-15"}
    assert client.post("/api/custom/stock-research/600000.SH/journal", json=criterion).status_code == 422
    record = client.post(base, json=criterion).json()
    assert record["thesis_id"] == original["id"]
    change = {"entry": {**criterion, "status": "met", "verdict_note": "核对已完成"},
              "expected_updated_at": record["updated_at"]}
    url = f"{base}/{record['id']}"
    assert client.put(url, json=change).json()["verdict_note"] == "核对已完成"
    assert client.put(url, json=change).status_code == 409
    assert len(ResearchStore(client.app.state.repo.store.data_dir).journal(SYMBOL)) == 2
    assert not client.get("/api/custom/stock-research/600000.SH/journal").json()
    assert client.get("/api/custom/stock-research/000300.SH/journal").status_code == 422


def test_refresh_failure_keeps_imported_snapshot_and_saves_successful_inputs(client, monkeypatch):
    db = ResearchStore(client.app.state.repo.store.data_dir)
    old = {"history": [{"change": .07}], "notes": [], "sources": []}
    db.save_snapshots([(SYMBOL, "earnings", old)], origin="Vibe-Research 迁入")
    route = f"/api/custom/stock-research/{SYMBOL}/earnings"
    assert client.get(route).json()["data"] == old

    def unavailable(*args, **kwargs):
        raise sources.SourceError("测试故障")

    monkeypatch.setattr(sources, "report_rows", unavailable)
    monkeypatch.setattr(sources, "consensus", unavailable)
    monkeypatch.setattr(service, "_closes", lambda *args: {"2026-11-27": 100.})
    result = client.post(route)
    assert result.status_code == 200
    assert result.json()["data"] == old
    assert result.json()["warnings"][-1] == "保留已入库的上一次结果。"
    assert db.snapshot(SYMBOL, "earnings.closes")["data"] == {"2026-11-27": 100.}
