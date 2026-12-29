"""Phase 1 regression tests: default full scope, lightweight cold start, persist_paused, live overlays."""
from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import polars as pl
import pytest

from app.market_time import CN_TZ
from app.services import (
    auto_bootstrap,
    index_sync,
    market_overview_builder,
    page_quotes,
    preferences,
)
from app.services.index_const import CORE_INDEX_SYMBOLS
from app.services.quote_freshness import QuoteFreshness
from app.services.quote_service import QuoteService
from app.services.watchlist_quotes import read_symbol_quotes


@pytest.fixture()
def _isolated_prefs(tmp_path, monkeypatch):
    path = tmp_path / "preferences.json"
    monkeypatch.setattr(preferences, "_path", lambda: path)
    preferences._invalidate_cache()
    yield path
    preferences._invalidate_cache()


def test_default_data_and_realtime_scopes_all_enabled(_isolated_prefs):
    assert preferences.get_pipeline_pull_a_share() is True
    assert preferences.get_pipeline_pull_index() is True
    assert preferences.get_pipeline_pull_etf() is True
    assert preferences.get_realtime_pull_stock() is True
    assert preferences.get_realtime_pull_etf() is True


def test_auto_bootstrap_default_is_lightweight(tmp_path, monkeypatch):
    monkeypatch.setattr(auto_bootstrap, "_daily_source_usable", lambda _c: True)
    monkeypatch.setattr(auto_bootstrap, "_financial_source_usable", lambda _c: True)
    monkeypatch.setattr(preferences, "get_pipeline_pull_index", lambda: True)
    monkeypatch.setattr(preferences, "get_pipeline_pull_etf", lambda: True)

    calls: list[tuple[str, object]] = []
    monkeypatch.setattr(
        index_sync,
        "sync_index_instruments",
        lambda *_a, **_kw: (calls.append(("idx_inst", None)) or 10),
    )
    monkeypatch.setattr(
        index_sync,
        "sync_etf_instruments",
        lambda *_a, **_kw: (calls.append(("etf_inst", None)) or 20),
    )
    monkeypatch.setattr(
        index_sync,
        "sync_and_persist_index_daily",
        lambda *_a, **kw: (calls.append(("idx_daily", kw.get("symbols_override"))) or 30),
    )
    monkeypatch.setattr(
        auto_bootstrap,
        "_run_tracked_pipeline",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("default cold start must not run full pipeline")),
    )

    good_stock = pl.DataFrame({
        "symbol": [f"{i:06d}.SZ" for i in range(120)],
        "listing_date": ["2020-01-01"] * 120,
        "float_shares": [1e8] * 120,
    })
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_instruments=lambda: good_stock,
        get_index_instruments=lambda: pl.DataFrame(),
        get_etf_instruments=lambda: pl.DataFrame(),
        refresh_index_views=lambda: None,
        refresh_cache=lambda: None,
    )
    fs = MagicMock()
    state = SimpleNamespace(repo=repo, capabilities=SimpleNamespace(), financial_scheduler=fs)

    actions = auto_bootstrap.run_auto_bootstrap(state)
    assert actions["index_instruments"] is True
    assert actions["etf_instruments"] is True
    assert actions["index"] is True
    assert actions["pipeline"] is False
    assert actions["financials"] is False
    fs.ensure_missing_tables.assert_not_called()
    idx_daily_calls = [payload for kind, payload in calls if kind == "idx_daily"]
    assert idx_daily_calls == [list(CORE_INDEX_SYMBOLS)]


def test_persist_paused_refcount_and_keeps_live_cache_and_sse(monkeypatch):
    qs = QuoteService()
    assert not qs.is_persist_paused()
    with qs.persist_paused(("stock",)):
        assert qs.is_persist_paused("stock")
        assert not qs.is_persist_paused("etf")
        with qs.persist_paused(("stock", "etf")):
            assert qs.is_persist_paused("stock")
            assert qs.is_persist_paused("etf")
        assert qs.is_persist_paused("stock")
        assert not qs.is_persist_paused("etf")
    assert not qs.is_persist_paused()

    writes: list[str] = []
    broadcasts: list[int] = []
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=None),
        get_index_symbol_set=lambda: {"000001.SH"},
        get_etf_instruments=lambda: pl.DataFrame({"symbol": ["510300.SH"]}),
        flush_live_daily=lambda *_a, **_kw: writes.append("stock_daily"),
        merge_live_daily_asset=lambda asset, *_a, **_kw: writes.append(f"{asset}_daily"),
        flush_live_daily_asset=lambda asset, *_a, **_kw: writes.append(f"{asset}_daily"),
    )
    qs.set_repo(repo)
    monkeypatch.setattr(qs, "_flush_live_enriched", lambda _d, _e=None, asset_type="stock", merge=False: writes.append(f"{asset_type}_enr"))
    monkeypatch.setattr(qs, "_broadcast_quote_updated", lambda: broadcasts.append(1))
    monkeypatch.setattr("app.services.quote_service._persist_last_fetch", lambda _ts: None)

    now = datetime(2026, 12, 29, 10, 30, tzinfo=CN_TZ)
    # Persist only quotes from today's Shanghai session, even when CI runs on a later day.
    monkeypatch.setattr("app.services.quote_service.cn_today", lambda: now.date())
    ts_ms = int(now.timestamp() * 1000)
    records = [
        {"symbol": "600519.SH", "name": "贵州茅台", "last_price": 1500.0, "prev_close": 1480.0, "volume": 1000.0, "amount": 1.5e8, "change_pct": 0.0135, "change_amount": 20.0, "timestamp": ts_ms},
        {"symbol": "510300.SH", "name": "沪深300ETF", "last_price": 4.2, "prev_close": 4.1, "volume": 5000.0, "amount": 2.1e7, "change_pct": 0.0244, "change_amount": 0.1, "timestamp": ts_ms},
        {"symbol": "000001.SH", "name": "上证指数", "last_price": 3400.0, "prev_close": 3380.0, "volume": 1e6, "amount": 5e11, "change_pct": 0.0059, "change_amount": 20.0, "timestamp": ts_ms},
    ]

    with qs.persist_paused(("stock",)):
        snapshot = qs._process_full_market_records(records, t0=0.0, now_ts=1.0)

    assert snapshot is None
    assert broadcasts == [1]
    assert "stock_daily" not in writes
    assert "stock_enr" not in writes
    assert "etf_daily" in writes
    assert "index_daily" in writes
    live = qs.get_live_quotes(["600519.SH", "510300.SH"])
    assert live["600519.SH"]["last_price"] == 1500.0
    assert live["600519.SH"]["change_pct"] == pytest.approx(0.0135)
    assert live["510300.SH"]["last_price"] == 4.2


def test_watchlist_and_overview_read_live_cache_when_disk_enriched_is_empty(tmp_path):
    now = datetime(2026, 12, 29, 10, 30, tzinfo=CN_TZ)
    ts_ms = int(now.timestamp() * 1000)
    qs = QuoteService()
    qs._update_live_quotes_cache(
        {
            "stock": [
                {
                    "symbol": "600519.SH", "name": "贵州茅台", "last_price": 1500.0,
                    "prev_close": 1480.0, "open": 1490.0, "high": 1505.0, "low": 1485.0,
                    "volume": 1000.0, "amount": 1.5e8, "change_pct": 0.0135, "change_amount": 20.0,
                    "turnover_rate": 0.5, "timestamp": ts_ms,
                },
                {
                    "symbol": "000001.SZ", "name": "平安银行", "last_price": 11.0,
                    "prev_close": 11.2, "open": 11.1, "high": 11.2, "low": 10.9,
                    "volume": 2000.0, "amount": 2.2e7, "change_pct": -0.0179, "change_amount": -0.2,
                    "turnover_rate": 0.8, "timestamp": ts_ms,
                },
            ],
            "etf": [
                {
                    "symbol": "510300.SH", "name": "沪深300ETF", "last_price": 4.2,
                    "prev_close": 4.1, "volume": 5000.0, "amount": 2.1e7,
                    "change_pct": 0.0244, "change_amount": 0.1, "timestamp": ts_ms,
                },
            ],
        },
        ts_ms,
    )
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_index_symbol_set=lambda: {"000001.SH"},
        get_etf_symbol_set=lambda: {"510300.SH"},
        get_name_map=lambda _s=None: {"600519.SH": "贵州茅台", "510300.SH": "沪深300ETF"},
        get_enriched_latest=lambda **_kw: (pl.DataFrame(), None),
        get_enriched_latest_asset=lambda *_a, **_kw: (pl.DataFrame(), None),
        enriched_latest_date=lambda *_a, **_kw: None,
        get_prepared_daily=lambda *_a, **_kw: pl.DataFrame(),
        execute_all=lambda *_a, **_kw: [],
    )
    quotes = read_symbol_quotes(repo, qs, ["600519.SH", "510300.SH"], QuoteFreshness(now=now, trading=True))
    by_sym = {q["symbol"]: q for q in quotes}
    assert by_sym["600519.SH"]["price"] == 1500.0
    assert by_sym["600519.SH"]["quote_freshness"]["state"] == "live"
    assert by_sym["510300.SH"]["price"] == 4.2
    assert by_sym["510300.SH"]["quote_freshness"]["state"] == "live"

    overview = market_overview_builder.build_market_overview(repo, qs, None, as_of=None)
    assert overview["as_of"] == date(2026, 12, 29).isoformat()
    assert overview["breadth"]["total"] == 2
    assert overview["breadth"]["up"] == 1
    assert overview["breadth"]["down"] == 1


def test_page_quotes_takes_over_when_quote_service_stopped_or_paused(tmp_path, monkeypatch):
    now = datetime(2026, 12, 29, 10, 30, tzinfo=CN_TZ)
    ts_ms = int(now.timestamp() * 1000)
    monkeypatch.setattr(page_quotes, "cn_now", lambda: now)
    monkeypatch.setattr(page_quotes, "in_continuous_session", lambda: True)
    monkeypatch.setattr(page_quotes.preferences, "get_realtime_data_provider", lambda: "test")
    monkeypatch.setattr(page_quotes.custom, "provider_has_dataset", lambda *_: True)
    fetch = MagicMock(return_value=[{"symbol": "600000.SH", "last_price": 10.5, "timestamp": ts_ms}])
    monkeypatch.setattr(page_quotes.custom, "get_provider", lambda _: SimpleNamespace(get_realtime_symbols=fetch))

    class _SyncJobs:
        stopping = SimpleNamespace(is_set=lambda: False)

        def request(self, _key, work, **_kw):
            return "ready" if work() else "retrying"

    pq = page_quotes.PageQuotes(tmp_path)
    stopped_qs = SimpleNamespace(realtime_mode=lambda: "full_market", _running=False, is_paused=lambda: False)
    state_stopped = SimpleNamespace(page_data_jobs=_SyncJobs(), quote_service=stopped_qs)
    assert pq.prepare(state_stopped, "stock", ["600000.SH"]) == "ready"
    assert fetch.call_count == 1

    running_qs = SimpleNamespace(realtime_mode=lambda: "full_market", _running=True, is_paused=lambda: False)
    state_running = SimpleNamespace(page_data_jobs=_SyncJobs(), quote_service=running_qs)
    assert pq.prepare(state_running, "stock", ["600519.SH"]) == "ready"
    assert fetch.call_count == 1
