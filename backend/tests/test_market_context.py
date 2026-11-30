from datetime import date, timedelta

import polars as pl
import pytest

from app.custom.market_context import service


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


def test_index_returns_use_business_bars_and_previous_year_close():
    days = [date(2025, 12, 29) + timedelta(days=n) for n in (0, 1, 2, 7, 8, 9)]
    reading = service._index_row("000001.SH", "上证指数", candles(days, [100, 105, 110, 108, 112, 120], [1] * 6))
    assert reading["returns"][1] == pytest.approx((120 / 112 - 1) * 100)
    assert reading["returns"][5] == pytest.approx(20)
    assert reading["returns"][20] is None
    assert reading["ytd"] == pytest.approx((120 / 110 - 1) * 100)
    assert reading["from_high"] is None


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
