from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from threading import Barrier, Event
from time import monotonic, sleep
from unittest.mock import Mock

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import kline
from app.market_time import CN_TZ
from app.services import daily_bootstrap, kline_sync
from app.services.page_data import PageDataJobs
from app.tickflow.capabilities import CapabilitySet
from app.tickflow.repository import DataStore, KlineRepository

FIRST = date(2026, 11, 23)
LAST = date(2026, 11, 27)


def _daily(symbol, days, closes):
    return pl.DataFrame({
        "symbol": [symbol] * len(days), "date": days,
        "open": closes, "high": closes, "low": closes, "close": closes,
        "volume": [100.0] * len(days), "amount": [1000.0] * len(days),
    })


@pytest.fixture
def market(tmp_path, monkeypatch):
    repo = KlineRepository(DataStore(tmp_path))
    app = FastAPI()
    app.include_router(kline.router)
    app.state.repo = repo
    app.state.capabilities = CapabilitySet()
    monkeypatch.setattr(kline, "cn_today", lambda: date(2026, 11, 28))
    monkeypatch.setattr(daily_bootstrap, "cn_now", lambda: datetime(2026, 11, 28, 11, tzinfo=CN_TZ))
    monkeypatch.setattr(kline, "_compress_on", lambda _: False)
    return repo, TestClient(app)


@pytest.mark.parametrize(("asset", "symbol"), [("stock", "688120.SH"), ("etf", "510300.SH")])
def test_default_year_fills_internal_and_trailing_gaps_without_replacing_present_bars(market, monkeypatch, asset, symbol):
    repo, client = market
    second, third, fourth = (date(2026, 11, day) for day in (24, 25, 26))
    partial = _daily(symbol, [FIRST, third], [10.0, 12.0])
    catalog = pl.DataFrame({"symbol": [symbol], "name": ["标的"], "listing_date": [FIRST]})
    if asset == "etf":
        repo.save_etf_instruments(catalog)
    else:
        monkeypatch.setattr(repo, "get_instruments", lambda: catalog)
    monkeypatch.setattr(repo, "get_instruments_asset", lambda _: catalog)
    repo.append_daily_asset(asset, partial)
    repo.append_enriched_asset(asset, partial)
    incoming = _daily(symbol, [FIRST, second, third, fourth, LAST], [99.0, 11.0, 98.0, 13.0, 14.0])
    fetch = Mock(side_effect=lambda *a, **kw: iter([incoming]))
    monkeypatch.setattr(kline_sync, "iter_daily_frames", fetch)
    monkeypatch.setattr(kline_sync, "fetch_adj_factor_single", lambda *a, **kw: pl.DataFrame())

    res = client.get("/api/kline/daily", params={"symbol": symbol})
    assert res.status_code == 200
    rows = res.json()["rows"]
    assert [(row["date"], row["close"]) for row in rows] == [
        (str(day), close) for day, close in zip((FIRST, second, third, fourth, LAST), (10, 11, 12, 13, 14), strict=True)
    ]
    assert fetch.call_args.kwargs["start_time"].date() == date(2025, 11, 28)
    assert fetch.call_args.kwargs["end_time"].date() == LAST
    assert client.get("/api/kline/daily", params={"symbol": symbol}).json()["rows"][-1]["date"] == str(LAST)
    fetch.assert_called_once()


def test_failed_backfill_keeps_existing_bars(market, monkeypatch):
    repo, client = market
    symbol = "688120.SH"
    repo.append_enriched(_daily(symbol, [FIRST], [10.0]))
    monkeypatch.setattr(kline_sync, "iter_daily_frames", Mock(side_effect=RuntimeError("provider is down")))
    result = client.get("/api/kline/daily", params={"symbol": symbol}).json()
    assert result["history_incomplete"]
    assert [(row["date"], row["close"]) for row in result["rows"]] == [(str(FIRST), 10)]


def test_background_chart_returns_cached_rows_and_fetches_only_the_gap(market, monkeypatch):
    repo, client = market
    symbol = "688120.SH"
    gap = date(2026, 11, 24)
    existing = _daily(symbol, [FIRST, date(2026, 11, 25), date(2026, 11, 26), LAST], [10.0] * 4)
    repo.append_daily(existing)
    repo.append_enriched(existing)
    entered, release = Event(), Event()

    def pull(symbols, _capset, *, start_time, end_time, **options):
        assert symbols == [symbol]
        assert start_time.date() == end_time.date() == gap
        entered.set()
        assert release.wait(5)
        yield _daily(symbol, [gap], [11.0])

    provider = Mock(side_effect=pull)
    monkeypatch.setattr(kline_sync, "iter_daily_frames", provider)
    monkeypatch.setattr(kline_sync, "fetch_adj_factor_single", lambda *a, **kw: pl.DataFrame())
    jobs = PageDataJobs()
    client.app.state.page_data_jobs = jobs
    params = {"symbol": symbol, "start_date": str(FIRST), "end_date": str(LAST), "background": True}
    try:
        response = client.get("/api/kline/daily", params=params).json()
        assert response["preparation"] == "loading"
        assert [row["date"] for row in response["rows"]] == [str(day) for day in existing["date"]]
        assert entered.wait(2)
        assert client.get("/api/kline/daily", params=params).json()["preparation"] == "loading"
        release.set()
        deadline = monotonic() + 5
        while monotonic() < deadline:
            rows = client.get("/api/kline/daily", params=params).json()["rows"]
            if len(rows) == 5:
                break
            sleep(0.02)
        assert rows[1]["date"] == str(gap) and rows[1]["close"] == 11.0
        provider.assert_called_once()
    finally:
        release.set()
        jobs.close()


def test_explicit_deep_history_backfills_even_when_recent_history_is_complete(market, monkeypatch):
    repo, client = market
    symbol = "688120.SH"
    start = date(2018, 1, 1)
    catalog = pl.DataFrame({"symbol": [symbol], "name": ["标的"], "listing_date": [date(2017, 1, 1)]})
    monkeypatch.setattr(repo, "get_instruments", lambda: catalog)
    monkeypatch.setattr(repo, "get_instruments_asset", lambda _: catalog)
    recent = _daily(symbol, [FIRST, LAST], [10.0, 12.0])
    repo.append_daily_asset("stock", recent)
    repo.append_enriched_asset("stock", recent)
    # 最近一年的交易日完整，但 2018 年历史缺失。
    monkeypatch.setattr(daily_bootstrap, "_sessions", lambda venue, year: frozenset([FIRST, LAST]) if year == 2026 else frozenset())
    incoming = _daily(symbol, [date(2018, 1, 2), FIRST, LAST], [8.0, 99.0, 99.0])
    fetch = Mock(side_effect=lambda *args, **kwargs: iter([incoming]))
    monkeypatch.setattr(kline_sync, "iter_daily_frames", fetch)
    monkeypatch.setattr(kline_sync, "fetch_adj_factor_single", lambda *args, **kwargs: pl.DataFrame())
    result = client.get('/api/kline/daily', params={'symbol': symbol, 'start_date': str(start)}).json()
    assert result['rows'][0]['date'] == '2018-01-02'
    assert result['rows'][-1]['close'] == 12.0
    assert fetch.call_args.kwargs['start_time'].date() == start


def test_deep_history_does_not_fetch_before_listing_or_for_short_opening_gap(monkeypatch):
    monkeypatch.setattr(daily_bootstrap, 'cn_now', lambda: datetime(2026, 11, 28, 11, tzinfo=CN_TZ))
    monkeypatch.setattr(daily_bootstrap, '_sessions', lambda venue, year: frozenset())
    symbol = '688120.SH'
    repo = Mock()
    repo.get_instruments_asset.return_value = pl.DataFrame({'symbol': [symbol], 'listing_date': [date(2025, 1, 1)]})
    existing = pl.DataFrame({'date': [date(2025, 1, 2), LAST]})
    assert not daily_bootstrap.needs_history(repo, symbol, 'stock', existing, date(2018, 1, 1), LAST)


def test_index_deep_history_detects_missing_early_years(monkeypatch):
    monkeypatch.setattr(daily_bootstrap, 'cn_now', lambda: datetime(2026, 11, 28, 11, tzinfo=CN_TZ))
    repo = Mock()
    repo.get_instruments_asset.return_value = pl.DataFrame()
    existing = pl.DataFrame({'date': [date(2022, 1, 4), LAST]})
    assert daily_bootstrap.needs_history(repo, '000001.SH', 'index', existing, date(2018, 1, 1), LAST)


def test_concurrent_etf_backfills_share_partitions_without_losing_rows(market, monkeypatch):
    repo, client = market
    symbols = ("510300.SH", "159915.SZ")
    repo.save_etf_instruments(pl.DataFrame({"symbol": symbols, "name": ["ETF 一", "ETF 二"]}))
    barrier = Barrier(len(symbols))

    def fetch(requested, *args, **kwargs):
        barrier.wait(timeout=5)
        yield _daily(requested[0], [FIRST, LAST], [10.0, 11.0])

    monkeypatch.setattr(kline_sync, "iter_daily_frames", fetch)
    monkeypatch.setattr(kline_sync, "fetch_adj_factor_single", lambda *a, **kw: pl.DataFrame())
    with ThreadPoolExecutor(len(symbols)) as pool:
        responses = list(pool.map(lambda symbol: client.get("/api/kline/daily", params={"symbol": symbol}), symbols))

    assert [response.status_code for response in responses] == [200, 200]
    assert [len(response.json()["rows"]) for response in responses] == [2, 2]
    for name in ("kline_etf_daily", "kline_etf_enriched"):
        part = repo.store.data_dir / name / f"date={LAST}" / "part.parquet"
        assert set(pl.read_parquet(part)["symbol"]) == set(symbols)


def test_calendar_ignores_holidays_and_pre_listing_sessions():
    symbol = "688120.SH"
    listing = date(2026, 9, 24)
    catalog = pl.DataFrame({"symbol": [symbol], "listing_date": [listing]})
    repo = Mock()
    repo.get_instruments_asset.return_value = catalog
    prices = pl.DataFrame({"date": [listing, *[date(2026, 9, day) for day in (28, 29, 30)]]})
    assert not daily_bootstrap.needs_history(repo, symbol, "stock", prices, date(2026, 9, 21), date(2026, 10, 7))


@pytest.mark.parametrize(("asset", "symbol"), [("stock", "688120.SH"), ("etf", "510300.SH")])
def test_historical_single_chart_uses_real_five_minute_bars_for_same_day(market, monkeypatch, asset, symbol):
    repo, client = market
    target = date(2026, 11, 26)
    if asset == "etf":
        repo.save_etf_instruments(pl.DataFrame({"symbol": [symbol], "name": ["ETF"]}))
    frame = pl.DataFrame({"datetime": [datetime(2026, 11, 26, 9, 35)], "close": [10.0]})
    fetch = Mock(side_effect=[pl.DataFrame(), frame])
    monkeypatch.setattr(kline_sync, "fetch_minute_single", fetch)
    monkeypatch.setattr(kline_sync, "historical_minute_chart_frequency", lambda _: "5m")
    result = client.get("/api/kline/minute", params={"symbol": symbol, "date": str(target)}).json()
    assert result["date"] == str(target)
    assert result["asset_type"] == asset and result["frequency"] == "5m"
    assert result["rows"][0]["datetime"] == "2026-11-26T09:35:00"
    assert [call.args[1] for call in fetch.call_args_list] == [target, target]
    assert fetch.call_args.kwargs["freq"] == "5m"


def test_explicit_retry_uses_archive_for_selected_day_and_preserves_raw_volume(market, monkeypatch):
    _, client = market
    symbol, target = "002436.SZ", date(2026, 10, 15)
    frame = pl.DataFrame({"datetime": [datetime(2026, 10, 15, 9, 35)], "close": [37.1], "volume": [146331.34]})
    fetch = Mock(return_value=pl.DataFrame())
    archived = Mock(return_value=frame)
    monkeypatch.setattr(kline_sync, "fetch_minute_single", fetch)
    monkeypatch.setattr(kline_sync, "historical_minute_chart_frequency", lambda _: "5m")
    monkeypatch.setattr(kline_sync, "fetch_archived_chart_minute", archived)
    result = client.get("/api/kline/minute", params={"symbol": symbol, "date": str(target), "refresh": True}).json()
    assert result["date"] == str(target) and result["frequency"] == "5m"
    assert result["provider"] == "BaoStock"
    assert result["rows"][0]["volume"] == 146331.34
    archived.assert_called_once_with(symbol, target, refresh=True)
    assert [call.args[1] for call in fetch.call_args_list] == [target, target]
    assert all(call.kwargs["refresh"] for call in fetch.call_args_list)


def test_ensure_history_raises_when_one_of_multiple_windows_fails(market, monkeypatch):
    from app.data_providers.base import ProviderRequestError

    repo, _ = market
    symbol = "688120.SH"
    day2, day3, day4 = (date(2026, 11, day) for day in (24, 25, 26))
    existing = _daily(symbol, [day3], [12.0])
    catalog = pl.DataFrame({"symbol": [symbol], "name": ["标的"], "listing_date": [FIRST]})
    monkeypatch.setattr(repo, "get_instruments", lambda: catalog)
    monkeypatch.setattr(repo, "get_instruments_asset", lambda _: catalog)
    repo.append_daily_asset("stock", existing)
    repo.append_enriched_asset("stock", existing)

    calls = []

    def fetch(_symbols, _capset, *, start_time, end_time, **_kw):
        calls.append((start_time.date(), end_time.date()))
        if start_time.date() == FIRST:
            yield _daily(symbol, [FIRST, day2], [10.0, 11.0])
        else:
            raise ProviderRequestError("window 2 failed")

    monkeypatch.setattr(kline_sync, "iter_daily_frames", fetch)
    monkeypatch.setattr(kline_sync, "fetch_adj_factor_single", lambda *a, **kw: pl.DataFrame())
    with pytest.raises(ProviderRequestError, match="window 2 failed"):
        daily_bootstrap.ensure_history(repo, CapabilitySet(), symbol, "stock", FIRST, LAST, missing_only=True)
    assert calls == [(FIRST, day2), (day4, LAST)]
    saved = repo.get_daily_asset("stock", symbol, FIRST, LAST, refresh_latest=False)
    assert set(saved["date"].to_list()) == {FIRST, day2, day3}
