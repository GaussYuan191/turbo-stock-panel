from datetime import date, datetime

import polars as pl

from app.services.periodic_klines import calendar_bars, minute_bars


def test_calendar_bars_use_trading_dates_and_iso_weeks():
    days = [date(2025, 12, 31), date(2026, 1, 2), date(2026, 1, 5)]
    frame = pl.DataFrame({
        "symbol": ["000001.SZ"] * 3, "date": days,
        "open": [10., 12., 13.], "high": [14., 15., 16.], "low": [9., 11., 12.],
        "close": [12., 14., 15.], "volume": [100., 200., 300.], "amount": [1000., 2000., 3000.],
    })
    weekly = calendar_bars(frame, "week")
    assert weekly.select("date", "open", "high", "low", "close", "volume").rows() == [
        (days[1], 10., 15., 9., 14., 300.), (days[2], 13., 16., 12., 15., 300.),
    ]
    assert calendar_bars(frame, "month")["date"].to_list() == [days[0], days[2]]
    assert calendar_bars(frame, "year")["volume"].to_list() == [100., 500.]


def test_minute_bars_keep_lunch_and_trading_dates_separate():
    stamps = [datetime.fromisoformat(f"2026-11-{day}T{clock}:00") for day, clock in [
        (26, "09:31"), (26, "09:35"), (26, "09:36"), (26, "11:30"), (26, "12:00"),
        (26, "13:01"), (26, "13:05"), (27, "09:31"),
    ]]
    frame = pl.DataFrame({
        "symbol": ["000001.SZ"] * 8, "datetime": stamps,
        "open": [10., 11., 12., 13., 99., 14., 15., 16.],
        "high": [11., 12., 13., 14., 100., 15., 16., 17.],
        "low": [9., 10., 11., 12., 98., 13., 14., 15.],
        "close": [11., 12., 13., 14., 100., 15., 16., 17.],
        "volume": [1.] * 8, "amount": [100.] * 8,
    })
    five = minute_bars(frame, 5)
    assert five["datetime"].dt.strftime("%d %H:%M").to_list() == [
        "26 09:35", "26 09:40", "26 11:30", "26 13:05", "27 09:35",
    ]
    thirty = minute_bars(five, 30)
    assert thirty["datetime"].dt.strftime("%d %H:%M").to_list() == [
        "26 10:00", "26 11:30", "26 13:30", "27 10:00",
    ]
    assert thirty.select("open", "high", "low", "close", "volume", "amount").rows()[2] == (
        14., 16., 13., 16., 2., 200.,
    )
