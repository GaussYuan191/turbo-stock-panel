"""Additive compacted read-acceleration store for Parquet tables.

Preserves all canonical ``date=YYYY-MM-DD/part.parquet`` partitions untouched.
Builds read-only derived artifacts under ``data/cache/read_store/``:
- ``kline_daily_enriched_hot.ipc``: uncompressed Arrow IPC of the last 360 trading
  days (zero-copy ``memory_map=True`` reads in ~2-5 ms).
- ``kline_daily_enriched_years/year=YYYY.parquet``: yearly LZ4 Parquet files
  sorted by ``["symbol", "date"]`` with row_group_size=100_000 for fast
  single-symbol 9-year Row-Group pruned scans (~5-10 ms).
- ``{table}_compact.parquet``: single LZ4 Parquet file per small/index/ETF table
  (replacing thousands of 5 KB daily files).

Any miss, stale generation, or I/O error returns ``None`` so callers fall back
transparently to the canonical ``date=*`` scan path.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from app.parquet import scan_daily_parquet, scan_enriched_parquet

logger = logging.getLogger(__name__)

READ_STORE_VERSION = 1
HOT_WINDOW_TRADING_DAYS = 360
ROW_GROUP_SIZE = 100_000

COMPACT_TABLES: tuple[str, ...] = (
    "kline_index_daily",
    "kline_index_enriched",
    "kline_etf_enriched",
)


def _replace_with_retry(src: Path, dst: Path, *, attempts: int = 10, delay_s: float = 0.25) -> None:
    last: PermissionError | None = None
    for i in range(attempts):
        try:
            src.replace(dst)
            return
        except PermissionError as exc:
            last = exc
            if i < attempts - 1:
                time.sleep(delay_s)
    if last is not None:
        raise last


def _scan_table_partitions(table_dir: Path) -> list[tuple[date, Path, int]]:
    """Return sorted ``(date, part_path, mtime_ns)`` for canonical partitions."""
    if not table_dir.is_dir():
        return []
    out: list[tuple[date, Path, int]] = []
    for entry in table_dir.iterdir():
        if not entry.is_dir() or not entry.name.startswith("date="):
            continue
        try:
            d = date.fromisoformat(entry.name[5:])
        except ValueError:
            continue
        part = entry / "part.parquet"
        try:
            st = part.stat()
        except OSError:
            continue
        out.append((d, part, st.st_mtime_ns))
    out.sort(key=lambda item: item[0])
    return out


def _scan_tail_partitions(
    table_dir: Path,
    *,
    max_d: date | None,
    built_at_ns: int,
    start: date | None,
    end: date | None,
    check_existing_mtime: bool = True,
) -> list[str]:
    """Return paths of partitions newer than the compacted snapshot, skipping needless stat() calls."""
    if not table_dir.is_dir():
        return []
    mtime_floor = (max_d - timedelta(days=7)) if (max_d is not None and check_existing_mtime) else None
    tail_files: list[tuple[date, str]] = []
    for entry in table_dir.iterdir():
        if not entry.name.startswith("date="):
            continue
        try:
            d = date.fromisoformat(entry.name[5:])
        except ValueError:
            continue
        if start is not None and d < start:
            continue
        if end is not None and d > end:
            continue
        if (
            max_d is not None
            and d <= max_d
            and (not check_existing_mtime or (mtime_floor is not None and d < mtime_floor))
        ):
            continue
        if not entry.is_dir():
            continue
        part = entry / "part.parquet"
        try:
            st = part.stat()
        except OSError:
            continue
        if (max_d is not None and d > max_d) or st.st_mtime_ns > built_at_ns:
            tail_files.append((d, str(part)))
    tail_files.sort(key=lambda item: item[0])
    return [path for _, path in tail_files]


def _is_daily_table(table: str) -> bool:
    return table in {"kline_daily", "kline_index_daily", "kline_etf_daily"}


def _scan_files(table: str, files: list[str]) -> pl.LazyFrame:
    if _is_daily_table(table):
        return scan_daily_parquet(files, glob=False)
    return scan_enriched_parquet(files, glob=False)


class ReadStore:
    """Thread-safe additive read cache manager for one ``data_dir``."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.root = self.data_dir / "cache" / "read_store"
        self.manifest_path = self.root / "manifest.json"
        self._lock = threading.Lock()
        self._manifest_cache: tuple[int, int, dict[str, Any]] | None = None
        self._building = False
        self._build_thread: threading.Thread | None = None

    def _load_manifest(self) -> dict[str, Any]:
        try:
            st = self.manifest_path.stat()
        except OSError:
            return {"version": READ_STORE_VERSION, "tables": {}}
        with self._lock:
            cached = self._manifest_cache
            if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                return cached[2]
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("version") != READ_STORE_VERSION:
                return {"version": READ_STORE_VERSION, "tables": {}}
            if not isinstance(data.get("tables"), dict):
                data["tables"] = {}
        except Exception:  # noqa: BLE001
            return {"version": READ_STORE_VERSION, "tables": {}}
        with self._lock:
            self._manifest_cache = (st.st_mtime_ns, st.st_size, data)
        return data

    def _save_manifest(self, manifest: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.manifest_path.with_name(self.manifest_path.name + ".tmp")
        tmp.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        _replace_with_retry(tmp, self.manifest_path)
        with self._lock:
            self._manifest_cache = None

    def invalidate(self, table: str | None = None) -> None:
        """Invalidate in-memory manifest cache and optionally drop a stale table entry."""
        with self._lock:
            self._manifest_cache = None
        if table is None or not self.manifest_path.is_file():
            return
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("tables"), dict) and table in data["tables"]:
                data["tables"].pop(table, None)
                self._save_manifest(data)
        except Exception:  # noqa: BLE001
            logger.debug("read_store invalidate failed for %s", table, exc_info=True)

    def _overlay_tail(
        self,
        table: str,
        base: pl.DataFrame,
        *,
        max_date_str: str | None,
        built_at_ns: int,
        start: date | None,
        end: date | None,
        symbols: list[str] | None,
        columns: list[str] | None,
        check_existing_mtime: bool = True,
    ) -> pl.DataFrame:
        table_dir = self.data_dir / table
        max_d = date.fromisoformat(max_date_str) if max_date_str else None
        tail_files = _scan_tail_partitions(
            table_dir,
            max_d=max_d,
            built_at_ns=built_at_ns,
            start=start,
            end=end,
            check_existing_mtime=check_existing_mtime,
        )
        if not tail_files:
            if columns:
                keep = [c for c in columns if c in base.columns]
                return base.select(keep)
            return base
        try:
            lf = _scan_files(table, tail_files)
            if start is not None:
                lf = lf.filter(pl.col("date") >= start)
            if end is not None:
                lf = lf.filter(pl.col("date") <= end)
            if symbols is not None:
                lf = lf.filter(pl.col("symbol").is_in(symbols))
            if columns:
                names = lf.collect_schema().names()
                keep = [c for c in columns if c in names]
                lf = lf.select(keep)
            tail = lf.collect()
        except Exception:
            logger.debug("read_store tail overlay failed for %s", table, exc_info=True)
            raise
        if base.is_empty():
            return tail.sort(["symbol", "date"]) if {"symbol", "date"}.issubset(tail.columns) else tail
        if tail.is_empty():
            if columns:
                keep = [c for c in columns if c in base.columns]
                return base.select(keep)
            return base
        if columns:
            base = base.select([c for c in columns if c in base.columns])
        merged = pl.concat([base, tail], how="diagonal_relaxed")
        if {"symbol", "date"}.issubset(merged.columns):
            merged = merged.unique(subset=["symbol", "date"], keep="last").sort(["symbol", "date"])
        return merged

    def read_enriched(
        self,
        start: date,
        end: date,
        *,
        symbols: list[str] | None = None,
        columns: list[str] | None = None,
        generation: str | None = None,
    ) -> pl.DataFrame | None:
        """Read ``kline_daily_enriched`` via hot IPC mmap or yearly Parquet, else ``None``."""
        manifest = self._load_manifest()
        entry = (manifest.get("tables") or {}).get("kline_daily_enriched")
        if not isinstance(entry, dict):
            return None
        if generation is not None and entry.get("generation") != generation:
            return None
        built_at_ns = int(entry.get("built_at_ns") or 0)
        hot_min_str = entry.get("hot_min_date")
        hot_max_str = entry.get("hot_max_date")
        compacted_max_str = entry.get("compacted_max_date")

        # Require both symbol/date for safe tail deduplication and sorting.
        scan_cols = None
        if columns is not None:
            scan_cols = list(dict.fromkeys(["symbol", "date", *columns]))

        hot_path = self.root / "kline_daily_enriched_hot.ipc"
        if hot_min_str and hot_path.is_file() and start >= date.fromisoformat(hot_min_str):
            try:
                base = pl.read_ipc(hot_path, memory_map=True)
                if scan_cols is not None:
                    base = base.select([c for c in scan_cols if c in base.columns])
                base = base.filter((pl.col("date") >= start) & (pl.col("date") <= end))
                if symbols is not None:
                    base = base.filter(pl.col("symbol").is_in(symbols))
                merged = self._overlay_tail(
                    "kline_daily_enriched",
                    base,
                    max_date_str=hot_max_str,
                    built_at_ns=built_at_ns,
                    start=start,
                    end=end,
                    symbols=symbols,
                    columns=scan_cols,
                    check_existing_mtime=(generation is None),
                )
                if columns is not None:
                    return merged.select([c for c in columns if c in merged.columns])
                return merged
            except Exception:  # noqa: BLE001
                logger.debug("read_store hot IPC read failed, falling back", exc_info=True)
                return None

        years_dir = self.root / "kline_daily_enriched_years"
        if not years_dir.is_dir():
            return None
        year_files: list[str] = []
        for yr in range(start.year, end.year + 1):
            p = years_dir / f"year={yr}.parquet"
            if p.is_file():
                year_files.append(str(p))
        if not year_files:
            return None
        try:
            lf = scan_enriched_parquet(year_files, glob=False).filter(
                (pl.col("date") >= start) & (pl.col("date") <= end)
            )
            if symbols is not None:
                lf = lf.filter(pl.col("symbol").is_in(symbols))
            if scan_cols is not None:
                names = lf.collect_schema().names()
                lf = lf.select([c for c in scan_cols if c in names])
            base = lf.collect()
            merged = self._overlay_tail(
                "kline_daily_enriched",
                base,
                max_date_str=compacted_max_str,
                built_at_ns=built_at_ns,
                start=start,
                end=end,
                symbols=symbols,
                columns=scan_cols,
                check_existing_mtime=(generation is None),
            )
            if {"symbol", "date"}.issubset(merged.columns):
                merged = merged.sort(["symbol", "date"])
            if columns is not None:
                return merged.select([c for c in columns if c in merged.columns])
            return merged
        except Exception:  # noqa: BLE001
            logger.debug("read_store yearly parquet read failed, falling back", exc_info=True)
            return None

    def read_compact_table(
        self,
        table: str,
        *,
        start: date | None = None,
        end: date | None = None,
        symbols: list[str] | None = None,
        columns: list[str] | None = None,
    ) -> pl.DataFrame | None:
        """Read a compacted single-file table with tail overlay, else ``None``."""
        manifest = self._load_manifest()
        entry = (manifest.get("tables") or {}).get(table)
        if not isinstance(entry, dict):
            return None
        compact_path = self.root / f"{table}_compact.parquet"
        if not compact_path.is_file():
            return None
        built_at_ns = int(entry.get("built_at_ns") or 0)
        compacted_max_str = entry.get("compacted_max_date")
        scan_cols = None
        if columns is not None:
            scan_cols = list(dict.fromkeys(["symbol", "date", *columns]))
        try:
            lf = _scan_files(table, [str(compact_path)])
            if start is not None:
                lf = lf.filter(pl.col("date") >= start)
            if end is not None:
                lf = lf.filter(pl.col("date") <= end)
            if symbols is not None:
                lf = lf.filter(pl.col("symbol").is_in(symbols))
            if scan_cols is not None:
                names = lf.collect_schema().names()
                lf = lf.select([c for c in scan_cols if c in names])
            base = lf.collect()
            merged = self._overlay_tail(
                table,
                base,
                max_date_str=compacted_max_str,
                built_at_ns=built_at_ns,
                start=start,
                end=end,
                symbols=symbols,
                columns=scan_cols,
            )
            if columns is not None:
                return merged.select([c for c in columns if c in merged.columns])
            return merged
        except Exception:  # noqa: BLE001
            logger.debug("read_store compact read failed for %s", table, exc_info=True)
            return None

    def build_table(self, table: str, *, generation: str | None = None) -> bool:
        """Build or refresh compacted read-store artifacts for ``table``."""
        table_dir = self.data_dir / table
        parts = _scan_table_partitions(table_dir)
        if not parts:
            return False
        t0 = time.perf_counter()
        self.root.mkdir(parents=True, exist_ok=True)
        built_at_ns = time.time_ns()
        max_date = parts[-1][0]

        if table == "kline_daily_enriched":
            years_dir = self.root / "kline_daily_enriched_years"
            years_dir.mkdir(parents=True, exist_ok=True)
            by_year: dict[int, list[str]] = {}
            for d, part, _ in parts:
                by_year.setdefault(d.year, []).append(str(part))
            for yr, files in sorted(by_year.items()):
                df_y = (
                    scan_enriched_parquet(files, glob=False)
                    .collect(engine="streaming")
                    .sort(["symbol", "date"])
                )
                out_y = years_dir / f"year={yr}.parquet"
                tmp_y = out_y.with_name(out_y.name + ".tmp")
                df_y.write_parquet(
                    tmp_y,
                    compression="lz4",
                    row_group_size=ROW_GROUP_SIZE,
                    statistics=True,
                )
                _replace_with_retry(tmp_y, out_y)
                del df_y

            hot_parts = parts[-HOT_WINDOW_TRADING_DAYS:]
            hot_min_date = hot_parts[0][0]
            hot_max_date = hot_parts[-1][0]
            df_hot = (
                scan_enriched_parquet([str(p) for _, p, _ in hot_parts], glob=False)
                .collect(engine="streaming")
                .sort(["symbol", "date"])
            )
            hot_path = self.root / "kline_daily_enriched_hot.ipc"
            tmp_hot = hot_path.with_name(hot_path.name + ".tmp")
            df_hot.write_ipc(tmp_hot, compression="uncompressed")
            _replace_with_retry(tmp_hot, hot_path)
            del df_hot

            manifest = self._load_manifest()
            manifest.setdefault("tables", {})[table] = {
                "built_at_ns": built_at_ns,
                "generation": generation,
                "compacted_max_date": max_date.isoformat(),
                "hot_min_date": hot_min_date.isoformat(),
                "hot_max_date": hot_max_date.isoformat(),
                "partition_count": len(parts),
            }
            self._save_manifest(manifest)
            logger.info(
                "read_store built %s (%d partitions, %d years, hot %s~%s) in %.2fs",
                table, len(parts), len(by_year), hot_min_date, hot_max_date, time.perf_counter() - t0,
            )
            return True

        files = [str(p) for _, p, _ in parts]
        df = _scan_files(table, files).collect(engine="streaming")
        if {"symbol", "date"}.issubset(df.columns):
            df = df.sort(["symbol", "date"])
        out = self.root / f"{table}_compact.parquet"
        tmp = out.with_name(out.name + ".tmp")
        df.write_parquet(
            tmp,
            compression="lz4",
            row_group_size=ROW_GROUP_SIZE,
            statistics=True,
        )
        _replace_with_retry(tmp, out)
        del df

        manifest = self._load_manifest()
        manifest.setdefault("tables", {})[table] = {
            "built_at_ns": built_at_ns,
            "generation": generation,
            "compacted_max_date": max_date.isoformat(),
            "partition_count": len(parts),
        }
        self._save_manifest(manifest)
        logger.info(
            "read_store built %s (%d partitions) in %.2fs",
            table, len(parts), time.perf_counter() - t0,
        )
        return True

    def is_fresh(self, table: str, *, generation: str | None = None) -> bool:
        manifest = self._load_manifest()
        entry = (manifest.get("tables") or {}).get(table)
        if not isinstance(entry, dict):
            return False
        if generation is not None and entry.get("generation") != generation:
            return False
        if table == "kline_daily_enriched":
            if not (self.root / "kline_daily_enriched_hot.ipc").is_file():
                return False
        elif not (self.root / f"{table}_compact.parquet").is_file():
            return False
        parts = _scan_table_partitions(self.data_dir / table)
        if not parts:
            return True
        max_d = parts[-1][0].isoformat()
        if entry.get("compacted_max_date") != max_d:
            return False
        return int(entry.get("partition_count") or 0) == len(parts)

    def ensure_fresh_async(self, repo) -> None:
        """Start a single-flight background thread to build/refresh stale read-store tables."""
        with self._lock:
            if self._building:
                return
            self._building = True

        def _worker() -> None:
            try:
                try:
                    gen = repo.get_matrix_data_generation("stock")
                except Exception:  # noqa: BLE001
                    gen = None
                if not self.is_fresh("kline_daily_enriched", generation=gen):
                    self.build_table("kline_daily_enriched", generation=gen)
                for tbl in COMPACT_TABLES:
                    if not self.is_fresh(tbl):
                        self.build_table(tbl)
            except Exception:  # noqa: BLE001
                logger.warning("read_store background build failed", exc_info=True)
            finally:
                with self._lock:
                    self._building = False

        t = threading.Thread(target=_worker, name="read-store-builder", daemon=True)
        self._build_thread = t
        t.start()
