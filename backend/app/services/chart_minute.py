"""Cache chart fallback bars independently of the authoritative minute tables."""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, time, timedelta

import polars as pl

from app.data_providers.base import ProviderRequestError
from app.market_time import CN_TZ, cn_now
from app.services import daily_bootstrap, kline_sync, minute_adjust
from app.services.fs_utils import atomic_write_parquet

logger = logging.getLogger(__name__)


def prepare_range(state, symbol, asset, start, end, days=None, *, include_today=False):
    sessions, status, _ = prepare_range_with_progress(
        state, symbol, asset, start, end, days, include_today=include_today,
    )
    return sessions, status


def prepare_range_with_progress(state, symbol, asset, start, end, days=None, *, include_today=False):
    now = cn_now()
    through = min(end, now.date()) if include_today and now.time() >= time(9, 30) else daily_bootstrap.completed_end(end)
    trade_days = daily_bootstrap.trading_sessions(start, through)
    if days is not None:
        trade_days = trade_days[-days:]
    if not trade_days:
        return [], "ready", {
            "done": 0, "total": 0, "percent": 100.0, "stage": "分时数据已就绪", "failed": 0, "current": None,
        }
    minute = state.repo.get_minute_range([symbol], trade_days[0], trade_days[-1], asset_type=asset)
    partitions = {}
    if not minute.is_empty():
        partitions = minute.with_columns(pl.col("datetime").dt.date().alias("_date")).partition_by(
            "_date", as_dict=True, include_key=False,
        )
    raw_basis = minute_adjust.minute_basis_is_raw(state.repo.store.data_dir)
    statuses, sessions = set(), []
    ready_days = 0
    failed_days = 0
    for day in reversed(trade_days):
        frame, frequency, provider, status = read_or_prepare(
            state, symbol, asset, day, partitions.get((day,), pl.DataFrame()),
            raw_basis=raw_basis, priority="history",
        )
        statuses.add(status)
        if status == "ready":
            ready_days += 1
        elif status == "retrying":
            failed_days += 1
        if not frame.is_empty():
            sessions.append((day, frame, frequency, provider, status != "ready"))
    status = "loading" if "loading" in statuses else "retrying" if "retrying" in statuses else "ready"
    total_days = len(trade_days)
    progress = {
        "done": ready_days,
        "total": total_days,
        "percent": round(ready_days / total_days * 100.0, 1) if total_days else 100.0,
        "stage": f"后台补齐分时 ({ready_days}/{total_days} 个交易日)" if status != "ready" else "分时数据已就绪",
        "failed": failed_days,
        "current": None,
    }
    return sessions[::-1], status, progress


def read_or_prepare(state, symbol, asset, day, local, *, raw_basis: bool, priority="foreground"):
    frame, frequency, provider, status, _ = read_or_prepare_with_progress(
        state, symbol, asset, day, local, raw_basis=raw_basis, priority=priority,
    )
    return frame, frequency, provider, status


def read_or_prepare_with_progress(state, symbol, asset, day, local, *, raw_basis: bool, priority="foreground"):
    now = cn_now()
    source = kline_sync.minute_source_stamp()
    key = (asset, symbol, day.isoformat(), source.provider, raw_basis)
    digest = hashlib.sha256(repr(key).encode()).hexdigest()[:32]
    path = state.repo.store.data_dir / "chart_minute" / day.isoformat() / f"{digest}.parquet"
    stored = pl.DataFrame()
    try:
        if path.is_file():
            stored = pl.read_parquet(path, glob=False)
    except (OSError, pl.exceptions.PolarsError):
        logger.warning("分时图缓存读取失败: %s %s", symbol, day)

    frequency = str(stored["_frequency"][0]) if not stored.is_empty() else "1m"
    provider = stored["_provider"][0] if not stored.is_empty() else None
    cached = stored.drop("_frequency", "_provider") if not stored.is_empty() else stored
    closed = day < now.date() or (day == now.date() and now.time() >= time(15, 30))
    session_day = bool(daily_bootstrap.trading_sessions(day, day))
    session_started = day == now.date() and session_day and now.time() >= time(9, 30)
    expected_time = min(now.time(), time(11, 30) if now.time() < time(13) else time(15))
    expected_tail = datetime.combine(day, expected_time) - timedelta(minutes=2)
    elapsed = expected_time.hour * 60 + expected_time.minute - (570 if expected_time < time(13) else 660)

    def current_enough(frame: pl.DataFrame) -> bool:
        return (not frame.is_empty() and frame.height >= max(1, int(elapsed * 0.9))
                and frame["datetime"].max() >= expected_tail)

    # A finalized authoritative series takes precedence over display-only copies.
    ready_progress = {
        "done": 1, "total": 1, "percent": 100.0, "stage": "分时数据已就绪", "failed": 0, "current": None,
    }
    if _complete(local, "1m"):
        return local, "1m", None, "ready", ready_progress
    if closed and _complete(cached, frequency):
        return _project(state, cached, asset, symbol, day, raw_basis, frequency), frequency, provider, "ready", ready_progress
    if (session_started and not closed and frequency == "1m" and current_enough(cached)
            and (local.is_empty() or local["datetime"].max() < cached["datetime"].max())):
        return _project(state, cached, asset, symbol, day, raw_basis, frequency), frequency, provider, "ready", ready_progress
    if session_started and not closed and current_enough(local):
        return local, "1m", None, "ready", ready_progress

    def fill(report) -> bool:
        best, freq, name = cached, frequency, provider
        steps = ("1m", "5m", "archive")
        step_labels = {"1m": "尝试获取 1 分钟分时", "5m": "尝试获取 5 分钟分时", "archive": "尝试获取历史归档分时"}
        for idx, target in enumerate(steps):
            if state.page_data_jobs.stopping.is_set():
                return False
            report(idx, len(steps), step_labels[target], current=day.isoformat())
            if target == "5m" and (not closed or kline_sync.historical_minute_chart_frequency(asset) is None):
                continue
            if target == "archive" and (not closed or asset == "index"):
                continue
            try:
                if target == "archive":
                    incoming = kline_sync.fetch_archived_chart_minute(symbol, day)
                elif target == "1m" and not closed and not cached.is_empty() and frequency == "1m":
                    incoming = kline_sync.fetch_minute_window(
                        symbol, cached["datetime"].max().replace(tzinfo=CN_TZ),
                        now, asset, capset=state.capabilities, raw_basis=raw_basis,
                    )
                else:
                    incoming = kline_sync.fetch_minute_single(
                        symbol, day, asset_type=asset, capset=state.capabilities, raw_basis=raw_basis, freq=target,
                    )
                incoming = kline_sync._valid_reload_minutes(
                    incoming, [symbol], datetime.combine(day, time(9, 25)), datetime.combine(day, time(15)),
                )
            except ProviderRequestError:
                continue
            if incoming.is_empty():
                continue
            incoming = incoming.unique("datetime", keep="last").sort("datetime")
            target_freq = "5m" if target == "archive" else target
            if target_freq == frequency and not cached.is_empty():
                incoming = pl.concat([cached, incoming], how="diagonal_relaxed").unique("datetime", keep="last").sort("datetime")
            if best.is_empty() or target_freq == "1m" or not _complete(best, freq):
                best, freq, name = incoming, target_freq, "BaoStock" if target == "archive" else None
            if not closed or _complete(best, freq):
                break
        if (not best.is_empty() and not best.equals(cached)
                and not state.page_data_jobs.stopping.is_set() and source == kline_sync.minute_source_stamp()):
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_parquet(best.with_columns(pl.lit(freq).alias("_frequency"), pl.lit(name).alias("_provider")), path)
        if closed:
            return _complete(best, freq)
        return freq == "1m" and current_enough(best)

    pending = "ready"
    progress = ready_progress
    if session_day and (closed or session_started):
        jobs = state.page_data_jobs
        req_with_progress = getattr(jobs, "request_with_progress", None)
        if callable(req_with_progress):
            pending, progress = req_with_progress(
                ("minute-chart", key), fill, priority=priority, initial_stage="准备获取分时数据",
            )
        else:
            pending = jobs.request(("minute-chart", key), lambda: fill(lambda *args, **kwargs: None), priority=priority)
            progress = {
                "done": 1 if pending == "ready" else 0,
                "total": 1 if pending == "ready" else 0,
                "percent": 100.0 if pending == "ready" else None,
                "stage": "分时数据已就绪" if pending == "ready" else "准备获取分时数据",
                "failed": 0,
                "current": day.isoformat() if pending != "ready" else None,
            }
    if cached.is_empty() or (not local.is_empty() and frequency == "1m" and local.height >= cached.height):
        return local, "1m", None, pending, progress
    return _project(state, cached, asset, symbol, day, raw_basis, frequency), frequency, provider, pending, progress


def _complete(frame: pl.DataFrame, frequency: str) -> bool:
    expected = 240 if frequency == "1m" else 48
    return (not frame.is_empty() and frame["datetime"].n_unique() >= expected
            and frame["datetime"].max().time() >= time(15))


def _project(state, frame, asset, symbol, day, raw_basis, frequency):
    if frequency == "1m":
        return minute_adjust.apply_minute_adjustment(frame, state.repo.store.data_dir, asset) if raw_basis else frame
    from app.services.periodic_klines import _project_minutes

    daily = state.repo.get_daily_asset(asset, symbol, day, day, columns=["date", "close", "raw_close"])
    return _project_minutes(frame, daily)
