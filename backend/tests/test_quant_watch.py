"""Unit and API tests for the quant-watch backend extension."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest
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


def _inline_stock_breadth(day, n=24, above=20):
    return pl.DataFrame({
        "symbol": [f"{i + 500000:06d}.SH" for i in range(n)],
        "date": [day] * n,
        "close": [12. if i < above else 8. for i in range(n)],
        "ma20": [10.] * n,
        "volume": [100.] * n,
    })


def _inline_watch_engine():
    from app.strategy.engine import StrategyEngine

    return StrategyEngine(strategy_dirs=[Path(__file__).resolve().parents[1] / "app" / "strategy" / "builtin"])


def _inline_repo(page, *, saved=None, signal_day=None):
    calls = []
    observed_day = signal_day or (page["date"][0] if page is not None and not page.is_empty() else None)

    def latest(asset_type, refresh):
        assert asset_type == "stock" and refresh is False
        return page, observed_day

    def read(start, end, columns, *, asset_type):
        calls.append((start, end, columns, asset_type))
        if saved is not None:
            return saved
        return page.select("symbol", "date", "close", "volume") if page is not None else None

    return SimpleNamespace(get_enriched_latest_asset=latest, get_persisted_enriched_range=read), calls


def test_collect_strategy_hits_inline_matrix_without_monitor_rules():
    from app.custom.quant_watch.engine import _collect_strategy_hits

    rows = _make_daily_rows(80, breakout=True)
    signal_day = rows[-1]["date"]
    repo, calls = _inline_repo(_inline_stock_breadth(signal_day))
    notes = []
    hits = _collect_strategy_hits(
        monitor_engine=None,
        strategy_engine=_inline_watch_engine(),
        selected_ids=["quant_watch_resonance"],
        target_symbols={"000001.SZ"},
        daily_by_sym={"000001.SZ": rows},
        as_of=signal_day.isoformat(),
        repo=repo,
        evaluation_notes=notes,
    )
    assert "000001.SZ" in hits
    assert hits["000001.SZ"][0]["strategy_id"] == "quant_watch_resonance"
    assert hits["000001.SZ"][0]["as_of"] == signal_day.isoformat()
    assert len(calls) == 1
    assert calls[0] == (signal_day, signal_day, ["symbol", "date", "close", "volume", "quote_ts"], "stock")
    assert "20/24" in notes[0]  # Independent, not 1/1 personal assets.


@pytest.mark.parametrize("condition", ["missing", "small", "weak", "stale", "future", "duplicate", "suspended", "bad-ma"])
def test_inline_market_breadth_fails_closed_independently_of_a_large_watchlist(condition):
    from app.custom.quant_watch.engine import _collect_strategy_hits

    rows = _make_daily_rows(80, breakout=True)
    day = rows[-1]["date"]
    page = _inline_stock_breadth(day)
    if condition == "missing":
        page = None
    elif condition == "small":
        page = page.head(19)
    elif condition == "weak":
        page = _inline_stock_breadth(day, above=0)
    elif condition == "stale":
        page = page.with_columns(pl.lit(day - timedelta(days=1)).alias("date"))
    elif condition == "future":
        page = page.with_columns(pl.lit(day + timedelta(days=1)).alias("date"))
    elif condition == "duplicate":
        page = pl.concat([page.head(19), page.head(6)])
    elif condition in ("suspended", "bad-ma"):
        col = "volume" if condition == "suspended" else "ma20"
        page = page.with_columns(pl.lit(0.).alias(col))
    repo, calls = _inline_repo(page, signal_day=day)
    # All 24 watched stocks individually satisfy the breakout; personal-pool
    # breadth is 100% but must never grant market-wide confirmation.
    targets = {f"{i+1:06d}.SZ" for i in range(24)}
    notes = []
    hits = _collect_strategy_hits(
        None, _inline_watch_engine(), ["quant_watch_resonance"], targets,
        {s: [dict(r, symbol=s) for r in rows] for s in targets},
        as_of=day.isoformat(), repo=repo, evaluation_notes=notes,
    )
    assert hits == {}
    assert len(calls) == (0 if condition == "missing" else 1)
    if condition == "weak":
        assert "0/24" in notes[0]
    else:
        assert "市场宽度数据不足" in notes[0]


def test_inline_does_not_use_unfinished_current_bar_or_wrong_day_reference():
    from app.custom.quant_watch.engine import _collect_strategy_hits

    rows = _make_daily_rows(80, breakout=True)
    day = rows[-1]["date"]
    earlier = rows[-2]["date"]
    repo, calls = _inline_repo(_inline_stock_breadth(day))  # current day is not complete
    notes = []
    assert _collect_strategy_hits(
        None, _inline_watch_engine(), ["quant_watch_resonance"], {"000001.SZ"},
        {"000001.SZ": rows}, as_of=day.isoformat(), repo=repo,
        completed_through=earlier, evaluation_notes=notes,
    ) == {}
    assert calls == []  # future cache rejected before a partition read
    assert earlier.isoformat() in notes[0] and "市场宽度数据不足" in notes[0]


def test_breadth_reference_only_applies_to_observed_session():
    from dataclasses import replace

    import numpy as np

    from app.backtest.matrix import build_market_data_matrix
    from app.strategy.builtin._tech_helpers import market_breadth_above_ma

    rows = _make_daily_rows(80, breakout=True)
    market = build_market_data_matrix(pl.DataFrame(rows))
    baseline = market_breadth_above_ma(market, 20)
    assert np.isnan(baseline).all()
    reference = replace(market, watch_market_breadth_ma20=(rows[-1]["date"].isoformat(), 12, 24))
    actual = market_breadth_above_ma(reference, 20)
    assert np.isnan(actual[:-1]).all() and actual[-1, 0] == .5



def test_market_reference_rejects_warm_cache_inconsistent_with_persisted_or_intraday():
    from app.custom.quant_watch.engine import _watch_breadth_ma20
    from app.market_time import CN_TZ

    day = date(2026, 12, 25)
    page = _inline_stock_breadth(day)
    saved = page.select("symbol", "date", "close", "volume")
    # Correct canonical storage never needs ma20.
    assert _watch_breadth_ma20(_inline_repo(page, saved=saved)[0], day) == (20, 24)
    assert _watch_breadth_ma20(
        _inline_repo(page, saved=saved.with_columns((pl.col("close") + .05).alias("close")))[0],
        day,
    ) == (0, 0)
    intraday = int(datetime(2026, 12, 25, 11, 30, tzinfo=CN_TZ).timestamp() * 1000)
    assert _watch_breadth_ma20(
        _inline_repo(page.with_columns(pl.lit(intraday).alias("quote_ts")), saved=saved)[0], day
    ) == (0, 0)
    closing = int(datetime(2026, 12, 25, 15, 0, tzinfo=CN_TZ).timestamp() * 1000)
    assert _watch_breadth_ma20(
        _inline_repo(page.with_columns(pl.lit(closing).alias("quote_ts")), saved=saved)[0], day
    ) == (20, 24)



def test_watch_daily_history_reads_standard_storage_without_change_pct(tmp_path, monkeypatch):
    import duckdb

    from app.custom.quant_watch import engine

    rows = _make_daily_rows(80, breakout=True)
    today = rows[-1]["date"]
    # Different raw/adjusted prices around a corporate action: strategy change
    # is derived from the continuous adjusted "close" like indicator pipeline.
    rows[-1]["raw_close"] = 6.0
    frame = pl.DataFrame(rows).drop("change_pct")
    part = tmp_path / "standard.parquet"
    frame.write_parquet(part)
    monkeypatch.setattr(engine, "cn_today", lambda: today)
    db = duckdb.connect()
    try:
        db.read_parquet(str(part)).create_view("kline_enriched")
        repo = SimpleNamespace(execute_all=lambda sql, params: db.execute(sql, params).fetchall())
        result = engine._collect_daily_rows_batch(repo, ["000001.SZ"])
    finally:
        db.close()
    actual = result["000001.SZ"]
    assert len(actual) == len(rows)
    assert actual[0]["change_pct"] is None
    assert actual[-1]["change_pct"] == pytest.approx(rows[-1]["close"] / rows[-2]["close"] - 1)
    assert actual[-1]["raw_close"] == 6.0


@pytest.mark.parametrize("stamp_kind,expected", [
    ("legacy-missing", (20, 24)),
    ("null", (20, 24)),
    ("closing", (20, 24)),
    ("partial", (0, 0)),
    ("future", (0, 0)),
    ("malformed", (0, 0)),
])
def test_market_reference_checks_persisted_quote_time_even_when_cache_prices_match(tmp_path, stamp_kind, expected):
    from app.custom.quant_watch.engine import _watch_breadth_ma20
    from app.market_time import CN_TZ
    from app.tickflow.repository import KlineRepository

    day = date(2026, 12, 25)
    close_ts = int(datetime(2026, 12, 25, 15, tzinfo=CN_TZ).timestamp() * 1000)
    page = _inline_stock_breadth(day).with_columns(pl.lit(close_ts).alias("quote_ts"))
    saved = page.select("symbol", "date", "close", "volume")
    stamps = {
        "null": None,
        "closing": close_ts,
        "partial": close_ts - 4 * 60 * 60 * 1000,
        "future": close_ts + 24 * 60 * 60 * 1000,
        "malformed": "unknown",
    }
    if stamp_kind in stamps:
        stamp = pl.lit(stamps[stamp_kind])
        if stamp_kind != "malformed":
            stamp = stamp.cast(pl.Int64)
        saved = saved.with_columns(stamp.alias("quote_ts"))
    part = tmp_path / "kline_daily_enriched" / f"date={day}"
    part.mkdir(parents=True)
    saved.write_parquet(part / "part.parquet")
    repo = KlineRepository.__new__(KlineRepository)
    repo.store = SimpleNamespace(data_dir=tmp_path)
    repo._enriched_cache = page
    repo._enriched_cache_date = day
    repo.get_enriched_generation_snapshot = lambda _: SimpleNamespace(through=lambda end: "stable")
    assert _watch_breadth_ma20(repo, day) == expected
