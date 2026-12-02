"""Fixed national-team ETF sample and trading-date aggregation."""

from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import TypeVar

from app.market_time import cn_today

from . import sources

GROUPS = {
    "沪深300": ("510300", "510310", "510330", "159919"),
    "上证50": ("510050",),
    "中证500": ("510500",),
    "中证1000": ("512100",),
    "科创50": ("588080",),
    "创业板": ("159915",),
    "央企红利": ("561580",),
}
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="national-team")
T = TypeVar("T")


def collect(fetch: Callable[..., T], arguments: list[tuple]) -> tuple[list[T | None], int]:
    pending = [_POOL.submit(fetch, *args) for args in arguments]
    results = []
    failed = 0
    for item in pending:
        try:
            results.append(item.result())
        except sources.ArchiveUnavailableError:
            failed += 1
            results.append(None)
    if failed == len(pending):
        raise sources.ArchiveUnavailableError("ETF 档案暂不可用")
    return results, failed


def _sum_complete(values) -> float | None:
    items = list(values)
    return None if None in items else sum(items)


def _fund_day(data: sources.Series, day: date, previous: date | None) -> dict:
    shares = data.shares.get(day)
    price = data.prices.get(day)
    prior = data.shares.get(previous) if previous else None
    return {
        "shares": shares,
        "size": shares * price if shares is not None and price is not None else None,
        "flow": (shares - prior) * price if shares is not None and prior is not None and price is not None else None,
    }


def aggregate(data: dict[str, sources.Series], start: date, end: date) -> list[dict]:
    # Quote dates keep missing exchange observations visible and prevent assigning a multi-day change to one day.
    days = sorted({day for fund in data.values() for day in (fund.shares.keys() | fund.prices.keys()) if day <= end})
    rolling = {key: deque(maxlen=20) for key in ("total", *GROUPS)}
    previous = None
    result = []
    for day in days:
        funds = {code: _fund_day(series, day, previous) for code, series in data.items()}
        metrics = ("shares", "size", "flow")
        groups = {
            group: {metric: _sum_complete(funds[code][metric] for code in codes) for metric in metrics}
            for group, codes in GROUPS.items()
        }
        total = {metric: _sum_complete(row[metric] for row in groups.values()) for metric in metrics}
        for key, row in {"total": total, **groups}.items():
            window = rolling[key]
            window.append(row["flow"])
            values = list(window)
            row["flow_5d"] = _sum_complete(values[-5:]) if len(window) >= 5 else None
            row["flow_20d"] = _sum_complete(values) if len(window) == 20 else None
        if day >= start:
            result.append({"date": day, "total": total, "groups": groups})
        previous = day
    return result


def daily(start: date, end: date) -> dict:
    # Fetch earlier observations for the first displayed change and rolling trading-day totals.
    warmup = start - timedelta(days=60)
    current_year = cn_today().year
    codes = [code for members in GROUPS.values() for code in members]
    years = range(warmup.year, end.year + 1)
    keys = [(code, year) for code in codes for year in years]
    values, failed = collect(
        lambda code, year: sources.series(code, year, recent=year >= current_year - 1), keys,
    )
    data = {code: sources.Series({}, {}) for code in codes}
    for (code, _), series in zip(keys, values, strict=True):
        if series is not None:
            data[code].shares.update({day: value for day, value in series.shares.items() if day >= warmup})
            data[code].prices.update({day: value for day, value in series.prices.items() if day >= warmup})
    return {
        "sample": GROUPS,
        "rows": aggregate(data, start, end),
        "incomplete": failed > 0,
    }


def holdings(start: date, end: date) -> dict:
    members = [(group, code) for group, codes in GROUPS.items() for code in codes]
    archives, failed = collect(sources.holdings, [(code,) for _, code in members])
    rows = []
    for (group, code), reports in zip(members, archives, strict=True):
        for report_date, (shares, ratio) in (reports or {}).items():
            if start <= report_date <= end:
                rows.append({"date": report_date, "group": group, "code": code, "shares": shares, "ratio_pct": ratio})
    return {"rows": sorted(rows, key=lambda row: (row["date"], row["shares"]), reverse=True), "incomplete": failed > 0}
