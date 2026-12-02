"""ETF exchange observations and fund-report figures from the public ETF Radar archive."""

from dataclasses import dataclass
from datetime import date
from math import isfinite

import httpx

from app.services.shared_work import SharedWork, WorkBusyError

_DATA_URL = "https://raw.githubusercontent.com/H-Jett/etf-radar/main/docs/data"
_CLIENT = httpx.Client(timeout=6, limits=httpx.Limits(max_connections=8))
_CACHE = SharedWork("national-team.archive", max_entries=128, max_pending=32)


class ArchiveUnavailableError(RuntimeError):
    """The published archive could not be read or did not satisfy its data contract."""


@dataclass
class Series:
    shares: dict[date, float]
    prices: dict[date, float]


def _number(value: object, *, minimum: float = 0) -> float:
    if type(value) not in (int, float) or not isfinite(value) or value < minimum:
        raise ValueError("invalid archive number")
    return float(value)


def _points(rows: list, year: int, *, price: bool = False) -> dict[date, float]:
    points = {}
    for stamp, value in rows:
        day = date.fromisoformat(stamp)
        if day.year != year or day in points:
            raise ValueError("unexpected or duplicate archive date")
        points[day] = _number(value, minimum=0.000001 if price else 0)
    return points


def parse_series(payload: dict, year: int) -> Series:
    return Series(shares=_points(payload["shares"], year), prices=_points(payload["prices"], year, price=True))


def _parse_holdings(payload: dict, code: str) -> dict[date, tuple[float, float]]:
    if payload["code"] != code:
        raise ValueError("unexpected archive fund code")
    result = {}
    for stamp, row in payload["periods"].items():
        shares, ratio = _number(row[0]), _number(row[1])
        if ratio > 100:
            raise ValueError("invalid archive holding percentage")
        result[date.fromisoformat(stamp)] = (shares, ratio)
    return result


def _load(path: str, parse, *, missing, ttl: int):
    def fetch():
        try:
            response = _CLIENT.get(f"{_DATA_URL}/{path}")
            if response.status_code == 404:
                return missing
            return parse(response.raise_for_status().json())
        except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
            raise ArchiveUnavailableError("ETF 档案暂不可用") from exc

    try:
        return _CACHE.run(path, fetch, ttl_s=ttl)
    except WorkBusyError as exc:
        raise ArchiveUnavailableError("ETF 档案暂不可用") from exc


def series(code: str, year: int, *, recent: bool) -> Series:
    return _load(
        f"series/{code}/{year}.json", lambda payload: parse_series(payload, year),
        missing=Series({}, {}), ttl=900 if recent else 86_400,
    )


def holdings(code: str) -> dict[date, tuple[float, float]]:
    return _load(
        f"holders/etf/{code}.json", lambda payload: _parse_holdings(payload, code),
        missing={}, ttl=1800,
    )
