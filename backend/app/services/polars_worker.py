"""Spawn-isolated Polars heavy compute worker (P2-3).

Moves heavy Polars DataFrame computations (such as cold ``_load_enriched_history``
slow-path rebuilds) into a disposable child process using ``spawn`` context
and Arrow IPC temp-file transfer. If Polars/Rust panics, segfaults, or OOMs in
the child, the FastAPI main process stays alive, records recovery metrics, and
raises a clean ``PolarsWorkerError``.
"""
from __future__ import annotations

import contextlib
import logging
import multiprocessing as mp
import os
import shutil
import tempfile
import threading
import time
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

logger = logging.getLogger(__name__)


class PolarsWorkerError(RuntimeError):
    """Raised when an isolated Polars worker crashes, times out, or errors."""

    def __init__(self, message: str, *, code: str = "WORKER_ERROR", exit_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code


_STATS_LOCK = threading.Lock()
_STATS: dict[str, Any] = {
    "total_runs": 0,
    "succeeded_runs": 0,
    "crash_recoveries": 0,
    "timeout_count": 0,
    "last_error": None,
    "last_run_ms": None,
}


def get_worker_status() -> dict[str, Any]:
    """Return current process-wide Polars worker health counters."""
    from app.config import settings

    with _STATS_LOCK:
        return {
            "enabled": bool(settings.polars_subprocess_isolation),
            "timeout_s": float(settings.polars_worker_timeout_s),
            **_STATS,
        }


def _worker_entry(
    task_kind: str,
    payload: dict[str, Any],
    out_ipc_path: str,
    err_file_path: str,
) -> None:
    """Top-level spawnable entry point (picklable on Windows & sys.frozen)."""
    os.environ.setdefault("POLARS_MAX_THREADS", "2")
    try:
        if task_kind == "selftest_crash":
            os._exit(int(payload.get("exit_code", 139)))

        if task_kind == "selftest_echo":
            rows = payload.get("rows") or [{"symbol": "600036.SH", "close": 42.0}]
            df = pl.DataFrame(rows)
            df.write_ipc(out_ipc_path)
            return

        if task_kind == "load_enriched_history":
            from app.services.screener import ScreenerService
            from app.tickflow.repository import KlineRepository

            data_dir = Path(payload["data_dir"])
            asset_type = str(payload.get("asset_type") or "stock")
            target_date = date.fromisoformat(str(payload["target_date"]))
            lookback_days = int(payload["lookback_days"])

            repo = KlineRepository(data_dir)
            svc = ScreenerService(repo, asset_type=asset_type)
            df = svc._load_enriched_history_slow(target_date, lookback_days)
            df.write_ipc(out_ipc_path)
            return

        raise ValueError(f"Unknown polars worker task_kind: {task_kind}")
    except Exception as exc:  # noqa: BLE001
        with contextlib.suppress(OSError):
            Path(err_file_path).write_text(str(exc), encoding="utf-8")
        os._exit(2)


def run_isolated_dataframe_task(
    task_kind: str,
    payload: dict[str, Any],
    *,
    timeout_s: float | None = None,
) -> pl.DataFrame:
    """Execute ``task_kind`` in a disposable spawn subprocess and read back its Arrow IPC DataFrame."""
    from app.config import settings

    effective_timeout = float(timeout_s if timeout_s is not None else settings.polars_worker_timeout_s)
    tmp_dir = Path(tempfile.mkdtemp(prefix="tsp-polars-worker-"))
    out_ipc = tmp_dir / "result.ipc"
    err_file = tmp_dir / "error.txt"
    started = time.monotonic()

    with _STATS_LOCK:
        _STATS["total_runs"] += 1

    try:
        ctx = mp.get_context("spawn")
        proc = ctx.Process(
            target=_worker_entry,
            args=(task_kind, dict(payload), str(out_ipc), str(err_file)),
            name=f"tsp-polars-{task_kind}",
        )
        proc.start()
        proc.join(timeout=effective_timeout)

        elapsed_ms = round((time.monotonic() - started) * 1000.0, 1)

        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=3.0)
            if proc.is_alive():
                proc.kill()
                proc.join(timeout=2.0)
            msg = f"Polars 子进程任务 {task_kind} 超时 ({effective_timeout:g}s)，已终止隔离进程"
            with _STATS_LOCK:
                _STATS["timeout_count"] += 1
                _STATS["last_error"] = msg
                _STATS["last_run_ms"] = elapsed_ms
            raise PolarsWorkerError(msg, code="WORKER_TIMEOUT", exit_code=proc.exitcode)

        if proc.exitcode != 0:
            err_detail = ""
            if err_file.is_file():
                try:
                    err_detail = err_file.read_text(encoding="utf-8", errors="replace").strip()
                except OSError:
                    err_detail = ""
            code = "WORKER_ERROR" if err_detail else "WORKER_CRASHED"
            msg = (
                f"Polars 子进程任务 {task_kind} 异常退出 (exit_code={proc.exitcode})"
                + (f": {err_detail}" if err_detail else "（主服务已隔离保护，未受影响）")
            )
            logger.warning("%s", msg)
            with _STATS_LOCK:
                _STATS["crash_recoveries"] += 1
                _STATS["last_error"] = msg
                _STATS["last_run_ms"] = elapsed_ms
            raise PolarsWorkerError(msg, code=code, exit_code=proc.exitcode)

        if not out_ipc.is_file():
            msg = f"Polars 子进程任务 {task_kind} 未产出 IPC 结果文件"
            with _STATS_LOCK:
                _STATS["crash_recoveries"] += 1
                _STATS["last_error"] = msg
                _STATS["last_run_ms"] = elapsed_ms
            raise PolarsWorkerError(msg, code="WORKER_CRASHED", exit_code=0)

        df = pl.read_ipc(out_ipc)
        with _STATS_LOCK:
            _STATS["succeeded_runs"] += 1
            _STATS["last_run_ms"] = elapsed_ms
        return df
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
