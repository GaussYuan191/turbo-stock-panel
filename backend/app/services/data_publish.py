"""统一的数据写入发布边界与维表单飞协调器 (Web / EXE / macOS 一致)."""
from __future__ import annotations

import logging
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

_LOCKS_GUARD = threading.Lock()
_INSTRUMENT_LOCKS: dict[tuple[str, str], threading.Lock] = {}


def _instrument_lock(data_dir: Path, asset: str) -> threading.Lock:
    key = (str(data_dir), asset)
    with _LOCKS_GUARD:
        lock = _INSTRUMENT_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _INSTRUMENT_LOCKS[key] = lock
        return lock


def _catalog_frame(repo, asset: str):
    if asset == "stock":
        return repo.get_instruments()
    if asset == "index":
        return repo.get_index_instruments()
    if asset == "etf":
        return repo.get_etf_instruments()
    return None


def publish_instruments_updated(repo, asset: str = "stock") -> None:
    """维表更新后的统一缓存失效入口。"""
    from app.api.data import invalidate_data_cache
    from app.services import strategy_cache
    from app.services.screener import ScreenerService

    if asset == "stock":
        repo.reload_instruments()
        invalidate_data_cache("instruments")
        ScreenerService.clear_history_cache("stock")
        strategy_cache.clear_cache(repo.store.data_dir)
    elif asset == "index":
        invalidate_data_cache("index_instruments")
    elif asset == "etf":
        invalidate_data_cache("etf_instruments")
        ScreenerService.clear_history_cache("etf")
        strategy_cache.clear_cache(repo.store.data_dir)


def ensure_instruments_synced(repo, asset: str = "stock", *, force: bool = False) -> int:
    """同一 (data_dir, asset) 维表补齐共享一个单飞锁，避免启动/选股/自愈重复抓取。"""
    from app.services import index_sync, instrument_sync

    lock = _instrument_lock(repo.store.data_dir, asset)
    with lock:
        if not force:
            existing = _catalog_frame(repo, asset)
            if existing is not None and not existing.is_empty():
                return 0
        if asset == "stock":
            rows = instrument_sync.sync_instruments(repo.store.data_dir)
        elif asset == "index":
            rows = index_sync.sync_index_instruments(repo, pull_index=True, pull_etf=False)
        elif asset == "etf":
            rows = index_sync.sync_etf_instruments(repo)
        else:
            return 0
        if rows:
            publish_instruments_updated(repo, asset)
        return int(rows or 0)


def publish_daily_updated(repo, asset: str = "stock", *, quote_service=None) -> None:
    """日K/指标写入后的统一发布与缓存失效入口。"""
    from app.api.data import invalidate_data_cache, invalidate_storage_cache
    from app.api.overview import invalidate_overview_cache
    from app.services import abnormal_moves, strategy_cache
    from app.services.screener import ScreenerService

    invalidate_data_cache()
    invalidate_storage_cache()
    invalidate_overview_cache()
    ScreenerService.clear_history_cache(asset)
    if repo is not None and getattr(getattr(repo, "store", None), "data_dir", None) is not None:
        strategy_cache.clear_cache(repo.store.data_dir)
    if asset in ("stock", "index"):
        abnormal_moves.invalidate_cache()
    if quote_service is not None:
        quote_service.notify_data_updated("daily")
