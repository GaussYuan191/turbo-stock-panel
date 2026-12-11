import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import alerts
from app.api import monitor_rules as api
from app.config import settings
from app.market_time import CN_TZ
from app.services import alert_store, intraday_monitor, watchlist
from app.strategy import intraday_monitor as metric
from app.strategy import lots, monitor_rules

DAY = datetime(2026, 12, 9, 9, 30)
HELD, FOCUSED, OUTSIDE = "000001.SZ", "600000.SH", "600519.SH"


def rule_for(key="rapid_rise", threshold=0.018, **config):
    return monitor_rules.normalize({
        "id": key, "name": metric.METRICS[key], "type": "intraday", "scope": "personal",
        "cooldown_seconds": 0,
        "intraday": {
            "metric": key, "scope": "personal", "window_minutes": 2, "baseline_minutes": 5,
            "confirm_minutes": 1, "direction": "up", "threshold": threshold, "min_amount": None,
            **config,
        },
    })


def frame(prices, amounts=None, symbols=(HELD,), start=DAY):
    return pl.DataFrame([
        {"symbol": symbol, "datetime": start + timedelta(minutes=i), "close": price, "volume": 100.0,
         "amount": amounts[i - 1] if amounts else price * 10_000}
        for symbol in symbols for i, price in enumerate(prices, 1)
    ])


@pytest.mark.parametrize(("key", "prices", "threshold", "value"), [
    ("rapid_rise", [10.0, 10.1, 10.18], 0.018, 0.018),
    ("rapid_fall", [10.0, 9.91, 9.82], 0.018, 0.018),
    ("pullback", [10.0, 10.40, 10.18], 0.02, 0.0211538461538),
    ("rebound", [10.0, 9.80, 10.00], 0.02, 0.0204081632653),
])
def test_price_metrics(key, prices, threshold, value):
    result = intraday_monitor.preview(frame(prices), rule_for(key, threshold), HELD, DAY.date())
    assert result["hits"] == 1
    assert result["samples"][0]["value"] == pytest.approx(value)


def test_vwap_and_amount():
    crossing = rule_for("vwap_cross", 0.001, confirm_minutes=2)
    data = frame([10.1, 10.0, 10.2, 10.3])
    result = intraday_monitor.preview(data, crossing, HELD, DAY.date())
    assert result["hits"] == 1
    assert result["samples"][0]["anchor_price"] == pytest.approx(10.15)
    down = rule_for("vwap_cross", 0.001, direction="down")
    assert intraday_monitor.preview(data, down, HELD, DAY.date())["hits"] == 1
    volume = rule_for("volume_ratio", 2, window_minutes=3)
    result = intraday_monitor.preview(frame([10.0] * 8, [100.0] * 5 + [200.0] * 3), volume, HELD, DAY.date())
    assert result["hits"] == 1
    assert result["samples"][0]["value"] == 2
    assert result["samples"][0]["baseline_amount"] == 100


def test_missing_auction_and_lunch_do_not_form_a_window():
    bars = pl.concat([
        frame([10, 10, 10], start=DAY.replace(hour=11, minute=27)),
        frame([20, 20], start=DAY.replace(hour=13, minute=0)),
        frame([30, 40], start=DAY.replace(hour=14, minute=57)),
    ])
    result = intraday_monitor.preview(bars, rule_for(), HELD, DAY.date())
    assert result["minutes"] == 5
    assert result["hits"] == 0
    gap = frame([10, 10, 11]).filter(pl.col("datetime") != DAY + timedelta(minutes=2))
    assert intraday_monitor.preview(gap, rule_for(), HELD, DAY.date())["hits"] == 0


def test_personal_scope_api_and_live_deduplication(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(api, "cn_now", lambda: DAY.replace(hour=11, tzinfo=CN_TZ) + timedelta(days=1))
    for symbol in (FOCUSED, OUTSIDE):
        watchlist.add(symbol)
    watchlist.set_focus(FOCUSED, True)
    lots.save_one(tmp_path, {"id": "lot_test", "symbol": HELD, "qty": 100, "cost_price": 10})
    bars = frame([10.0, 10.0, 10.0, 10.30, 10.60], symbols=(HELD, FOCUSED, OUTSIDE))
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path), resolve_asset_type=lambda symbol: "stock",
        get_minute_for_backtest=lambda symbols, _days: bars.filter(pl.col("symbol").is_in(symbols)),
    )
    app = FastAPI()
    app.state.repo = repo
    app.include_router(api.router)
    client = TestClient(app)
    definition = rule_for()
    saved = client.post("/api/monitor-rules", json=definition)
    assert saved.status_code == 200, saved.text
    assert "pet_reaction" not in monitor_rules.load_one(tmp_path, definition["id"])["intraday"]
    configured = rule_for(pet_reaction="garden_sold_early")
    saved = client.post("/api/monitor-rules", json=configured)
    assert saved.status_code == 200, saved.text
    definition = monitor_rules.load_one(tmp_path, definition["id"])
    assert definition["intraday"]["pet_reaction"] == "garden_sold_early"
    invalid_reaction = client.post("/api/monitor-rules", json=rule_for(pet_reaction="unknown"))
    assert invalid_reaction.status_code == 400
    invalid = {"rule": definition, "symbol": OUTSIDE, "trade_date": DAY.date().isoformat()}
    assert client.post("/api/monitor-rules/intraday-preview", json=invalid).status_code == 400
    allowed = {**invalid, "symbol": HELD}
    assert client.post("/api/monitor-rules/intraday-preview", json=allowed).json()["hits"] == 1
    assert not (tmp_path / "user_data" / "alerts.jsonl").exists()

    targets = intraday_monitor.eligible_targets(repo, [definition])
    assert targets == {"rapid_rise": [HELD, FOCUSED]}
    service = intraday_monitor.MinuteMonitor()
    for offset in (1, 2, 3):
        assert service.evaluate(bars, [definition], targets, DAY + timedelta(minutes=offset)) == []
    events = service.evaluate(bars, [definition], targets, DAY + timedelta(minutes=4))
    assert {event["symbol"] for event in events} == {HELD, FOCUSED}
    assert len({event["monitor_signal"]["event_id"] for event in events}) == 2
    assert all(event["monitor_signal"]["parameters"]["pet_reaction"] == "garden_sold_early" for event in events)
    assert service.evaluate(bars, [definition], targets, DAY + timedelta(minutes=4, seconds=15)) == []
    assert service.evaluate(bars, [definition], targets, DAY + timedelta(minutes=5)) == []

    app.include_router(alerts.router)
    alert_store.append_many(tmp_path, [
        {**event, "ts": int(time.time() * 1000), "watch_roles": ["holdings" if event["symbol"] == HELD else "focused"]}
        for event in events
    ])
    response = client.get("/api/alerts", params={
        "source": "intraday", "type": "rapid_rise", "watch_role": "holdings",
        "trade_date": DAY.date().isoformat(), "symbol": HELD.split(".")[0],
    }).json()
    assert response["total"] == 1
    assert response["alerts"][0]["symbol"] == HELD
    assert response["alerts"][0]["monitor_signal"]["parameters"]["pet_reaction"] == "garden_sold_early"
    assert client.get("/api/alerts", params={"source": "intraday", "trade_date": "2026-12-08"}).json()["total"] == 0


def test_builtin_rules_cover_only_current_personal_targets(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    watchlist.add(FOCUSED)
    watchlist.add(OUTSIDE)
    watchlist.set_focus(FOCUSED, True)
    lots.save_one(tmp_path, {"id": "lot_test", "symbol": HELD, "qty": 100, "cost_price": 10})
    repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path), resolve_asset_type=lambda _: "stock")

    assert monitor_rules.seed_intraday_builtins(tmp_path) == 6
    rules = monitor_rules.load_all(tmp_path)
    assert {rule["intraday"]["metric"] for rule in rules} == set(metric.METRICS)
    for rule in rules:
        assert rule["builtin"] and rule["enabled"]
        assert rule["scope"] == rule["intraday"]["scope"] == "personal"
        assert rule["cooldown_seconds"] == 600
        assert rule["webhook_channels"] == [] and not rule["intraday"]["system_notify"]
    assert all(symbols == [HELD, FOCUSED] for symbols in intraday_monitor.eligible_targets(repo, rules).values())

    watchlist.set_focus(FOCUSED, False)
    assert all(symbols == [HELD] for symbols in intraday_monitor.eligible_targets(repo, rules).values())


def test_builtin_install_preserves_custom_rules_and_user_changes(tmp_path):
    custom = rule_for("rapid_rise", 0.025)
    monitor_rules.save_one(tmp_path, custom)
    original = monitor_rules.load_one(tmp_path, custom["id"])
    assert monitor_rules.seed_intraday_builtins(tmp_path) == 6
    assert monitor_rules.load_one(tmp_path, custom["id"]) == original

    rules = {rule["intraday"]["metric"]: rule for rule in monitor_rules.load_all(tmp_path) if rule.get("builtin")}
    assert not rules["rapid_rise"]["enabled"]
    edited = rules["rapid_fall"]
    edited["enabled"] = False
    edited["intraday"]["threshold"] = 0.032
    monitor_rules.save_one(tmp_path, edited)
    removed = rules["volume_ratio"]["id"]
    assert monitor_rules.delete_one(tmp_path, removed)

    assert monitor_rules.seed_intraday_builtins(tmp_path) == 0
    assert monitor_rules.load_one(tmp_path, edited["id"]) == edited
    assert monitor_rules.load_one(tmp_path, removed) is None
