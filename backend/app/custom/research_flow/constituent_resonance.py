"""Exact-day constituent samples for the optional TSP classification."""

import hashlib
import logging
from datetime import date, timedelta
from pathlib import Path
from statistics import fmean
from time import monotonic, sleep

import polars as pl

from app.data_providers import custom
from app.data_providers.base import ProviderRequestError
from app.services.daily_health import DailyIntegrityError

from .industry_resonance import _publish, acquisition_progress
from .storage import _read, _write

_LOGGER = logging.getLogger(__name__)
SCOPE = "constituents"
_SAMPLE_SIZE = 3
_REQUEST_INTERVAL = 0.3


def _directory(data_dir: Path, day: date) -> Path:
    return data_dir / "research_flow" / "constituent_minutes" / day.isoformat()


def read_samples(data_dir: Path, day: date) -> dict:
    folder = _directory(data_dir, day)
    return {
        "progress": acquisition_progress(data_dir, SCOPE),
        "items": [item for path in sorted(folder.glob("*.json")) if (item := _read(path))],
        "dates": sorted(path.name for path in folder.parent.glob("????-??-??") if path.is_dir() and any(path.glob("*.json"))),
    }


def _baskets(repo, day: date) -> dict[str, list[str]]:
    from .short_term import _mapping

    prior = repo.get_persisted_enriched_range(day - timedelta(days=14), day - timedelta(days=1), ["date", "symbol", "amount"])
    if prior is None or prior.is_empty():
        return {}
    dates = prior["date"].unique().sort().tail(5).implode()
    membership = _mapping(repo, "industry")
    ranks = (
        prior.filter(pl.col("date").is_in(dates), pl.col("amount").is_finite(), pl.col("amount") > 0)
        .group_by("symbol").agg(pl.col("amount").mean().alias("liquidity"))
        .with_columns(pl.col("symbol").str.split(".").list.first().alias("_sym_up"))
        .join(membership, on="_sym_up")
        .sort(["industry", "liquidity", "symbol"], descending=[False, True, False])
        .group_by("industry").agg(pl.col("symbol").head(_SAMPLE_SIZE + 2))
    )
    return {row["industry"]: row["symbol"] for row in ranks.iter_rows(named=True)}


def _curve(series: dict[str, dict[str, float]]) -> list:
    if len(series) < 2:
        return []
    stamps = sorted(set.intersection(*(set(points) for points in series.values())))
    if len(stamps) < 31:
        return []
    first = stamps[0]
    return [[stamp, fmean(points[stamp] / points[first] for points in series.values())] for stamp in stamps]


def acquire_samples(repo, day: date) -> None:
    data_dir = repo.store.data_dir
    iso = day.isoformat()
    covered = checked = 0
    dates: set[str] = set()
    missing = []
    try:
        if not custom.provider_has_dataset("public_cn", "minute"):
            _publish(data_dir, SCOPE, status="unsupported")
            return
        baskets = _baskets(repo, day)
        if not baskets:
            _publish(data_dir, SCOPE, status="unavailable")
            return
        _publish(data_dir, SCOPE, total=len(baskets))
        fetch = custom.get_provider("public_cn").get_recent_minute_closes
        received: dict[str, dict[str, float]] = {}
        last_request = 0.0
        folder = _directory(data_dir, day)
        consecutive_failures = 0
        for name, symbols in sorted(baskets.items()):
            key = hashlib.sha256(name.encode("utf-8")).hexdigest()[:24]
            path = folder / f"{key}.json"
            existing = _read(path)
            if len(existing.get("symbols", [])) >= _SAMPLE_SIZE and len(existing.get("points", [])) >= 230:
                covered += 1
                checked += 1
                continue
            series = {}
            for symbol in symbols:
                if symbol not in received:
                    sleep(max(0.0, _REQUEST_INTERVAL - (monotonic() - last_request)))
                    last_request = monotonic()
                    try:
                        snapshot = fetch(symbol, day)
                        dates.update(snapshot["available_dates"])
                        received[symbol] = {
                            row["datetime"][11:16]: row["close"] for row in snapshot["rows"]
                            if row["datetime"][:10] == iso
                        }
                        consecutive_failures = 0
                    except ProviderRequestError as exc:
                        _LOGGER.info("成分分时请求失败 (%s %s): %s", iso, symbol, exc)
                        consecutive_failures += 1
                        if consecutive_failures >= 5:
                            break
                        continue
                points = received[symbol]
                if len(points) >= 31:
                    series[symbol] = points
                if len(series) == _SAMPLE_SIZE:
                    break
                if dates and iso < min(dates) and not covered:
                    break
            points = _curve(series)
            if points and len(points) >= len(existing.get("points", [])):
                _write(path, {"name": name, "symbols": list(series), "points": points})
            if points or existing:
                covered += 1
            else:
                missing.append({"code": name, "reason": "unavailable"})
            checked += 1
            _publish(data_dir, SCOPE, covered=covered, checked=checked, available_dates=sorted(dates))
            if consecutive_failures >= 5 or (dates and iso < min(dates) and not covered):
                break
        status = "complete" if covered == len(baskets) else "partial" if covered else "unavailable" if dates else "failed"
        _publish(data_dir, SCOPE, status=status, covered=covered, checked=checked, missing=missing, available_dates=sorted(dates))
    except (DailyIntegrityError, OSError, ProviderRequestError, ValueError) as exc:
        _LOGGER.warning("市场共振成分补采中断 (%s): %s", iso, exc)
        _publish(data_dir, SCOPE, status="failed", covered=covered, checked=checked)
