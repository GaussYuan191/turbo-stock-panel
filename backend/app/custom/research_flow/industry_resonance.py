"""Historical industry-index collection and dated snapshots for market resonance."""

import logging
from datetime import date, time
from pathlib import Path
from threading import Lock
from time import monotonic, sleep

from app.data_providers import custom
from app.data_providers.base import ProviderRequestError
from app.market_time import cn_now
from app.plugins.public_cn.industry_minutes import INDUSTRIES

from .storage import _read, _write

_LOCK = Lock()
_JOBS: dict[tuple[Path, str], dict] = {}
_REQUEST_INTERVAL = 0.6
_CLOSE = "15:00"
_LOGGER = logging.getLogger(__name__)


def _root(data_dir: Path) -> Path:
    return data_dir / "research_flow" / "sw1_minutes"


def _dated_dirs(data_dir: Path) -> list[str]:
    return sorted(path.name for path in _root(data_dir).glob("????-??-??") if path.is_dir() and any(path.glob("BK*.json")))


def _points(data_dir: Path, day: str, code: str) -> list:
    return _read(_root(data_dir) / day / f"{code}.json").get("points", [])


def _closed(points: list) -> bool:
    return len(points) >= 230 and points[-1][0] == _CLOSE


def read_industries(data_dir: Path, day: date) -> dict:
    day_iso = day.isoformat()
    dates = _dated_dirs(data_dir)
    items = []
    for code, name in INDUSTRIES.items():
        session = _read(_root(data_dir) / day_iso / f"{code}.json")
        points = session.get("points", [])
        previous = session.get("previous_close")
        items.append({
            "code": code, "name": name, "points": points,
            "daily_change": points[-1][1] / previous - 1 if points and previous and points[-1][0] == _CLOSE else None,
            "source": session.get("source", "东方财富行业指数") if points else None,
            "breadth": session.get("breadth"),
        })
    return {"date": day_iso, "dates": dates, "source": "东方财富行业指数", "items": items,
            "progress": acquisition_progress(data_dir)}


def acquisition_progress(data_dir: Path, scope: str = "indices") -> dict | None:
    with _LOCK:
        job = _JOBS.get((data_dir, scope))
        return {**job} if job else None


def begin_industry_acquisition(data_dir: Path, day: date, scope: str = "indices") -> tuple[dict, bool]:
    with _LOCK:
        current = _JOBS.get((data_dir, scope))
        if current and current["status"] == "running":
            return {**current}, False
        progress = {
            "date": day.isoformat(), "status": "running", "covered": 0, "checked": 0,
            "total": len(INDUSTRIES) if scope == "indices" else 0, "missing": [], "available_dates": [],
        }
        _JOBS[data_dir, scope] = progress
        return {**progress}, True


def _publish(data_dir: Path, scope: str = "indices", **updates) -> None:
    with _LOCK:
        _JOBS[data_dir, scope].update(updates)


def _save_sessions(data_dir: Path, code: str, sessions: dict, today: date) -> None:
    dates = sorted(day for day, points in sessions.items() if points and day <= today.isoformat())
    previous_close = None
    for day in dates:
        points = sessions[day]
        target = _root(data_dir) / day / f"{code}.json"
        stored = _read(target)
        existing = stored.get("points", [])
        enriched_close = previous_close or (stored.get("previous_close") if not stored.get("basis") else None)
        if len(points) >= len(existing) and (points != existing or enriched_close != stored.get("previous_close")):
            next_record = {"points": points, "previous_close": enriched_close}
            if stored.get("breadth"):
                next_record["breadth"] = stored["breadth"]
            _write(target, next_record)
        previous_close = points[-1][1] if points[-1][0] == _CLOSE else None


def acquire_industries(data_dir: Path, day: date) -> None:
    """Fetch one bounded upstream window, preserving successes as they arrive."""
    today = cn_now().date()
    day_iso = day.isoformat()
    closed_session = day < today or cn_now().time() >= time(15, 1)
    seen_dates: set[str] = set()
    covered = {code for code in INDUSTRIES if _closed(_points(data_dir, day_iso, code))}
    checked = set(covered)
    missing = {}
    outside_window = 0
    seen_provider = False
    try:
        if not custom.provider_has_dataset("public_cn", "minute"):
            _publish(data_dir, status="unsupported", covered=len(covered))
            return
        fetch = custom.get_provider("public_cn").get_industry_minute_sessions
        last_request = 0.0
        for attempt in range(2):
            failures = 0
            pending = sorted((code for code in INDUSTRIES if code not in covered), key=lambda code: (code in checked, code))
            for code in pending:
                if code in covered:
                    continue
                sleep(max(0.0, _REQUEST_INTERVAL - (monotonic() - last_request)))
                last_request = monotonic()
                checked.add(code)
                try:
                    sessions = fetch(code, history=attempt == 0 or day < today)
                    seen_provider = seen_provider or bool(sessions)
                    seen_dates.update(sessions)
                    _save_sessions(data_dir, code, sessions, today)
                    points = _points(data_dir, day_iso, code)
                    if _closed(points) or (points and not closed_session):
                        covered.add(code)
                        missing.pop(code, None)
                    else:
                        missing[code] = "partial" if points else "unavailable"
                    if not points and sessions and day_iso < min(sessions) and not covered:
                        outside_window += 1
                    failures = 0
                except ProviderRequestError as exc:
                    _LOGGER.info("行业分时请求失败 (%s %s): %s", day_iso, code, exc)
                    missing[code] = "provider_error"
                    failures += 1
                _publish(data_dir, covered=len(covered), checked=len(checked), available_dates=sorted(seen_dates))
                if failures >= 4 or outside_window >= 2:
                    break
            if outside_window >= 2 or len(covered) == len(INDUSTRIES):
                break
        uncovered = [code for code in INDUSTRIES if code not in covered]
        if not uncovered:
            status = "complete"
        elif covered:
            status = "partial"
        else:
            status = "unavailable" if seen_provider else "failed"
        _publish(
            data_dir, status=status, covered=len(covered), checked=len(checked),
            missing=[{"code": code, "reason": missing.get(code, "pending")} for code in uncovered],
            available_dates=sorted(seen_dates),
        )
    except (OSError, ProviderRequestError, ValueError) as exc:
        _LOGGER.warning("行业分时数据保存或获取失败 (%s): %s", day_iso, exc)
        _publish(data_dir, status="failed", covered=len(covered), checked=len(checked))
