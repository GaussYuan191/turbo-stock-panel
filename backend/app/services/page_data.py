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
    done: int = 0
    total: int = 0
    stage: str = ""
    failed: int = 0
    current: str | None = None


def _format_progress(entry: Preparation) -> dict:
    percent: float | None = None
    if entry.total > 0:
        percent = round(min(100.0, max(0.0, (entry.done / entry.total) * 100.0)), 1)
    return {
        "done": entry.done,
        "total": entry.total,
        "percent": percent,
        "stage": entry.stage,
        "failed": entry.failed,
        "current": entry.current,
    }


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
        status, _ = self.request_with_progress(
            key, lambda _report: work(), priority=priority, ready_ttl_s=ready_ttl_s,
        )
        return status

    def request_with_progress(
        self,
        key: Hashable,
        work: Callable[[Callable[..., None]], bool],
        *,
        priority: Literal["foreground", "history", "market"] = "foreground",
        ready_ttl_s: float = 20,
        initial_stage: str = "",
    ) -> tuple[str, dict]:
        with self._lock:
            entry = self._jobs.get(key)
            if entry is not None and (entry.status == "loading" or time.monotonic() < entry.retry_at):
                return entry.status, _format_progress(entry)
            if self.stopping.is_set():
                return "retrying", {
                    "done": 0,
                    "total": 0,
                    "percent": None,
                    "stage": "服务正在停止",
                    "failed": 0,
                    "current": None,
                }
            capacity = 128 if priority == "foreground" else 112
            if len(self._jobs) >= capacity and entry is None:
                finished = next((k for k, job in self._jobs.items() if job.status != "loading"), None)
                if finished is None:
                    return "retrying", {
                        "done": 0,
                        "total": 0,
                        "percent": None,
                        "stage": "任务队列繁忙，等待重试",
                        "failed": 0,
                        "current": None,
                    }
                self._jobs.pop(finished)
            entry = entry or Preparation()
            entry.status = "loading"
            entry.done = 0
            entry.total = 0
            entry.stage = initial_stage
            entry.failed = 0
            entry.current = None
            self._jobs[key] = entry
            self._jobs.move_to_end(key)
            snapshot = _format_progress(entry)
            executor = {"foreground": self._foreground, "history": self._history, "market": self._market}[priority]
            executor.submit(self._run, entry, work, ready_ttl_s)
            return entry.status, snapshot

    def _run(self, entry: Preparation, work: Callable[[Callable[..., None]], bool], ready_ttl_s: float) -> None:
        def report(
            done: int,
            total: int,
            stage: str = "",
            *,
            failed: int | None = None,
            current: str | None = None,
        ) -> None:
            with self._lock:
                entry.done = max(0, int(done))
                entry.total = max(0, int(total))
                if stage:
                    entry.stage = stage
                if failed is not None:
                    entry.failed = max(0, int(failed))
                entry.current = current

        try:
            ready = not self.stopping.is_set() and work(report)
        except Exception:  # noqa: BLE001 - one failed job must leave the queue usable
            logger.warning("页面后台取数失败", exc_info=True)
            ready = False
        with self._lock:
            entry.status = "ready" if ready else "retrying"
            entry.failures = 0 if ready else min(5, entry.failures + 1)
            entry.retry_at = time.monotonic() + (ready_ttl_s if ready else 5 * 2 ** entry.failures)
            entry.current = None
            if ready:
                if entry.total <= 0:
                    entry.total = 1
                entry.done = entry.total
                entry.stage = "准备完成"
            elif not entry.stage:
                entry.stage = "等待重试"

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


def _fallback_progress(status: str, stage: str = "") -> dict:
    done = 1 if status == "ready" else 0
    total = 1 if status == "ready" else 0
    return {
        "done": done,
        "total": total,
        "percent": 100.0 if status == "ready" else None,
        "stage": stage or ("准备完成" if status == "ready" else ("等待重试" if status == "retrying" else "准备中")),
        "failed": 0,
        "current": None,
    }


def prepare_daily(state, symbol: str, asset: str, start: date, end: date, *, priority="foreground") -> str:
    status, _ = prepare_daily_with_progress(state, symbol, asset, start, end, priority=priority)
    return status


def prepare_daily_with_progress(
    state, symbol: str, asset: str, start: date, end: date, *, priority="foreground",
) -> tuple[str, dict]:
    repo = state.repo

    def work(report) -> bool:
        report(0, 2, f"检查 {symbol} 日K缺口", current=symbol)
        report(1, 2, f"补齐 {symbol} 日K与指标", current=symbol)
        frame = daily_bootstrap.ensure_history(
            repo, state.capabilities, symbol, asset, start, end, missing_only=True,
            on_updated=lambda _: _publish_daily(state, asset),
            cancel_event=state.page_data_jobs.stopping,
        )
        return not frame.is_empty() or not daily_bootstrap.missing_windows(repo, symbol, asset, frame, start, end)

    key = ("daily", asset, symbol, start, end, daily_bootstrap.completed_end(end), preferences.data_source_stamp())
    jobs = state.page_data_jobs
    req_with_progress = getattr(jobs, "request_with_progress", None)
    if callable(req_with_progress):
        return req_with_progress(
            key, work, priority=priority, ready_ttl_s=300, initial_stage=f"检查 {symbol} 日K缺口",
        )
    status = jobs.request(key, lambda: work(lambda *args, **kwargs: None), priority=priority, ready_ttl_s=300)
    return status, _fallback_progress(status, f"补齐 {symbol} 日K与指标")


def prepare_screener(state, asset: str, end: date, bars: int) -> dict:
    """Prepare only the trading sessions required by the daily strategy pool."""
    finish = daily_bootstrap.completed_end(end)
    first_available = date(1990, 1, 1)
    span = max(0, min((finish - first_available).days, bars * 2 + 35))
    days = daily_bootstrap.trading_sessions(finish - timedelta(days=span), finish)
    if len(days) < bars:
        return {
            "status": "retrying",
            "as_of": None,
            "progress": _fallback_progress("retrying", "交易日历史不足，等待重试"),
        }
    days = days[-bars:]
    key = ("screener", asset, days[0], days[-1], preferences.data_source_stamp())
    jobs = state.page_data_jobs
    req_with_progress = getattr(jobs, "request_with_progress", None)
    if callable(req_with_progress):
        status, progress = req_with_progress(
            key,
            lambda report: _prepare_screener(state, asset, days, report=report),
            priority="market",
            ready_ttl_s=3600,
            initial_stage="检查标的列表与本地覆盖",
        )
    else:
        status = jobs.request(
            key, lambda: _prepare_screener(state, asset, days), priority="market", ready_ttl_s=3600,
        )
        progress = _fallback_progress(status, "准备选股行情与指标")
    return {"status": status, "as_of": days[-1].isoformat(), "progress": progress}


def _prepare_screener(state, asset: str, days: list[date], report: Callable[..., None] | None = None) -> bool:
    from app.jobs.daily_pipeline import _refresh_instruments_view
    from app.services import index_sync, instrument_sync

    def _emit(
        done: int,
        total: int,
        stage: str,
        *,
        failed: int | None = None,
        current: str | None = None,
    ) -> None:
        if report is not None:
            report(done, total, stage, failed=failed, current=current)

    _emit(0, 0, "检查标的列表")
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
    _emit(0, 0, f"检查本地日K覆盖 ({len(catalog)} 只)")
    stored = repo.get_persisted_enriched_range(start, end, ["symbol", "date"], asset_type=asset)
    covered: dict[str, set[date]] = {}
    day_counts: dict[date, int] = {}
    if stored is not None:
        for symbol, day in stored.iter_rows():
            covered.setdefault(symbol, set()).add(day)
            day_counts[day] = day_counts.get(day, 0) + 1
    # 按请求窗口长度自适应全市场就绪阈值：
    # 策略池仅请求 71 个交易日时，stored 只查 [days[0], days[-1]]，
    # 固定 200 的阈值会导致 fast-ready 数学上永不可达。
    broad_threshold = max(100, int(len(catalog) * 0.5))
    broad_days = sorted(d for d, cnt in day_counts.items() if cnt >= broad_threshold)
    required_broad = 200 if len(days) >= 200 else max(1, len(days) - 2)
    if (
        len(broad_days) >= required_broad
        and days[-1] in day_counts
        and day_counts[days[-1]] >= int(len(catalog) * 0.85)
    ):
        _emit(1, 1, "本地行情与指标已就绪", failed=0)
        return True
    check_threshold = 180 if len(days) >= 200 else max(1, len(days) - 5)
    check_days = [d for d in days if d >= broad_days[0]] if len(broad_days) >= check_threshold and days[-1] in broad_days else days
    changed = False

    def remember_update(_: str) -> None:
        nonlocal changed
        changed = True
    missing = []
    fields = [column for column in ("symbol", "listing_date") if column in catalog.columns]
    for row in catalog.select(fields).iter_rows(named=True):
        symbol = row["symbol"]
        listed = parse_listing_date(row.get("listing_date"))
        if not any(day not in covered.get(symbol, ()) for day in check_days if listed is None or day >= listed):
            continue
        missing.append(symbol)

    if not missing:
        _emit(1, 1, "本地行情与指标已就绪", failed=0)
        return True

    # 全市场/ETF 大范围缺失时优先复用批量同步或等待正在运行的管道任务，
    # 避免退化成数千次逐股 HTTP 请求风暴。
    if len(broad_days) < required_broad and (
        (asset == "stock" and len(catalog) >= 100 and len(missing) > 50)
        or (asset == "etf" and len(catalog) >= 50 and len(missing) > 20)
    ):
        batch_ready = _try_batch_prepare_screener(
            state, asset, catalog, start, end, days, required_broad, broad_threshold, _emit,
        )
        if batch_ready is not None:
            return batch_ready

    ready = True
    empty_count = 0
    consecutive_failures = 0
    failed_count = 0
    total = len(missing)
    already = max(0, len(catalog) - total)
    stage_label = f"补齐缺失日K与指标 (已覆盖 {already} 只)"
    for idx, symbol in enumerate(missing):
        if state.page_data_jobs.stopping.is_set():
            return False
        _emit(idx, total, stage_label, failed=failed_count, current=symbol)
        try:
            frame = daily_bootstrap.ensure_history(
                repo, state.capabilities, symbol, asset, start, end, missing_only=True, on_updated=remember_update,
                cancel_event=state.page_data_jobs.stopping,
            )
            if frame.is_empty():
                # 无异常返回空表通常是退市或长期停牌标的，不计入上游失败熔断。
                empty_count += 1
            consecutive_failures = 0
        except Exception:  # noqa: BLE001 - a single symbol may fail independently
            logger.debug("选股历史补齐待重试: %s", symbol, exc_info=True)
            ready = False
            consecutive_failures += 1
            failed_count += 1
        _emit(idx + 1, total, stage_label, failed=failed_count, current=symbol)
        if consecutive_failures >= 8:
            ready = False
            break
    if missing and not covered and not changed and empty_count == len(missing):
        ready = False
    if changed:
        _emit(total, total, "刷新指标与选股缓存", failed=failed_count)
        _publish_daily(state, asset)
    return ready


def _is_broadly_covered(repo, asset: str, catalog, days: list[date], required_broad: int, broad_threshold: int) -> bool:
    stored = repo.get_persisted_enriched_range(days[0], days[-1], ["symbol", "date"], asset_type=asset)
    if stored is None or stored.is_empty():
        return False
    day_counts: dict[date, int] = {}
    for _, day in stored.iter_rows():
        day_counts[day] = day_counts.get(day, 0) + 1
    broad_days = [d for d, cnt in day_counts.items() if cnt >= broad_threshold]
    return (
        len(broad_days) >= required_broad
        and days[-1] in day_counts
        and day_counts[days[-1]] >= int(len(catalog) * 0.85)
    )


def _try_batch_prepare_screener(
    state,
    asset: str,
    catalog,
    start: date,
    end: date,
    days: list[date],
    required_broad: int,
    broad_threshold: int,
    emit: Callable[..., None],
) -> bool | None:
    """尝试以管道/批量方式补齐大范围缺失的股票或 ETF 日K；无权限或不支持时返回 None 交回旧路径。"""
    from datetime import datetime as _dt
    from datetime import time as _time

    from app.data_providers import custom as custom_sources
    from app.services import index_sync, pipeline_jobs
    from app.tickflow.capabilities import Cap

    repo = state.repo
    capset = state.capabilities
    daily_provider = preferences.get_daily_data_provider()
    daily_allowed = (
        daily_provider != "tickflow" and custom_sources.provider_has_dataset(daily_provider, "daily")
    ) or (capset is not None and capset.has(Cap.KLINE_DAILY_BATCH))
    if not daily_allowed:
        return None

    if asset == "stock":
        snap = pipeline_jobs.job_store.recent_snapshot(1)
        active_id = snap.get("active_id") if isinstance(snap, dict) else None
        if active_id:
            emit(0, 100, "等待全市场数据同步任务完成")
            while not state.page_data_jobs.stopping.is_set():
                job = pipeline_jobs.job_store.get(active_id)
                if not job or job.get("status") not in ("pending", "running"):
                    break
                pct = int(job.get("progress") or 0)
                emit(pct, 100, str(job.get("stage") or "全市场数据同步中"))
                state.page_data_jobs.stopping.wait(2.0)
            if state.page_data_jobs.stopping.is_set():
                return False
            return _is_broadly_covered(repo, asset, catalog, days, required_broad, broad_threshold)

        # 未有活跃管道任务时，直接通过单飞 job_store 启动全市场补齐，看板与侧栏同步可见进度。
        from app.jobs import daily_pipeline

        job_id, is_new = pipeline_jobs.job_store.create()
        if not is_new:
            return _try_batch_prepare_screener(
                state, asset, catalog, start, end, days, required_broad, broad_threshold, emit,
            )
        if not pipeline_jobs.try_acquire_run_slot(job_id):
            pipeline_jobs.job_store.fail(job_id, "已有数据任务在运行，请稍后重试")
            return False
        qs = getattr(state, "quote_service", None)
        try:
            def _progress(stage: str, pct: int, msg: str, stage_pct: int | None = None, skip_log: bool = False) -> None:
                pipeline_jobs.job_store.progress(job_id, stage, pct, msg, stage_pct=stage_pct, skip_log=skip_log)
                emit(pct, 100, msg)

            if qs:
                with qs.paused():
                    result = pipeline_jobs.run_with_capacity(
                        job_id, lambda: daily_pipeline.run_now(repo, capset, on_progress=_progress),
                    )
            else:
                result = pipeline_jobs.run_with_capacity(
                    job_id, lambda: daily_pipeline.run_now(repo, capset, on_progress=_progress),
                )
            pipeline_jobs.job_store.succeed(job_id, result)
        except Exception as exc:  # noqa: BLE001
            logger.warning("选股批量补齐股票日K失败: %s", exc)
            pipeline_jobs.job_store.fail(job_id, str(exc))
            return False
        finally:
            pipeline_jobs.release_run_slot(job_id)
            repo.refresh_cache()
            _publish_daily(state, "stock")
        return _is_broadly_covered(repo, asset, catalog, days, required_broad, broad_threshold)

    if asset == "etf":
        etf_symbols = sorted(set(catalog["symbol"].drop_nulls().to_list())) if "symbol" in catalog.columns else []
        if not etf_symbols:
            return False
        emit(0, max(1, len(etf_symbols)), "批量补齐 ETF 日K与指标")
        try:
            if capset is not None and (
                capset.has(Cap.ADJ_FACTOR)
                or (
                    preferences.get_adj_factor_provider() != "tickflow"
                    and custom_sources.provider_has_dataset(preferences.get_adj_factor_provider(), "adj_factor")
                )
            ):
                try:
                    adj_path = repo.store.data_dir / "adj_factor_etf" / "all.parquet"
                    history_start = _dt.combine(start, _time.min)
                    adj_start = index_sync.etf_adj_factor_window_start(adj_path, history_start)
                    index_sync.sync_etf_adj_factor(
                        etf_symbols, repo, capset,
                        start_time=adj_start, end_time=_dt.combine(end, _time.max),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("ETF 除权因子自动补齐失败 (继续拉取日K): %s", exc)
            index_sync.sync_and_persist_etf_daily(
                repo, capset,
                start_date=_dt.combine(start, _time.min),
                end_date=_dt.combine(end, _time.max),
                on_chunk_done=lambda cur, tot: emit(cur, max(1, tot), "批量补齐 ETF 日K与指标"),
            )
            repo.refresh_index_views()
            _publish_daily(state, "etf")
        except Exception as exc:  # noqa: BLE001
            logger.warning("选股批量补齐 ETF 日K失败: %s", exc)
            return False
        return _is_broadly_covered(repo, asset, catalog, days, required_broad, broad_threshold)

    return None
