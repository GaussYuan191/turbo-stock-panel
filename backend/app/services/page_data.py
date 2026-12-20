"""Bounded background preparation of data requested by the web pages."""
from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from app.price_limits import parse_listing_date
from app.services import daily_bootstrap, preferences

logger = logging.getLogger(__name__)


@dataclass
class Preparation:
    status: str = "loading"
    retry_at: float = 0
    failures: int = 0


class PageDataJobs:
    def __init__(self) -> None:
        self.stopping = threading.Event()
        self._lock = threading.Lock()
        self._jobs: OrderedDict[Hashable, Preparation] = OrderedDict()
        self._foreground = ThreadPoolExecutor(max_workers=2, thread_name_prefix="page-data")
        self._history = ThreadPoolExecutor(max_workers=1, thread_name_prefix="page-history")
        self._market = ThreadPoolExecutor(max_workers=1, thread_name_prefix="page-market")

    def request(self, key: Hashable, work: Callable[[], bool], *,
                priority: Literal["foreground", "history", "market"] = "foreground",
                ready_ttl_s: float = 20) -> str:
        with self._lock:
            entry = self._jobs.get(key)
            if entry is not None and (entry.status == "loading" or time.monotonic() < entry.retry_at):
                return entry.status
            if self.stopping.is_set():
                return "retrying"
            capacity = 128 if priority == "foreground" else 112
            if len(self._jobs) >= capacity and entry is None:
                finished = next((k for k, job in self._jobs.items() if job.status != "loading"), None)
                if finished is None:
                    return "retrying"
                self._jobs.pop(finished)
            entry = entry or Preparation()
            entry.status = "loading"
            self._jobs[key] = entry
            self._jobs.move_to_end(key)
            executor = {"foreground": self._foreground, "history": self._history, "market": self._market}[priority]
            executor.submit(self._run, entry, work, ready_ttl_s)
            return entry.status

    def _run(self, entry: Preparation, work: Callable[[], bool], ready_ttl_s: float) -> None:
        try:
            ready = not self.stopping.is_set() and work()
        except Exception:  # noqa: BLE001 - one failed job must leave the queue usable
            logger.warning("页面后台取数失败", exc_info=True)
            ready = False
        with self._lock:
            entry.status = "ready" if ready else "retrying"
            entry.failures = 0 if ready else min(5, entry.failures + 1)
            entry.retry_at = time.monotonic() + (ready_ttl_s if ready else 5 * 2 ** entry.failures)

    def close(self) -> None:
        with self._lock:
            self.stopping.set()
            self._foreground.shutdown(wait=False, cancel_futures=True)
            self._history.shutdown(wait=False, cancel_futures=True)
            self._market.shutdown(wait=False, cancel_futures=True)


def _publish_daily(state, asset: str) -> None:
    from app.api.data import invalidate_data_cache, invalidate_storage_cache
    from app.api.overview import invalidate_overview_cache
    from app.services.screener import ScreenerService

    invalidate_data_cache()
    invalidate_storage_cache()
    invalidate_overview_cache()
    ScreenerService.clear_history_cache(asset)
    qs = getattr(state, "quote_service", None)
    if qs:
        qs.notify_data_updated("daily")


def prepare_daily(state, symbol: str, asset: str, start: date, end: date, *, priority="foreground") -> str:
    repo = state.repo

    def work() -> bool:
        frame = daily_bootstrap.ensure_history(
            repo, state.capabilities, symbol, asset, start, end, missing_only=True,
            on_updated=lambda _: _publish_daily(state, asset),
            cancel_event=state.page_data_jobs.stopping,
        )
        return not frame.is_empty() or not daily_bootstrap.missing_windows(repo, symbol, asset, frame, start, end)

    return state.page_data_jobs.request(
        ("daily", asset, symbol, start, end, daily_bootstrap.completed_end(end), preferences.data_source_stamp()),
        work, priority=priority, ready_ttl_s=300,
    )


def prepare_screener(state, asset: str, end: date, bars: int) -> dict:
    """Prepare only the trading sessions required by the daily strategy pool."""
    finish = daily_bootstrap.completed_end(end)
    first_available = date(1990, 1, 1)
    span = max(0, min((finish - first_available).days, bars * 2 + 35))
    days = daily_bootstrap.trading_sessions(finish - timedelta(days=span), finish)
    if len(days) < bars:
        return {"status": "retrying", "as_of": None}
    days = days[-bars:]
    status = state.page_data_jobs.request(
        ("screener", asset, days[0], days[-1], preferences.data_source_stamp()),
        lambda: _prepare_screener(state, asset, days), priority="market", ready_ttl_s=3600,
    )
    return {"status": status, "as_of": days[-1].isoformat()}


def _prepare_screener(state, asset: str, days: list[date]) -> bool:
    from app.jobs.daily_pipeline import _refresh_instruments_view
    from app.services import index_sync, instrument_sync

    repo = state.repo
    catalog = repo.get_instruments_asset(asset)
    if catalog.is_empty():
        if asset == "etf":
            index_sync.sync_etf_instruments(repo)
        elif instrument_sync.sync_instruments(repo.store.data_dir):
            _refresh_instruments_view(repo)
        catalog = repo.get_instruments_asset(asset)
    if catalog.is_empty():
        return False

    start, end = days[0], days[-1]
    stored = repo.get_persisted_enriched_range(start, end, ["symbol", "date"], asset_type=asset)
    covered: dict[str, set[date]] = {}
    if stored is not None:
        for symbol, day in stored.iter_rows():
            covered.setdefault(symbol, set()).add(day)
    changed = False

    def remember_update(_: str) -> None:
        nonlocal changed
        changed = True
    missing = []
    fields = [column for column in ("symbol", "listing_date") if column in catalog.columns]
    for row in catalog.select(fields).iter_rows(named=True):
        symbol = row["symbol"]
        listed = parse_listing_date(row.get("listing_date"))
        if not any(day not in covered.get(symbol, ()) for day in days if listed is None or day >= listed):
            continue
        missing.append(symbol)

    ready = True
    empty_count = 0
    consecutive_failures = 0
    for symbol in missing:
        if state.page_data_jobs.stopping.is_set():
            return False
        try:
            frame = daily_bootstrap.ensure_history(
                repo, state.capabilities, symbol, asset, start, end, missing_only=True, on_updated=remember_update,
                cancel_event=state.page_data_jobs.stopping,
            )
            if frame.is_empty():
                empty_count += 1
                consecutive_failures += 1
            else:
                consecutive_failures = 0
        except Exception:  # noqa: BLE001 - a single symbol may fail independently
            logger.debug("选股历史补齐待重试: %s", symbol, exc_info=True)
            ready = False
            consecutive_failures += 1
        if consecutive_failures >= 8:
            ready = False
            break
    if missing and not covered and not changed and empty_count == len(missing):
        ready = False
    if changed:
        _publish_daily(state, asset)
    return ready
