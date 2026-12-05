"""Acquire and retain the exact benchmark session for market resonance."""

from datetime import date
from pathlib import Path

from app.data_providers import custom
from app.services import kline_sync
from app.services.shared_work import SharedWork, WorkBusyError

from .storage import _read, _write

BENCHMARKS = frozenset({"000001.SH", "000300.SH", "399006.SZ"})
_ACQUIRE = SharedWork("research.resonance.acquire", max_entries=12, wait_timeout_s=15)


def _path(data_dir: Path, symbol: str, day: date) -> Path:
    return data_dir / "research_flow" / "benchmark_minute" / day.isoformat() / f"{symbol}.json"


def read_benchmark(data_dir: Path, symbol: str, day: date) -> dict:
    snapshot = _read(_path(data_dir, symbol, day))
    return snapshot or {"symbol": symbol, "date": day.isoformat(), "rows": [], "available_dates": [], "source": None}


def acquire_benchmark(data_dir: Path, symbol: str, day: date, capset) -> dict:
    stamp = kline_sync.minute_source_stamp()
    if stamp.provider == "tushare":
        return {**read_benchmark(data_dir, symbol, day), "status": "unsupported"}

    def acquire():
        old = read_benchmark(data_dir, symbol, day)
        provider = custom.get_provider(stamp.provider) if custom.provider_has_dataset(stamp.provider, "minute") else None
        fetch = getattr(provider, "get_recent_minute_closes", None)
        if callable(fetch):
            snapshot = fetch(symbol, day)
        else:
            rows = kline_sync.fetch_minute_single(symbol, day, "index", capset=capset, refresh=True)
            snapshot = {
                "source": stamp.provider,
                "available_dates": [day.isoformat()] if not rows.is_empty() else [],
                "rows": [
                    {"datetime": row["datetime"].isoformat(), "close": row["close"]}
                    for row in rows.iter_rows(named=True) if row["datetime"].date() == day
                ],
            }
        if stamp != kline_sync.minute_source_stamp():
            raise WorkBusyError("分钟数据源已变化，请重新获取")
        if not snapshot["rows"]:
            return {**old, "available_dates": snapshot["available_dates"], "status": "unavailable"}
        if len(old["rows"]) > len(snapshot["rows"]):
            return {**old, "status": "retained"}
        result = {**snapshot, "symbol": symbol, "date": day.isoformat(), "frequency": "1m"}
        _write(_path(data_dir, symbol, day), result)
        return {**result, "status": "acquired"}

    return _ACQUIRE.run((data_dir, symbol, day), acquire, ttl_s=0)
