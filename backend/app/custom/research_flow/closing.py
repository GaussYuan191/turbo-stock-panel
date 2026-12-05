"""Closing half-hour evidence calculated from exact local minute bars."""

from datetime import date, datetime, time, timedelta
from itertools import pairwise
from math import isfinite
from statistics import fmean

import polars as pl

from app.services.daily_health import DailyIntegrityError
from app.services.shared_work import SharedWork

_WORK = SharedWork("research.closing", max_entries=12, wait_timeout_s=20)
_BASE = time(14, 30)
_CLOSE = time(15)


def _positive(value) -> bool:
    return value is not None and isfinite(value) and value > 0


def _ratio(price, baseline) -> float | None:
    return price / baseline - 1 if _positive(price) and _positive(baseline) else None


def _points(value: float | None, thresholds: tuple, scores: tuple) -> int | None:
    if value is None:
        return None
    return next((score for threshold, score in zip(thresholds, scores, strict=False) if value >= threshold), scores[-1])


def closing_evidence(bars: list[dict], previous_close: float | None) -> dict:
    session = {row["datetime"].time(): row for row in bars if _positive(row.get("close"))}
    tail = [(stamp, row) for stamp, row in sorted(session.items()) if _BASE <= stamp <= _CLOSE]
    prices = [row["close"] for _, row in tail]
    baseline = session.get(_BASE, {}).get("close")
    last = prices[-1] if prices else None
    highs = [row.get("high") if _positive(row.get("high")) else row["close"] for _, row in tail]
    lows = [row.get("low") if _positive(row.get("low")) else row["close"] for _, row in tail]
    high, low = (max(highs), min(lows)) if prices else (None, None)
    position = (last - low) / (high - low) if baseline and high - low >= baseline * 0.001 else None
    tail_return = _ratio(last, baseline)
    late_return = _ratio(last, session.get(time(14, 50), {}).get("close"))

    run = longest = 1 if tail else 0
    for (left, _), (right, _) in pairwise(tail):
        run = run + 1 if (right.hour * 60 + right.minute) - (left.hour * 60 + left.minute) == 1 else 1
        longest = max(longest, run)
    drawdown = efficiency = None
    if baseline is not None and longest == len(prices) and longest >= 5:
        peak, drawdown = prices[0], 0.0
        for price in prices:
            peak = max(peak, price)
            drawdown = max(drawdown, 1 - price / peak)
        travel = sum(abs(after - before) for before, after in pairwise(prices))
        efficiency = abs(prices[-1] - prices[0]) / travel if travel else None

    early_volume = [row["volume"] for stamp, row in session.items() if stamp < _BASE and _positive(row.get("volume"))]
    tail_volume = [row["volume"] for _, row in tail if _positive(row.get("volume"))]
    pace = fmean(tail_volume) / fmean(early_volume + tail_volume) if len(early_volume) >= 60 and len(tail_volume) == len(tail) and tail else None
    opening = session.get(time(9, 30)) or session.get(time(9, 31)) or {}
    opening_price = opening.get("open")
    levels = [last >= level for level in (opening_price, previous_close) if last is not None and _positive(level)]

    stability = None
    if efficiency is not None:
        stability = 15 if drawdown <= 0.005 and efficiency >= 0.55 else (
            11 if drawdown <= 0.01 and efficiency >= 0.35 else 7 if drawdown <= 0.015 else 2
        )
    scores = {
        "direction": _points(tail_return, (0.015, 0.005, -0.005, -0.015), (30, 23, 15, 7, 0)),
        "position": _points(position, (0.8, 0.6, 0.35), (20, 15, 10, 3)),
        "volume": _points(pace, (1.5, 1, 0.6), (20, 15, 10, 4)),
        "path": stability,
        "levels": (15 if all(levels) else 8 if any(levels) else 2) if levels else None,
    }
    available = [(value, cap) for value, cap in zip(scores.values(), (30, 20, 20, 15, 15), strict=True) if value is not None]
    score = round(sum(value for value, _ in available) / sum(cap for _, cap in available) * 100) if available else None
    tier = "insufficient"
    if baseline is not None and longest >= 5 and len(available) >= 3:
        if (tail_return or 0) <= -0.015 or (late_return or 0) <= -0.015 or (
            drawdown is not None and drawdown >= 0.015 and position is not None and position < 0.35
        ) or score < 40:
            tier = "retreat"
        elif tail_return >= 0.005 and position is not None and position >= 0.6 and drawdown is not None and drawdown <= 0.01 and score >= 68:
            tier = "active"
        else:
            tier = "confirm"

    return {
        "tier": tier, "score": score if tier != "insufficient" else None,
        "baseline": baseline, "latest": last, "at": tail[-1][0].strftime("%H:%M") if tail else None,
        "high": high, "low": low, "tail_return": tail_return, "late_return": late_return,
        "close_position": position, "volume_pace": pace, "drawdown": drawdown, "efficiency": efficiency,
        "day_open": opening_price, "previous_close": previous_close,
        "minutes": len(tail), "continuous": longest, "final_bar": _CLOSE in session, "dimensions": scores,
        "curve": [[stamp.strftime("%H:%M"), row["close"]] for stamp, row in tail],
    }


def closing_session(repo, requested: date | None, now: datetime) -> dict:
    dates = repo.list_minute_dates(now.date() - timedelta(days=120), now.date())
    active = now.date() in dates and time(14, 30) <= now.time() < time(15, 1)
    day = requested or (dates[-1] if dates else now.date())
    closed = day < now.date() or now.time() >= time(15, 1)
    items = _WORK.run(
        (repo.store.data_dir, day, closed),
        lambda: _read_closing(repo, day, now.time() if day == now.date() and not closed else _CLOSE),
        ttl_s=20,
    )
    mode = "closed" if closed else "live" if active else "waiting"
    return {"date": day.isoformat(), "mode": mode, "minute_dates": [item.isoformat() for item in dates], **items}


def _read_closing(repo, day: date, end: time) -> dict:
    universe = repo.minute_session_symbols(day)
    if not universe:
        return {"items": [], "universe": 0}
    try:
        amount_frame = repo.get_enriched_range(day, day, symbols=universe, columns=["date", "amount"])
    except DailyIntegrityError:
        amount_frame = None
    if amount_frame is not None and "amount" in amount_frame.columns:
        by_amount = amount_frame.sort("amount", descending=True, nulls_last=True)["symbol"].to_list()
        universe = list(dict.fromkeys([*by_amount, *universe]))
    symbols = universe[:80]
    minutes = repo.get_minute_by_dates(symbols, [day])
    if minutes.is_empty():
        return {"items": [], "universe": len(universe)}
    minutes = minutes.filter(
        (pl.col("datetime").dt.date() == day)
        & pl.col("datetime").dt.time().is_between(time(9, 30), min(end, _CLOSE))
        & ~pl.col("datetime").dt.time().is_between(time(11, 30), time(13), closed="none"),
    ).sort("datetime")
    try:
        days = repo.get_daily_batch(symbols, day - timedelta(days=10), day, columns=["symbol", "date", "prev_close"])
        previous = {row["symbol"]: row["prev_close"] for row in days.iter_rows(named=True)
                    if row["date"] == day and "prev_close" in row}
    except DailyIntegrityError:
        previous = {}
    names = repo.get_name_map(symbols)
    items = [
        {"symbol": key[0], "name": names.get(key[0]), **closing_evidence(frame.to_dicts(), previous.get(key[0]))}
        for key, frame in minutes.partition_by("symbol", as_dict=True).items()
    ]
    return {"items": items, "universe": len(universe)}
