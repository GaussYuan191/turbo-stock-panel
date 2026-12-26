"""Unit and API tests for the quant-watch backend extension."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.quant_watch import EXTENSION_API_VERSION, EXTENSION_ID, setup
from app.custom.quant_watch.engine import evaluate_symbol_history
from app.extensions.registry import BackendExtensionRegistrar


def _make_daily_rows(n: int = 80, *, breakout: bool = False, breakdown: bool = False, blowoff: bool = False):
    start = date(2026, 8, 1)
    rows = []
    for i in range(n):
        d = start + timedelta(days=i)
        if i < 65:
            c = 8.0 + i * 0.04
            o = c - 0.02
            h = c + 0.08
            low = c - 0.08
            v = 1000.0
            chg = 0.005
        else:
            c = 10.60 + (0.04 if i % 2 == 0 else -0.04)
            o = c - 0.01
            h = 10.70
            low = 10.50
            v = 1000.0
            chg = 0.004 if i % 2 == 0 else -0.004
        rows.append({
            "symbol": "000001.SZ",
            "date": d,
            "open": o,
            "high": h,
            "low": low,
            "close": c,
            "raw_close": c,
            "volume": v,
            "change_pct": chg,
            "consecutive_limit_ups": 0,
        })
    if breakout:
        rows[-1].update({
            "open": 10.65,
            "high": 11.10,
            "low": 10.62,
            "close": 11.05,
            "raw_close": 11.05,
            "volume": 2400.0,
            "change_pct": 0.042,
        })
    if breakdown:
        rows[-1].update({
            "open": 10.20,
            "high": 10.25,
            "low": 9.80,
            "close": 9.85,
            "raw_close": 9.85,
            "volume": 2200.0,
            "change_pct": -0.068,
        })
    if blowoff:
        rows[-1].update({
            "open": 13.10,
            "high": 13.50,
            "low": 12.60,
            "close": 12.75,
            "raw_close": 12.75,
            "volume": 3200.0,
            "change_pct": -0.025,
        })
    return rows


def test_quant_watch_insufficient_data_never_fakes_zero_score():
    res = evaluate_symbol_history(
        symbol="000001.SZ",
        name="平安银行",
        asset_type="stock",
        watch_roles=["focused"],
        qty=0,
        avg_cost=None,
        daily_rows=_make_daily_rows(10),
        minute_rows=[],
        quote={"symbol": "000001.SZ", "price": 10.0, "change_pct": 0.01, "quote_freshness": {"state": "live", "checked_at": 1}},
    )
    assert res["score"] is None
    assert res["verdict"] == "insufficient"
    assert res["minute_status"] == "unavailable"
    assert "intraday" in res["missing_dims"]


def test_quant_watch_breakout_breakdown_and_blowoff():
    bo = evaluate_symbol_history(
        symbol="000001.SZ",
        name="测试股",
        asset_type="stock",
        watch_roles=["focused"],
        qty=0,
        avg_cost=None,
        daily_rows=_make_daily_rows(80, breakout=True),
        minute_rows=[],
        quote={"symbol": "000001.SZ", "price": 11.05, "change_pct": 0.042, "quote_freshness": {"state": "live", "checked_at": 1}},
        today=date(2026, 12, 26),
    )
    assert bo["verdict"] == "buy"
    assert bo["score"] is not None and bo["score"] >= 70
    assert any(s["signal_id"] == "signal_qw_box_breakout" for s in bo["signals"])
    assert bo["change_pct"] == 0.042  # decimal ratio preserved

    bd = evaluate_symbol_history(
        symbol="000001.SZ",
        name="测试股",
        asset_type="stock",
        watch_roles=["holdings"],
        qty=100,
        avg_cost=10.80,
        daily_rows=_make_daily_rows(80, breakdown=True),
        minute_rows=[],
        quote={"symbol": "000001.SZ", "price": 9.85, "change_pct": -0.068, "quote_freshness": {"state": "live", "checked_at": 1}},
        today=date(2026, 12, 26),
    )
    assert bd["verdict"] in ("sell", "risk_warn")
    assert any(s["signal_id"] == "signal_qw_ma20_break" for s in bd["signals"])

    bl = evaluate_symbol_history(
        symbol="000001.SZ",
        name="测试股",
        asset_type="stock",
        watch_roles=["holdings"],
        qty=100,
        avg_cost=10.0,
        daily_rows=_make_daily_rows(80, blowoff=True),
        minute_rows=[],
        quote={"symbol": "000001.SZ", "price": 12.75, "change_pct": -0.025, "quote_freshness": {"state": "live", "checked_at": 1}},
        today=date(2026, 12, 26),
    )
    assert bl["verdict"] == "risk_warn"
    assert any(s["signal_id"] == "signal_qw_blowoff" for s in bl["signals"])


def test_quant_watch_intraday_vwap_cross_and_sparkline():
    base = datetime(2026, 12, 26, 9, 31)
    mins = []
    for i in range(10):
        px = 10.0 if i < 9 else 10.35
        mins.append({
            "datetime": base + timedelta(minutes=i),
            "close": px,
            "high": px,
            "low": px,
            "volume": 100.0,
            "amount": px * 10000.0,
        })
    res = evaluate_symbol_history(
        symbol="000001.SZ",
        name="测试股",
        asset_type="stock",
        watch_roles=["focused"],
        qty=0,
        avg_cost=None,
        daily_rows=_make_daily_rows(80, breakout=False),
        minute_rows=mins,
        quote={"symbol": "000001.SZ", "price": 10.35, "change_pct": 0.035, "quote_freshness": {"state": "live", "checked_at": 1}},
        today=date(2026, 12, 26),
    )
    assert res["minute_status"] == "ok"
    assert "intraday" not in res["missing_dims"]
    assert "intraday" in res["score_breakdown"]
    assert len(res["sparkline"]) == 10
    assert any(s["signal_id"] == "intraday_vwap_cross_up" for s in res["signals"])


def test_quant_watch_extension_api_contract(tmp_path: Path):
    del tmp_path
    pushed = []
    app = FastAPI()
    app.state.repo = None
    app.state.quote_service = SimpleNamespace(push_alerts=lambda evs: pushed.extend(evs))
    reg = BackendExtensionRegistrar(EXTENSION_ID, api_version=EXTENSION_API_VERSION)
    setup(reg)
    for r in reg.routers:
        app.include_router(r)
    client = TestClient(app)

    snap = client.get("/api/custom/quant-watch/snapshot?scope=personal")
    assert snap.status_code == 200
    body = snap.json()
    assert body["scope"] == "personal"
    assert "summary" in body and "items" in body and "signals" in body

    tp = client.post("/api/custom/quant-watch/test-pet", json={"symbol": "600519.SH", "action": "buy", "strength": 88})
    assert tp.status_code == 200
    assert tp.json()["ok"] is True
    assert len(pushed) == 1
    assert pushed[0]["source"] == "quant"


def test_collect_strategy_hits_inline_matrix_without_monitor_rules():
    from app.custom.quant_watch.engine import _collect_strategy_hits
    from app.strategy.engine import StrategyEngine

    builtin_dir = Path(__file__).resolve().parents[1] / "app" / "strategy" / "builtin"
    strategy_engine = StrategyEngine(strategy_dirs=[builtin_dir])
    rows = _make_daily_rows(80, breakout=True)
    hits = _collect_strategy_hits(
        monitor_engine=None,
        strategy_engine=strategy_engine,
        selected_ids=["quant_watch_resonance"],
        target_symbols={"000001.SZ"},
        daily_by_sym={"000001.SZ": rows},
        as_of="2026-12-26",
    )
    assert "000001.SZ" in hits
    assert hits["000001.SZ"][0]["strategy_id"] == "quant_watch_resonance"
    assert hits["000001.SZ"][0]["as_of"] == "2026-12-26"
