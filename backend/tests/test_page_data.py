from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl

from app.market_time import CN_TZ
from app.services import chart_minute, page_quotes
from app.services.page_data import _prepare_screener


class ImmediateJobs:
    stopping = Mock()

    def __init__(self):
        self.stopping.is_set.return_value = False

    def request(self, key, work, **_options):
        return "ready" if work() else "retrying"


def _minute_rows(stamps):
    return pl.DataFrame({
        "symbol": ["600000.SH"] * len(stamps), "datetime": stamps,
        **{column: [10.0] * len(stamps) for column in ("open", "high", "low", "close", "volume", "amount")},
    })


def test_chart_minute_reuses_finalized_fallback_after_restart(tmp_path, monkeypatch):
    day = date(2026, 11, 26)
    starts = [datetime.combine(day, clock) for clock in (time(9, 31), time(13, 1))]
    frame = _minute_rows([first + timedelta(minutes=offset) for first in starts for offset in range(120)])
    fetch = Mock(return_value=frame)
    monkeypatch.setattr(chart_minute, "cn_now", lambda: datetime(2026, 11, 27, 16, tzinfo=CN_TZ))
    monkeypatch.setattr(chart_minute.kline_sync, "fetch_minute_single", fetch)
    state = SimpleNamespace(repo=SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path)),
                            capabilities=None, page_data_jobs=ImmediateJobs())
    options = {"raw_basis": False}
    chart_minute.read_or_prepare(state, "600000.SH", "stock", day, pl.DataFrame(), **options)
    state.page_data_jobs = ImmediateJobs()
    bars, frequency, _, status = chart_minute.read_or_prepare(state, "600000.SH", "stock", day, pl.DataFrame(), **options)
    fetch.assert_called_once()
    assert frequency == "1m" and status == "ready"
    assert bars.select(frame.columns).equals(frame)
    assert not (tmp_path / "kline_minute").exists()


def test_chart_minute_prepares_morning_bars_during_lunch(tmp_path, monkeypatch):
    day = date(2026, 11, 26)
    first = datetime.combine(day, time(9, 31))
    frame = _minute_rows([first + timedelta(minutes=offset) for offset in range(120)])
    fetch = Mock(return_value=frame)
    monkeypatch.setattr(chart_minute, "cn_now", lambda: datetime.combine(day, time(12), CN_TZ))
    monkeypatch.setattr(chart_minute.kline_sync, "fetch_minute_single", fetch)
    state = SimpleNamespace(repo=SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path)),
                            capabilities=None, page_data_jobs=ImmediateJobs())
    chart_minute.read_or_prepare(state, "600000.SH", "stock", day, pl.DataFrame(), raw_basis=False)
    bars, _, _, status = chart_minute.read_or_prepare(state, "600000.SH", "stock", day, pl.DataFrame(), raw_basis=False)
    assert status == "ready" and bars.select(frame.columns).equals(frame)
    fetch.assert_called_once()


def test_page_quote_cache_keeps_the_last_valid_price_on_failed_refresh(tmp_path, monkeypatch):
    now = [datetime(2026, 11, 26, 10, tzinfo=CN_TZ)]
    symbol = "600000.SH"
    provider = SimpleNamespace(get_realtime_symbols=Mock(side_effect=[
        [{"symbol": symbol, "last_price": 10.0, "timestamp": int(now[0].timestamp() * 1000)}], [],
    ]))
    monkeypatch.setattr(page_quotes, "cn_now", lambda: now[0])
    monkeypatch.setattr(page_quotes, "in_continuous_session", lambda: True)
    monkeypatch.setattr(page_quotes.preferences, "get_realtime_data_provider", lambda: "test")
    monkeypatch.setattr(page_quotes.custom, "provider_has_dataset", lambda *_: True)
    monkeypatch.setattr(page_quotes.custom, "get_provider", lambda _: provider)
    state = SimpleNamespace(page_data_jobs=ImmediateJobs())
    quotes = page_quotes.PageQuotes(tmp_path)
    assert quotes.prepare(state, "stock", [symbol]) == "ready"
    assert quotes.prepare(state, "stock", [symbol]) == "ready"
    provider.get_realtime_symbols.assert_called_once()
    now[0] += timedelta(minutes=2)
    assert quotes.prepare(state, "stock", [symbol]) == "retrying"
    assert page_quotes.PageQuotes(tmp_path).read([symbol], "test")[symbol]["last_price"] == 10.0


def test_screener_prepares_only_symbols_with_missing_trading_days(tmp_path, monkeypatch):
    day = date(2026, 11, 26)
    two_symbols = pl.DataFrame({"symbol": ["600000.SH", "600519.SH"]})
    stored = pl.DataFrame({"symbol": ["600000.SH"], "date": [day]})
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_persisted_enriched_range=Mock(return_value=stored),
        get_instruments_asset=Mock(return_value=two_symbols),
    )
    ensure = Mock(return_value=pl.DataFrame({"date": [day]}))
    monkeypatch.setattr(chart_minute.daily_bootstrap, "ensure_history", ensure)
    monkeypatch.setattr(chart_minute.daily_bootstrap, "cn_now", lambda: datetime(2026, 11, 27, 16, tzinfo=CN_TZ))
    state = SimpleNamespace(repo=repo, capabilities=None, page_data_jobs=ImmediateJobs())
    assert _prepare_screener(state, "stock", [day])
    ensure.assert_called_once()
    assert ensure.call_args.args[2] == "600519.SH"


def test_screener_ready_when_missing_days_are_suspensions_or_pre_ipo(tmp_path, monkeypatch):
    earlier, missing_day = date(2026, 11, 25), date(2026, 11, 26)
    two_symbols = pl.DataFrame({"symbol": ["600000.SH", "600519.SH"]})
    stored = pl.DataFrame({"symbol": ["600000.SH"], "date": [missing_day]})
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_persisted_enriched_range=Mock(return_value=stored),
        get_instruments_asset=Mock(return_value=two_symbols),
    )
    # 停牌或新股未上市时上游正常返回空缺日期，不抛异常且保留既有行情。
    ensure = Mock(return_value=pl.DataFrame({"date": [earlier]}))
    monkeypatch.setattr(chart_minute.daily_bootstrap, "ensure_history", ensure)
    state = SimpleNamespace(repo=repo, capabilities=None, page_data_jobs=ImmediateJobs())
    assert _prepare_screener(state, "stock", [earlier, missing_day])


def test_screener_retries_when_provider_fails(tmp_path, monkeypatch):
    from app.data_providers.base import ProviderRequestError

    day = date(2026, 11, 26)
    stored = pl.DataFrame({"symbol": ["600000.SH"], "date": [day]})
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_persisted_enriched_range=Mock(return_value=stored),
        get_instruments_asset=Mock(return_value=pl.DataFrame({"symbol": ["600000.SH", "600519.SH"]})),
    )
    monkeypatch.setattr(chart_minute.daily_bootstrap, "ensure_history", Mock(side_effect=ProviderRequestError("down")))
    state = SimpleNamespace(repo=repo, capabilities=None, page_data_jobs=ImmediateJobs())
    assert not _prepare_screener(state, "stock", [day])


def test_screener_retries_when_empty_market_returns_no_data(tmp_path, monkeypatch):
    day = date(2026, 11, 26)
    stored = pl.DataFrame({"symbol": [], "date": []}, schema={"symbol": pl.Utf8, "date": pl.Date})
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_persisted_enriched_range=Mock(return_value=stored),
        get_instruments_asset=Mock(return_value=pl.DataFrame({"symbol": ["600000.SH"]})),
    )
    monkeypatch.setattr(chart_minute.daily_bootstrap, "ensure_history", Mock(return_value=pl.DataFrame()))
    state = SimpleNamespace(repo=repo, capabilities=None, page_data_jobs=ImmediateJobs())
    assert not _prepare_screener(state, "stock", [day])
