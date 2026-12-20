"""单标的按需补齐，复用日K路由、指标及仓库写入契约。"""
from __future__ import annotations

import logging
import threading
from datetime import date, datetime, time, timedelta
from functools import lru_cache

import polars as pl
from tivelo_market_cn.presets import compile_calendar, installed_calendar_presets

from app.data_providers.base import ProviderRequestError
from app.indicators.pipeline import compute_enriched
from app.market_time import CN_TZ, cn_now
from app.parquet import parquet_glob
from app.price_limits import parse_listing_date
from app.services import kline_sync
from app.services.data_integrity import invalid_daily_rows
from app.services.heavy_job_limiter import (
    HeavyJobCancelledError,
    HeavyJobLimitTimeoutError,
    shared_heavy_job_limiter,
)
from app.services.shared_work import SharedWork, WorkBusyError

logger = logging.getLogger(__name__)
_work = SharedWork("daily.prepare", max_pending=32, max_entries=128,
                   max_bytes=32 * 1024 * 1024, size_of=lambda frame: frame.estimated_size())
_publish_locks = {asset: threading.Lock() for asset in ("stock", "etf", "index")}


def year_start(end: date) -> date:
    """Start of a one-calendar-year lookback, clamped on leap day."""
    return end.replace(year=max(1, end.year - 1), day=28 if (end.month, end.day) == (2, 29) else end.day)


def completed_end(end: date) -> date:
    now = cn_now()
    return min(end, now.date() - timedelta(days=int(now.time() < time(15, 30))))


@lru_cache(maxsize=24)
def _sessions(venue: str, year: int) -> frozenset[date] | None:
    preset = next((item for item in installed_calendar_presets()
                   if any(row.year == year and row.venue_id == venue for row in item.contents.years)), None)
    if preset is None:
        return None
    calendar = compile_calendar(preset, venue_id=venue, start=date(year, 1, 1), end=date(year, 12, 31))
    return frozenset(day.trading_date for day in calendar.contents.days if day.is_open)


def trading_sessions(start: date, end: date, venue: str = "XSHG") -> list[date]:
    days = []
    for year in range(start.year, end.year + 1):
        known = _sessions(venue, year)
        if known is not None:
            days.extend(sorted(day for day in known if start <= day <= end))
            continue
        day = max(start, date(year, 1, 1))
        while day <= min(end, date(year, 12, 31)):
            if day.weekday() < 5:
                days.append(day)
            day += timedelta(days=1)
    return days


def missing_windows(repo, symbol, asset_type, frame, start, end) -> list[tuple[date, date]]:
    venue = {"SH": "XSHG", "SZ": "XSHE", "BJ": "XBSE"}.get(symbol.rsplit(".", 1)[-1])
    if venue is None:
        return []
    get_catalog = getattr(repo, "get_instruments_asset", None)
    catalog = get_catalog(asset_type) if get_catalog is not None else pl.DataFrame()
    if {"symbol", "listing_date"}.issubset(catalog.columns):
        row = catalog.filter(pl.col("symbol") == symbol)["listing_date"]
        if len(row) and (listed := parse_listing_date(row[0])):
            start = max(start, listed)
    have = set(frame["date"].drop_nulls()) if "date" in frame.columns else set()
    windows = []
    first = last = None
    for day in trading_sessions(start, completed_end(end), venue):
        if day not in have:
            first = first or day
            last = day
        elif first is not None:
            windows.append((first, last))
            first = last = None
    if first is not None:
        windows.append((first, last))
    return windows


def needs_history(repo, symbol: str, asset_type: str, frame: pl.DataFrame, start: date, end: date) -> bool:
    if frame.is_empty():
        return True
    venue = {"SH": "XSHG", "SZ": "XSHE", "BJ": "XBSE"}.get(symbol.rsplit(".", 1)[-1])
    if asset_type not in {"stock", "etf", "index"} or venue is None:
        return False
    end = completed_end(end)
    requested_start = start
    catalog = getattr(repo, "get_instruments_asset", None)
    if catalog:
        instruments = catalog(asset_type)
        if {"symbol", "listing_date"}.issubset(instruments.columns):
            listing = instruments.filter(pl.col("symbol") == symbol)["listing_date"]
            if len(listing) and (day := parse_listing_date(listing[0])):
                requested_start = max(requested_start, day)
    have = set(frame["date"].drop_nulls().to_list())
    # 多年详情只检查历史首段，内部逐日缺口仍限于最近一年，避免因历史停牌反复补数。
    if have and requested_start < year_start(end) and min(have) > requested_start + timedelta(days=14):
        return True
    if asset_type == "index":
        return False
    start = max(requested_start, year_start(end))
    while start <= end:
        sessions = _sessions(venue, start.year)
        if start not in have and (start in sessions if sessions is not None else start.weekday() < 5):
            return True
        start += timedelta(days=1)
    return False


def ensure_history(repo, capset, symbol: str, asset_type: str, start: date, end: date, *,
                   on_updated=None, refresh: bool = False, missing_only: bool = False, cancel_event=None) -> pl.DataFrame:
    # 默认详情与自选共用至少一年窗口，指标有足够预热且不会各自重复补同一标的。
    fetch_start = start if missing_only else min(start, year_start(end))
    source = kline_sync.preferences.data_source_stamp()
    with _publish_locks[asset_type]:
        generation = repo.get_enriched_generation_snapshot(asset_type).through(end)
    key = (str(repo.store.data_dir.resolve()), capset, asset_type, symbol, fetch_start, end, completed_end(end),
           kline_sync.preferences.get_daily_data_provider(), kline_sync.preferences.get_adj_factor_provider(),
           source, generation, missing_only)

    def run():
        return _ensure_history(repo, capset, symbol, asset_type, fetch_start, end, source,
                               missing_only=missing_only, on_updated=on_updated, cancel_event=cancel_event)

    frame = _work.run(key, run, ttl_s=0 if refresh else 300)
    if not frame.is_empty():
        with _publish_locks[asset_type]:
            repo.remember_prepared_daily(asset_type, frame)
    return frame.filter(pl.col("date").is_between(start, end)) if not frame.is_empty() else frame


def _ensure_history(repo, capset, symbol: str, asset_type: str, start: date, end: date, source: tuple, *,
                    missing_only: bool, on_updated=None, cancel_event=None) -> pl.DataFrame:
    """先读本地；缺数才取源，完整取数且校验成功后写入原有资产目录。"""
    local = (repo.get_daily_asset(asset_type, symbol, start, end, refresh_latest=False)
             if missing_only else repo.get_daily_asset(asset_type, symbol, start, end))
    fetch_end = completed_end(end)
    windows = (missing_windows(repo, symbol, asset_type, local, start, end) if missing_only
               else [(start, fetch_end)] if fetch_end >= start and needs_history(repo, symbol, asset_type, local, start, end)
               else [])
    if not windows:
        return local
    # Repository reads may refill the full-market cache with an exclusive reservation.
    # Hold the normal slot for the provider and indicator work only.
    with shared_heavy_job_limiter.slot("normal", timeout=30, cancel_event=cancel_event):
        frames = []
        last_error = None
        for first, last in windows:
            if cancel_event is not None and cancel_event.is_set():
                raise HeavyJobCancelledError("日K补齐已停止")
            try:
                chunks = list(kline_sync.iter_daily_frames(
                    [symbol], capset, asset_type=asset_type,
                    start_time=datetime.combine(first, time.min, CN_TZ),
                    end_time=datetime.combine(last, time.max, CN_TZ),
                ))
            except ProviderRequestError as exc:
                last_error = exc
                continue
            frames.extend(frame for frame in chunks if not frame.is_empty())
        if not frames:
            if last_error is not None:
                raise last_error
            return local
        raw = kline_sync._normalize_daily(pl.concat(frames, how="diagonal_relaxed"))
        if not invalid_daily_rows(raw).is_empty():
            raise ValueError("日K数据校验失败，原数据保持不变")
        raw = raw.filter((pl.col("symbol") == symbol) & pl.col("date").is_between(start, fetch_end)).sort("date")
        if raw.is_empty() or (not local.is_empty() and set(raw["date"]) <= set(local["date"])):
            if last_error is not None:
                raise last_error
            return local
        factors = pl.DataFrame()
        if asset_type != "index":
            factors = kline_sync.fetch_adj_factor_single(symbol, asset_type=asset_type, capset=capset, strict=True)
        instruments = repo.get_instruments() if asset_type == "stock" else None
        enriched = compute_enriched(raw, factors=factors, instruments=instruments)
    if enriched.is_empty():
        if last_error is not None:
            raise last_error
        return local
    with _publish_locks[asset_type]:
        if cancel_event is not None and cancel_event.is_set():
            raise HeavyJobCancelledError("日K补齐已停止")
        # Different symbols can share each parquet partition and its generation marker.
        # Recheck after upstream calls so a concurrent sync's bars stay authoritative.
        current = (repo.get_daily_asset(asset_type, symbol, start, end, refresh_latest=False)
                   if missing_only else repo.get_daily_asset(asset_type, symbol, start, end))
        if source != kline_sync.preferences.data_source_stamp():
            raise WorkBusyError("数据源配置已变化，请重新补齐")
        if not current.is_empty():
            enriched = enriched.join(current.select("date"), on="date", how="anti")
            if enriched.is_empty():
                if last_error is not None:
                    raise last_error
                return current
        repo.append_daily_asset(asset_type, raw.join(enriched.select("date"), on="date", how="semi"))
        repo.append_enriched_asset(asset_type, enriched)
        daily_table = {"stock": "kline_daily", "etf": "kline_etf_daily", "index": "kline_index_daily"}[asset_type]
        enriched_table = {"stock": "kline_enriched", "etf": "kline_etf_enriched", "index": "kline_index_enriched"}[asset_type]
        enriched_folder = "kline_daily_enriched" if asset_type == "stock" else enriched_table
        root = repo.store.data_dir
        repo.refresh_view(daily_table, parquet_glob(root / daily_table))
        repo.refresh_view(enriched_table, parquet_glob(root / enriched_folder))
    if on_updated:
        on_updated("daily")
    if last_error is not None:
        raise last_error
    reloaded = (repo.get_daily_asset(asset_type, symbol, start, end, refresh_latest=False)
                if missing_only else repo.get_daily_asset(asset_type, symbol, start, end))
    if not reloaded.is_empty():
        return reloaded
    return enriched if current.is_empty() else pl.concat([current, enriched], how="diagonal_relaxed").sort("date")


def prepare(repo, capset, symbols: list[str], end: date, *, on_updated=None) -> list[dict]:
    results = []
    for symbol in symbols:
        try:
            asset = repo.resolve_asset_type(symbol)
            frame = ensure_history(repo, capset, symbol, asset, year_start(end), end, on_updated=on_updated)
            status = "ready" if not frame.is_empty() else "no_data"
            message = "" if status == "ready" else "数据源未返回该标的日K，可稍后重试或检查数据源支持范围"
            results.append({"symbol": symbol, "status": status, "message": message})
        except Exception as exc:  # noqa: BLE001 -- 单只失败不阻断其他自选
            from app.services.shared_work import WorkBusyError

            if isinstance(exc, (WorkBusyError, HeavyJobLimitTimeoutError)):
                status, message = "busy", "后台补齐繁忙，请稍后重试"
            elif isinstance(exc, kline_sync.DailySourceUnavailableError):
                status, message = "unsupported", "当前数据源不支持该标的日K，请配置可用数据源"
            else:
                status, message = "failed", "日K补齐失败，请检查数据源或稍后重试"
                logger.warning("自选日K补齐失败 (%s)", symbol, exc_info=True)
            results.append({"symbol": symbol, "status": status, "message": message})
    return results
