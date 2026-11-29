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
