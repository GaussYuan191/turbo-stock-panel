from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import lots as lots_api
from app.api import watchlist as watchlist_api
from app.config import settings
from app.market_time import cn_today
from app.services import personal_watch, preferences, watchlist
from app.services.quote_demand import QuoteDemand
from app.services.quote_service import QuoteService
from app.strategy.monitor import MonitorRuleEngine


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    app = FastAPI()
    app.state.repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        resolve_asset_type=lambda _: "stock",
        get_name_map=lambda symbols: {symbol: symbol for symbol in symbols},
    )
    app.include_router(watchlist_api.router)
    app.include_router(lots_api.router)
    return TestClient(app)


def test_membership_tracks_batches_and_keeps_only_explicit_focus_after_closing(client, tmp_path):
    for symbol in ("600000.SH", "600519.SH"):
        assert client.post("/api/watchlist", json={"symbol": symbol}).status_code == 200
    assert client.put("/api/watchlist/personal/focus/600519.SH", json={"focused": True}).status_code == 200

    batches = []
    for account, qty in (("A", 100), ("B", 200)):
        saved = client.post("/api/lots", json={
            "symbol": "600000.SH", "account": account, "qty": qty, "cost_price": 10,
        })
        assert saved.status_code == 200
        batches.append(saved.json()["lot"]["id"])
    zero = client.post("/api/lots", json={"symbol": "600001.SH", "cost_price": 10, "target_pct": 5})
    assert zero.status_code == 200

    snapshot = client.get("/api/watchlist/personal").json()
    assert snapshot["enabled"] is False
    assert [(row["symbol"], row["qty"], row["focused"]) for row in snapshot["targets"]] == [
        ("600000.SH", 300, False), ("600519.SH", 0, True),
    ]
    assert {row["name"]: row["qty"] for row in snapshot["targets"][0]["accounts"]} == {"A": 100, "B": 200}

    assert client.delete(f"/api/lots/{batches[0]}").status_code == 200
    assert personal_watch.read(tmp_path).targets[0].qty == 200
    assert client.delete(f"/api/lots/{batches[1]}").status_code == 200
    assert personal_watch.read(tmp_path).symbols == {"600519.SH"}
    assert {row["symbol"] for row in client.get("/api/watchlist").json()["symbols"]} == {"600000.SH", "600519.SH"}


def test_holding_is_a_persistent_quote_demand_and_can_be_saved_for_followup(client, tmp_path):
    assert client.put("/api/watchlist/personal/focus/510300.SH", json={"focused": True}).status_code == 404
    lot = client.post("/api/lots", json={"symbol": "510300.SH", "qty": 100, "cost_price": 5}).json()["lot"]
    assert QuoteDemand().symbols(tmp_path) == {"510300.SH"}
    assert not watchlist.list_symbols()
    assert client.put("/api/watchlist/personal/focus/510300.SH", json={"focused": True}).status_code == 200
    watchlist.add("510300.SH")
    assert client.delete(f"/api/lots/{lot['id']}").status_code == 200
    assert personal_watch.read(tmp_path).symbols == {"510300.SH"}
    assert client.delete("/api/watchlist").status_code == 200
    assert personal_watch.read(tmp_path).symbols == set()


def test_personal_alert_filter_and_legacy_mode(client, tmp_path, monkeypatch):
    allowed = {"symbol": "600000.SH", "source": "price"}
    outside = {"symbol": "600519.SH", "source": "signal"}
    market = {"symbol": "", "source": "strategy"}
    paper = {"symbol": "600519.SH", "source": "paper"}
    events = [allowed, outside, market, paper]
    assert personal_watch.filter_alerts(events, personal_watch.notification_symbols(tmp_path)) == events

    assert client.post("/api/watchlist", json={"symbol": "600000.SH"}).status_code == 200
    assert client.put("/api/watchlist/personal/focus/600000.SH", json={"focused": True}).status_code == 200
    assert client.put("/api/watchlist/personal", json={"enabled": True}).status_code == 200
    assert personal_watch.filter_alerts(events, personal_watch.notification_symbols(tmp_path)) == [allowed, paper]

    def unavailable(path):
        raise OSError("test read failure")

    monkeypatch.setattr(personal_watch, "read", unavailable)
    assert personal_watch.filter_alerts(events, personal_watch.notification_symbols(tmp_path)) == [paper]
    preferences.save({personal_watch.PREFERENCE: False})
    assert personal_watch.filter_alerts(events, personal_watch.notification_symbols(tmp_path)) == events


def test_quote_worker_filters_each_notice_channel_without_filtering_simulated_execution(client, tmp_path, monkeypatch):
    assert client.post("/api/lots", json={"symbol": "600000.SH", "qty": 100, "cost_price": 9}).status_code == 200
    assert client.put("/api/watchlist/personal", json={"enabled": True}).status_code == 200
    frame = pl.DataFrame({
        "symbol": ["600000.SH", "600519.SH"], "close": [10.0, 20.0], "raw_close": [10.0, 20.0],
    })
    engine = MonitorRuleEngine()
    engine.set_rules([{
        "id": "prices", "name": "价格条件", "type": "price", "asset_type": "stock", "enabled": True,
        "scope": "symbols", "symbols": ["600000.SH", "600519.SH"], "logic": "and",
        "conditions": [{"field": "close", "op": ">=", "value": 9}],
    }])
    service = QuoteService()
    service._app_state = SimpleNamespace(repo=client.app.state.repo, monitor_engine=engine)
    monkeypatch.setattr(service, "_is_continuous_trading", lambda: True)
    monkeypatch.setattr(service, "get_enriched_today", lambda: (frame, cn_today()))
    monkeypatch.setattr(service, "_inject_intraday_signals", lambda data, *_: data)
    monkeypatch.setattr(service, "_enrich_alerts_ext", lambda _: None)
    history, sse, system, webhook, execution = (Mock() for _ in range(5))
    monkeypatch.setattr("app.services.alert_store.append_many", history)
    monkeypatch.setattr(service, "_broadcast_alerts", sse)
    monkeypatch.setattr(service, "_maybe_send_system_notifications", system)
    monkeypatch.setattr(service, "_maybe_send_webhook", webhook)
    monkeypatch.setattr("app.strategy.paper.list_account_ids", lambda _: ["test"])
    monkeypatch.setattr("app.strategy.paper.evaluate_intraday", lambda *args, **kwargs: [])
    monkeypatch.setattr("app.strategy.paper_auto.on_rule_events", execution)
    execution.return_value = []

    service._evaluate_monitors(frame, None)
    for channel, arg in [(history, 1), (sse, 0), (system, 0), (webhook, 0)]:
        assert [event["symbol"] for event in channel.call_args.args[arg]] == ["600000.SH"]
    assert {event["symbol"] for event in execution.call_args.args[1]} == {"600000.SH", "600519.SH"}
