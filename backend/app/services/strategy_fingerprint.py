"""Fast, thread-safe fingerprints for strategy definitions and daily data."""
from __future__ import annotations

import hashlib
import threading
import time
from pathlib import Path
from typing import Any

_lock = threading.Lock()
_fp_cache: dict[tuple[str, int], tuple[float, dict[str, str], dict[str, int]]] = {}
_MEMO_TTL_S = 2.0


def invalidate_strategy_fingerprint() -> None:
    """Clear memoized strategy fingerprints after strategy/override edits."""
    with _lock:
        _fp_cache.clear()


def _stat_sig(path: Path | None) -> tuple[int, int]:
    if path is None:
        return (0, 0)
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)


def _compute_fingerprints(
    engine: Any,
    data_dir: Path,
) -> tuple[dict[str, str], dict[str, int]]:
    overrides_dir = data_dir / "user_data" / "strategy_overrides"
    raw_sigs: dict[str, tuple[tuple[int, int], tuple[int, int]]] = {}
    max_mtime_ns: dict[str, int] = {}
    children_map: dict[str, list[str]] = {}

    for entry in engine.list_strategies():
        sid = str(entry.get("id") or "").strip() if isinstance(entry, dict) else ""
        if not sid:
            continue
        strat = engine.get(sid)
        file_path = getattr(strat, "file_path", None)
        f_sig = _stat_sig(Path(file_path) if file_path else None)
        o_sig = _stat_sig(overrides_dir / f"{sid}.json")
        raw_sigs[sid] = (f_sig, o_sig)
        max_mtime_ns[sid] = max(f_sig[0], o_sig[0])
        comp = getattr(strat, "composite", None)
        if comp is not None and getattr(comp, "children", None):
            children_map[sid] = [str(c.strategy_id) for c in comp.children]

    fingerprints: dict[str, str] = {}
    mtimes_ms: dict[str, int] = {}
    for sid, (f_sig, o_sig) in raw_sigs.items():
        h = hashlib.md5()
        h.update(f"{sid}|{f_sig[0]}:{f_sig[1]}|{o_sig[0]}:{o_sig[1]}".encode())
        best_ns = max_mtime_ns[sid]
        for cid in sorted(children_map.get(sid, ())):
            c_f, c_o = raw_sigs.get(cid, ((0, 0), (0, 0)))
            h.update(f"|child:{cid}:{c_f[0]}:{c_f[1]}:{c_o[0]}:{c_o[1]}".encode())
            best_ns = max(best_ns, c_f[0], c_o[0])
        fingerprints[sid] = h.hexdigest()[:12]
        mtimes_ms[sid] = best_ns // 1_000_000
    return fingerprints, mtimes_ms


def strategy_file_fingerprints_with_mtimes(
    engine: Any,
    data_dir: Path,
) -> tuple[dict[str, str], dict[str, int]]:
    """Return ({strategy_id: fp12}, {strategy_id: latest_mtime_ms}) with 2s memoization."""
    if engine is None:
        return {}, {}
    rev = int(getattr(engine, "definition_revision", 0) or 0)
    key = (str(data_dir), rev)
    now = time.monotonic()
    with _lock:
        hit = _fp_cache.get(key)
        if hit is not None and (now - hit[0]) < _MEMO_TTL_S:
            return hit[1], hit[2]
    fps, mtimes_ms = _compute_fingerprints(engine, data_dir)
    with _lock:
        _fp_cache[key] = (now, fps, mtimes_ms)
    return fps, mtimes_ms


def strategy_file_fingerprints(engine: Any, data_dir: Path) -> dict[str, str]:
    fps, _ = strategy_file_fingerprints_with_mtimes(engine, data_dir)
    return fps


def global_strategy_fingerprint(engine: Any, data_dir: Path) -> str:
    """Single hash representing all loaded strategy files & overrides."""
    if engine is None:
        return "none"
    rev = int(getattr(engine, "definition_revision", 0) or 0)
    fps = strategy_file_fingerprints(engine, data_dir)
    h = hashlib.md5()
    h.update(f"rev:{rev}".encode())
    for sid in sorted(fps):
        h.update(f"|{sid}={fps[sid]}".encode())
    return h.hexdigest()[:16]


def daily_data_signature(data_dir: Path, asset_type: str = "stock") -> str:
    """Latest enriched partition date + parquet stat signature (plus instruments/financials for stock)."""
    subdir = "kline_daily_enriched" if asset_type == "stock" else "kline_etf_enriched"
    base = data_dir / subdir
    if not base.exists():
        return "missing"
    latest_name = ""
    latest_dir: Path | None = None
    try:
        for child in base.iterdir():
            if child.is_dir() and child.name.startswith("date=") and child.name > latest_name:
                latest_name = child.name
                latest_dir = child
    except OSError:
        return "error"
    if latest_dir is None:
        return "empty"
    st = _stat_sig(latest_dir / "part.parquet")
    base_sig = f"{latest_name}:{st[0]}:{st[1]}"
    if asset_type != "stock":
        return base_sig
    extra_parts = [
        f"inst:{_stat_sig(data_dir / 'instruments' / 'instruments.parquet')}",
        *[
            f"{tbl}:{_stat_sig(data_dir / 'financials' / tbl / 'part.parquet')}"
            for tbl in ("metrics", "income", "balance_sheet", "cash_flow", "shares", "dividends")
        ],
    ]
    extra_digest = hashlib.md5("|".join(extra_parts).encode("utf-8")).hexdigest()[:10]
    return f"{base_sig}:{extra_digest}"
