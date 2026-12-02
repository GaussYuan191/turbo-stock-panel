from datetime import date, datetime, timedelta

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.market_context import router, service, sources
from app.market_time import CN_TZ
from app.services.shared_work import SharedWork


def candles(days, closes, amounts):
    return pl.DataFrame({
        "symbol": ["000001.SH"] * len(days),
        "date": days,
        "open": [close - 1 for close in closes],
        "high": [close + 2 for close in closes],
        "low": [close - 2 for close in closes],
        "close": closes,
        "volume": [100] * len(days),
        "amount": amounts,
    })


def test_industry_fallback_preserves_sina_metric_and_units(monkeypatch):
    monkeypatch.setattr(service, "_WORK", SharedWork("test-industry"))

    def unavailable():
        raise ValueError("unavailable")

    class Response:
        @staticmethod
        def json():
            return [
                {"category": "new_ysjs", "name": "有色金属", "netamount": "2239239083.11", "avg_changeratio": "0.005"},
                {"category": "new_fdc", "name": "房地产", "netamount": "-100000000", "avg_changeratio": "-0.01"},
            ]

    monkeypatch.setattr(sources, "industry", unavailable)
    monkeypatch.setattr(sources, "_get", lambda *args, **kwargs: Response())

    report = service.industry()

    assert report["industry_source"] == "sina"
    assert report["industry_in"][0]["net"] == pytest.approx(2239239083.11)
    assert report["industry_in"][0]["change"] == pytest.approx(0.5)
    assert report["industry_out"][0]["code"] == "new_fdc"
    assert "date" not in report["industry_in"][0]


def test_index_returns_use_business_bars_and_previous_year_close():
    days = [date(2025, 12, 29) + timedelta(days=n) for n in (0, 1, 2, 7, 8, 9)]
    reading = service._index_row("000001.SH", "上证指数", candles(days, [100, 105, 110, 108, 112, 120], [1] * 6))
    assert reading["returns"][1] == pytest.approx((120 / 112 - 1) * 100)
    assert reading["returns"][5] == pytest.approx(20)
    assert reading["returns"][20] is None
    assert reading["ytd"] == pytest.approx((120 / 110 - 1) * 100)
    assert reading["from_high"] is None


@pytest.fixture
def index_report(monkeypatch):
    yesterday, today = date(2026, 12, 1), date(2026, 12, 2)
    now = [datetime(2026, 12, 2, 14, 0, tzinfo=CN_TZ)]
    closes = [100, 125]
    quote_price = [110]
    calls = []
    stale_symbol = "399001.SZ"
    delayed_symbol = "899050.BJ"
    monkeypatch.setattr(service, "MAJOR", {
        "000001.SH": "上证指数", stale_symbol: "深证成指", delayed_symbol: "北证50",
    })
    monkeypatch.setattr(service, "_WORK", SharedWork("test.market_context"))
    monkeypatch.setattr(service, "cn_now", lambda: now[0])
    monkeypatch.setattr(service.sources, "global_quotes", lambda tencent: [{"value": 50}] if tencent else [])

    class Provider:
        def get_daily(self, symbols, start, end, *, asset_type):
            symbol = symbols[0]
            calls.append(("daily", symbol, end))
            # Deliberately include a later bar to verify the service enforces its date boundary.
            if symbol == delayed_symbol:
                return candles([yesterday], closes[:1], [1])
            return candles([yesterday, today], closes, [1, 1])

        def get_realtime_indices(self, symbols):
            calls.append(("quotes",))
            return [
                {"symbol": symbol, "last_price": quote_price[0], "prev_close": 100,
                 "timestamp": datetime.combine(
                     yesterday if symbol == stale_symbol else today,
                     now[0].time(), tzinfo=CN_TZ,
                 ).timestamp() * 1000}
                for symbol in symbols
            ]

    monkeypatch.setattr(service.custom, "get_provider", lambda _: Provider())
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        yield client, now, closes, quote_price, calls


def test_indices_api_shows_selected_today_snapshot_and_global_quotes(index_report):
    client, _, _, _, calls = index_report
    response = client.get("/api/custom/market-context/indices?as_of=2026-12-02")
    assert response.status_code == 200
    report = response.json()
    assert report["indices"][0]["date"] == "2026-12-02"
    assert report["latest"] is True
    assert report["indices"][0]["value"] == 110
    assert report["indices"][0]["returns"]["1"] == pytest.approx(10)
    assert report["indices"][0]["quote_time"] == "2026-12-02T14:00:00+08:00"
    assert report["indices"][1]["date"] == "2026-12-01"
    assert "quote_time" not in report["indices"][1]
    assert report["global"] == [{"value": 50}]
    assert calls.count(("quotes",)) == 1


def test_indices_api_historical_report_excludes_live_data(index_report):
    client, _, _, _, calls = index_report
    report = client.get("/api/custom/market-context/indices?as_of=2026-12-01").json()
    assert report["global"] == []
    assert report["indices"][0]["date"] == "2026-12-01"
    assert report["indices"][0]["value"] == 100
    assert report["latest"] is False
    assert ("quotes",) not in calls


def test_indices_api_refreshes_report_and_daily_cache_and_prefers_close(index_report):
    client, now, closes, quote_price, calls = index_report
    now[0] = now[0].replace(hour=15, minute=11)
    path = "/api/custom/market-context/indices?as_of=2026-12-02"
    first = client.get(path).json()["indices"]
    assert first[0]["value"] == 125
    assert "quote_time" not in first[0]
    assert first[2]["value"] == 110
    assert first[2]["quote_time"] == "2026-12-02T15:11:00+08:00"

    closes[-1] = 130
    quote_price[0] = 115
    assert client.get(path).json()["indices"] == first
    refreshed = client.get(path + "&refresh=true").json()["indices"]
    assert refreshed[0]["value"] == 130
    assert refreshed[2]["value"] == 115
    assert client.get(path).json()["indices"] == refreshed
    assert calls.count(("daily", "000001.SH", date(2026, 12, 2))) == 2
    assert calls.count(("quotes",)) == 2


def test_indices_api_before_open_preserves_previous_close(index_report):
    client, now, _, _, calls = index_report
    now[0] = now[0].replace(hour=9, minute=29)
    path = "/api/custom/market-context/indices?as_of=2026-12-02"
    assert client.get(path).json()["indices"][0]["date"] == "2026-12-01"
    assert ("quotes",) not in calls
    now[0] = now[0].replace(minute=30)
    assert client.get(path).json()["indices"][0]["date"] == "2026-12-02"


def test_indices_api_keeps_historical_cache_on_refresh_outage(index_report, monkeypatch):
    client, _, _, _, _ = index_report
    path = "/api/custom/market-context/indices?as_of=2026-12-01"
    previous = client.get(path).json()

    def offline(_):
        raise OSError("provider unavailable")

    monkeypatch.setattr(service.custom, "get_provider", offline)
    assert client.get(path + "&refresh=true").status_code == 503
    assert client.get(path).json() == previous


def test_weekly_bars_align_at_iso_new_year_and_keep_actual_last_trading_date():
    days = [date(2025, 12, 26), date(2025, 12, 29), date(2026, 1, 2), date(2026, 1, 5)]
    bars = service.calendar_bars(candles(days, [10, 12, 11, 14], [10, 20, 30, 40]), "week")
    assert bars["date"].to_list() == [days[0], days[2], days[3]]
    assert bars.row(1, named=True) == {
        "date": days[2], "symbol": "000001.SH", "open": 11, "high": 14,
        "low": 9, "close": 11, "volume": 200, "amount": 50,
    }


def test_two_market_turnover_requires_both_exchanges_on_the_same_date():
    monday, tuesday, wednesday = (date(2026, 11, day) for day in (23, 24, 25))
    shanghai = candles([monday, tuesday], [10, 11], [100, 200])
    shenzhen = candles([tuesday, wednesday], [20, 21], [500, 800])
    result = service._turnover(shanghai, shenzhen)
    assert result == {"rows": [{"date": tuesday, "value": 700}], "ma20": None, "ma60": None}


def test_stock_bond_spread_uses_same_day_yield_when_newer_one_exists():
    earlier, later = date(2026, 11, 26), date(2026, 11, 27)
    valuations = [{"date": earlier, "pe": 20.0, "dividend": 3.0}]
    separate = service._valuation(valuations, {later: 1.5})
    assert separate["bond"] == 1.5
    assert "dividend_spread" not in separate
    aligned = service._valuation(valuations, {earlier: 1.6, later: 1.5})
    assert aligned["spread_date"] == earlier
    assert aligned["dividend_spread"] == pytest.approx(1.4)
    assert aligned["earnings_spread"] == pytest.approx(3.4)


def test_local_turnover_sums_two_markets(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config.settings, "data_dir", tmp_path)
    folder = tmp_path / "kline_index_enriched"
    for day in (date(2026, 11, 27), date(2026, 11, 28)):
        part = folder / f"date={day.isoformat()}"
        part.mkdir(parents=True)
        pl.DataFrame({
            "symbol": ["000001.SH", "399106.SZ"],
            "date": [day, day],
            "amount": [1.0e9, 2.0e9],
        }).write_parquet(part / "part.parquet")

    rows = service._local_turnover()

    assert [row["date"] for row in rows] == [date(2026, 11, 27), date(2026, 11, 28)]
    assert rows[-1]["value"] == pytest.approx(3.0e9)


def test_turnover_falls_back_to_local_when_frames_have_no_amount(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config.settings, "data_dir", tmp_path)
    part = tmp_path / "kline_index_enriched" / "date=2026-11-28"
    part.mkdir(parents=True)
    pl.DataFrame({
        "symbol": ["000001.SH", "399106.SZ"],
        "date": [date(2026, 11, 28)] * 2,
        "amount": [1.0e9, 2.0e9],
    }).write_parquet(part / "part.parquet")

    out = service._turnover(pl.DataFrame(), pl.DataFrame(), None)

    assert len(out["rows"]) == 1
    assert out["rows"][0]["value"] == pytest.approx(3.0e9)


def test_global_quote_uses_yahoo_when_sina_lacks_timestamp(monkeypatch):
    """新浪部分全球指数只返回 4 字段 (无时间戳且数值陈旧) → 雅虎补最新报价。"""
    from app.custom.market_context import sources

    class _Resp:
        def __init__(self, *, content=None, payload=None):
            self.content = content
            self._payload = payload

        def json(self):
            return self._payload

    def fake_get(url, *, params=None, referer=None):
        if "sinajs" in url:
            return _Resp(content='var hq_str_int_nikkei="日经,44946.64,-408.35,-0.90";'.encode("gb18030"))
        return _Resp(payload={"chart": {"result": [{"meta": {
            "regularMarketPrice": 60070.75,
            "chartPreviousClose": 58644.63,
            "regularMarketTime": 1796021103,
        }}]}})

    monkeypatch.setattr(sources, "_get", fake_get)
    rows = sources.global_quotes(False)
    nikkei = next(row for row in rows if row["code"] == "int_nikkei")

    assert nikkei["value"] == pytest.approx(60070.75)
    assert nikkei["source"] == "Yahoo Finance"
    assert nikkei["time"]


def test_sohu_turnover_sums_both_markets_and_retries(monkeypatch):
    """本地没有 amount 历史时, 用搜狐指数日线兜底 (万元 → 元), 且 503 会重试。"""
    import json

    from app.custom.market_context import sources

    monkeypatch.setattr(service, "_sohu_turnover_cache", (0.0, []))
    calls: list[str] = []
    failed_once = {"done": False}

    class _Resp:
        def __init__(self, payload):
            self.content = json.dumps(payload, ensure_ascii=False).encode("gb18030")

    def fake_get(url, *, params=None, referer=None):
        code = params["code"]
        calls.append(code)
        if code == "zs_399106" and not failed_once["done"]:
            failed_once["done"] = True
            raise RuntimeError("503")
        amount = 100000.0 if code == "zs_000001" else 50000.0
        return _Resp([{"status": 0, "hq": [
            ["2026-11-28", "3600", "3674", "68", "1.89%", "3592", "3674", "100", str(amount), "-"],
        ]}])

    monkeypatch.setattr(sources, "_get", fake_get)

    rows = service._sohu_turnover()

    assert calls == ["zs_000001", "zs_399106", "zs_399106"]
    assert len(rows) == 1
    assert rows[0]["date"] == date(2026, 11, 28)
    assert rows[0]["value"] == pytest.approx(1.5e9)
