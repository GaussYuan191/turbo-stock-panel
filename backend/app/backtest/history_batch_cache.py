"""Persistent cache for batch historical backtests (today + past 7 days)."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import threading
import time
from collections import OrderedDict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.market_time import cn_today

logger = logging.getLogger(__name__)

CACHE_DIR_NAME = "history_batch_cache"
CACHE_RETENTION_DAYS = 7
_MAX_MEM_ENTRIES = 4
_CACHE_KEY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_[a-f0-9]{12}$")

_lock = threading.Lock()
_mem_cache: OrderedDict[str, tuple[int, int, dict[str, Any]]] = OrderedDict()


def _cache_dir(data_dir: Path) -> Path:
    return data_dir / "user_data" / CACHE_DIR_NAME


def _cache_path(data_dir: Path, cache_key: str) -> Path:
    return _cache_dir(data_dir) / f"{cache_key}.json"


def _meta_path(path: Path) -> Path:
    return path.with_name(f"{path.stem}.meta.json")


def _remember_mem_unlocked(key: str, mtime_ns: int, size: int, entry: dict[str, Any]) -> None:
    _mem_cache[key] = (mtime_ns, size, entry)
    _mem_cache.move_to_end(key)
    while len(_mem_cache) > _MAX_MEM_ENTRIES:
        _mem_cache.popitem(last=False)


def _is_valid_cache_key(cache_key: str) -> bool:
    return bool(_CACHE_KEY_RE.match(cache_key))


# Bump for changes to signal, execution, or evidence semantics. Old files remain
# in history, but a fresh run must not hit a result computed by the old rules.
_HISTORY_BATCH_PROTOCOL = "research-v4"
_UNAVAILABLE_EGEN_TOKEN = "unavailable"


def _enriched_generation_token(
    data_dir: Path,
    asset_type: str,
    *,
    end: date | None = None,
) -> str:
    """Resolve the range-scoped enriched publication generation token (fail-closed)."""
    from app.enriched_generation import (
        EnrichedGenerationUnavailableError,
        enriched_publication_incomplete,
        get_enriched_generation_snapshot,
    )

    if enriched_publication_incomplete(data_dir, asset_type):
        raise EnrichedGenerationUnavailableError(
            "enriched publication is incomplete; refusing cached reuse"
        )
    snap = get_enriched_generation_snapshot(data_dir, asset_type, initialize=False)
    if end is not None:
        return f"through:{end.isoformat()}:{snap.through(end)}"
    return f"gen:{snap.generation}"


def history_data_signature(
    data_dir: Path,
    asset_type: str,
    *,
    end: date | None = None,
) -> str:
    """Strategy defaults can also enable the market filter without a request flag."""
    from app.enriched_generation import EnrichedGenerationUnavailableError
    from app.services.daily_health import DailyIntegrityError
    from app.services.regime_builder import regime_path
    from app.services.strategy_fingerprint import daily_data_signature

    try:
        st = regime_path(data_dir).stat()
        regime = f"{st.st_mtime_ns}:{st.st_size}"
    except OSError:
        regime = "missing"
    try:
        egen = _enriched_generation_token(data_dir, asset_type, end=end)
    except (EnrichedGenerationUnavailableError, DailyIntegrityError, OSError):
        egen = _UNAVAILABLE_EGEN_TOKEN
    return f"{daily_data_signature(data_dir, asset_type)}:regime:{regime}:egen:{egen}"


def resolve_cache_data_signature(
    data_dir: Path,
    asset_type: str,
    *,
    end: date | None = None,
) -> str | None:
    """Return a cache-eligible signature, or None when enriched generation is unavailable/incomplete."""
    sig = history_data_signature(data_dir, asset_type, end=end)
    if f":egen:{_UNAVAILABLE_EGEN_TOKEN}" in sig:
        return None
    return sig


def history_batch_config_hash(config: Any) -> str:
    """Stable 12-char hash for a HistoryBatchConfig."""
    strategy_ids = sorted(set(getattr(config, "strategy_ids", None) or []))
    symbols = sorted(set(getattr(config, "symbols", None) or []))
    start = getattr(config, "start", None)
    end = getattr(config, "end", None)
    payload = {
        "strategy_ids": strategy_ids,
        "research_protocol": _HISTORY_BATCH_PROTOCOL,
        "symbols": symbols,
        "start": start.isoformat() if isinstance(start, date) else str(start or ""),
        "end": end.isoformat() if isinstance(end, date) else str(end or ""),
        "entry_fill": getattr(config, "entry_fill", None) or getattr(config, "matching", "close_t"),
        "exit_fill": getattr(config, "exit_fill", None) or getattr(config, "matching", "close_t"),
        "fees_pct": getattr(config, "fees_pct", 0.0002),
        "commission_pct": getattr(config, "commission_pct", None),
        "stamp_tax_pct": getattr(config, "stamp_tax_pct", None),
        "slippage_bps": getattr(config, "slippage_bps", 5.0),
        "max_positions": int(getattr(config, "max_positions", 5)),
        "max_exposure_pct": float(getattr(config, "max_exposure_pct", 1.0)),
        "initial_capital": float(getattr(config, "initial_capital", 1_000_000.0)),
        "position_sizing": str(getattr(config, "position_sizing", "equal")),
        "mode": str(getattr(config, "mode", "position")),
        "holding_days": int(getattr(config, "holding_days", 5)),
        "asset_type": str(getattr(config, "asset_type", "stock")),
        "regime_filter": getattr(config, "regime_filter", None),
        "match_regime_label": bool(getattr(config, "match_regime_label", False)),
        "price_basis": str(getattr(config, "price_basis", "qfq")),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]


def make_cache_key(cache_date: str, config_hash: str) -> str:
    return f"{cache_date}_{config_hash}"


def _read_entry_unlocked(path: Path, *, cache_in_memory: bool = True) -> dict[str, Any] | None:
    key = str(path)
    try:
        st = path.stat()
    except OSError:
        _mem_cache.pop(key, None)
        return None
    hit = _mem_cache.get(key)
    if hit is not None and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        _mem_cache.move_to_end(key)
        return hit[2]
    try:
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            return None
        entry = json.loads(text)
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取历史回测缓存失败 (%s): %s", path.name, exc)
        return None
    if not isinstance(entry, dict):
        return None
    if cache_in_memory:
        _remember_mem_unlocked(key, st.st_mtime_ns, st.st_size, entry)
    return entry


def read_cache(
    data_dir: Path,
    *,
    cache_date: str,
    config_hash: str,
    strategy_fingerprint: str,
    data_signature: str,
) -> dict[str, Any] | None:
    """Return cached batch result if date, config, strategies, and data all match."""
    if not data_signature or f":egen:{_UNAVAILABLE_EGEN_TOKEN}" in data_signature:
        return None
    cache_key = make_cache_key(cache_date, config_hash)
    path = _cache_path(data_dir, cache_key)
    with _lock:
        entry = _read_entry_unlocked(path)
    if entry is None:
        return None
    if (
        entry.get("cache_date") != cache_date
        or entry.get("config_hash") != config_hash
        or entry.get("strategy_fingerprint") != strategy_fingerprint
        or entry.get("data_signature") != data_signature
    ):
        return None
    result = entry.get("result")
    if not isinstance(result, dict):
        return None
    payload = {
        **result,
        "cached": True,
        "cache_key": cache_key,
        "cache_date": cache_date,
        "cached_at": entry.get("cached_at"),
    }
    if "daily_data_revisions" not in payload and isinstance(entry.get("daily_data_revisions"), dict):
        payload["daily_data_revisions"] = entry["daily_data_revisions"]
    return payload


def _prune_old_caches_unlocked(base: Path, *, today: date, retention_days: int) -> None:
    cutoff = (today - timedelta(days=retention_days)).isoformat()
    try:
        for file in base.glob("*.json"):
            if file.name.endswith(".meta.json"):
                prefix = file.name[:10]
                if len(prefix) == 10 and prefix[4] == "-" and prefix[7] == "-" and prefix < cutoff:
                    file.unlink(missing_ok=True)
                continue
            prefix = file.stem[:10]
            if len(prefix) == 10 and prefix[4] == "-" and prefix[7] == "-" and prefix < cutoff:
                _mem_cache.pop(str(file), None)
                file.unlink(missing_ok=True)
                _meta_path(file).unlink(missing_ok=True)
    except OSError:
        pass


def write_cache(
    data_dir: Path,
    *,
    cache_date: str,
    config_hash: str,
    strategy_fingerprint: str,
    data_signature: str,
    result: dict[str, Any],
    daily_data_revisions: dict[str, str] | None = None,
    retention_days: int = CACHE_RETENTION_DAYS,
    today: date | None = None,
) -> tuple[str, int]:
    """Persist batch result atomically and prune entries older than retention_days."""
    cache_key = make_cache_key(cache_date, config_hash)
    base = _cache_dir(data_dir)
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{cache_key}.json"
    cached_at = int(time.time() * 1000)

    summary = result.get("summary") if isinstance(result.get("summary"), dict) else {}
    config = result.get("config") if isinstance(result.get("config"), dict) else {}
    items = result.get("items") if isinstance(result.get("items"), list) else []

    total_returns = [
        float(it["stats"]["total_return"])
        for it in items
        if isinstance(it, dict)
        and it.get("status") == "ok"
        and isinstance(it.get("stats"), dict)
        and isinstance(it["stats"].get("total_return"), (int, float))
        and not isinstance(it["stats"].get("total_return"), bool)
        and math.isfinite(float(it["stats"]["total_return"]))
    ]
    total_return_avg = (sum(total_returns) / len(total_returns)) if total_returns else None
    strategy_names = (
        [str(it.get("strategy_name") or it.get("strategy_id") or "") for it in items[:5] if isinstance(it, dict)]
        if config.get("strategy_ids")
        else None
    )

    entry = {
        "cache_key": cache_key,
        "cache_date": cache_date,
        "cached_at": cached_at,
        "config_hash": config_hash,
        "strategy_fingerprint": strategy_fingerprint,
        "data_signature": data_signature,
        "daily_data_revisions": daily_data_revisions,
        "summary_meta": {
            "start": config.get("start"),
            "end": config.get("end"),
            "as_of": result.get("as_of"),
            "max_positions": config.get("max_positions"),
            "asset_type": config.get("asset_type"),
            "strategy_count": len(items),
            "succeeded": summary.get("succeeded", len(items)),
            "day_avg": (summary.get("day") or {}).get("avg_return"),
            "week_avg": (summary.get("week") or {}).get("avg_return"),
            "month_avg": (summary.get("month") or {}).get("avg_return"),
            "total_return_avg": total_return_avg,
            "strategy_names": strategy_names,
            "config": config,
        },
        "result": result,
    }

    with _lock:
        tmp = path.with_name(f"{path.name}.tmp")
        tmp.write_text(json.dumps(entry, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(tmp, path)
        meta_entry = {
            "cache_key": cache_key,
            "cache_date": cache_date,
            "cached_at": cached_at,
            "summary_meta": entry["summary_meta"],
        }
        meta_file = _meta_path(path)
        meta_tmp = meta_file.with_name(f"{meta_file.name}.tmp")
        try:
            meta_tmp.write_text(json.dumps(meta_entry, ensure_ascii=False, default=str), encoding="utf-8")
            os.replace(meta_tmp, meta_file)
        except OSError:
            meta_tmp.unlink(missing_ok=True)
        try:
            st = path.stat()
            _remember_mem_unlocked(str(path), st.st_mtime_ns, st.st_size, entry)
        except OSError:
            pass
        _prune_old_caches_unlocked(base, today=today or cn_today(), retention_days=retention_days)
    return cache_key, cached_at


def list_recent_caches(
    data_dir: Path,
    *,
    days: int = CACHE_RETENTION_DAYS,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """List cached batch runs from today and the past ``days`` calendar days."""
    base = _cache_dir(data_dir)
    if not base.exists():
        return []
    ref_today = today or cn_today()
    cutoff = (ref_today - timedelta(days=max(0, int(days)))).isoformat()
    entries: list[dict[str, Any]] = []
    with _lock:
        for file in base.glob("*.json"):
            if file.name.endswith(".meta.json"):
                continue
            if not _is_valid_cache_key(file.stem):
                continue
            prefix = file.stem[:10]
            if prefix < cutoff:
                continue
            entry: dict[str, Any] | None = None
            meta_file = _meta_path(file)
            if meta_file.is_file():
                try:
                    loaded = json.loads(meta_file.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        entry = loaded
                except (OSError, ValueError):
                    entry = None
            if entry is None:
                entry = _read_entry_unlocked(file, cache_in_memory=False)
            if entry is None:
                continue
            meta = entry.get("summary_meta") or {}
            entries.append(
                {
                    "cache_key": entry.get("cache_key") or file.stem,
                    "cache_date": entry.get("cache_date") or prefix,
                    "cached_at": entry.get("cached_at"),
                    "start": meta.get("start"),
                    "end": meta.get("end"),
                    "as_of": meta.get("as_of"),
                    "max_positions": meta.get("max_positions"),
                    "asset_type": meta.get("asset_type"),
                    "strategy_count": meta.get("strategy_count", 0),
                    "succeeded": meta.get("succeeded", 0),
                    "day_avg": meta.get("day_avg"),
                    "week_avg": meta.get("week_avg"),
                    "month_avg": meta.get("month_avg"),
                    "total_return_avg": meta.get("total_return_avg"),
                    "strategy_names": meta.get("strategy_names"),
                    "config": meta.get("config") or {},
                }
            )
    entries.sort(key=lambda item: int(item.get("cached_at") or 0), reverse=True)
    return entries


def load_cache_by_key(data_dir: Path, cache_key: str) -> dict[str, Any] | None:
    """Load a specific cached batch run by validated cache_key."""
    if not _is_valid_cache_key(cache_key):
        return None
    path = _cache_path(data_dir, cache_key)
    with _lock:
        entry = _read_entry_unlocked(path)
    if entry is None:
        return None
    result = entry.get("result")
    if not isinstance(result, dict):
        return None
    payload = {
        **result,
        "cached": True,
        "cache_key": cache_key,
        "cache_date": entry.get("cache_date"),
        "cached_at": entry.get("cached_at"),
    }
    if "daily_data_revisions" not in payload and isinstance(entry.get("daily_data_revisions"), dict):
        payload["daily_data_revisions"] = entry["daily_data_revisions"]
    return payload


def delete_cache_by_key(data_dir: Path, cache_key: str) -> bool:
    """Delete a cached batch run and its metadata file by validated cache_key."""
    if not _is_valid_cache_key(cache_key):
        return False
    path = _cache_path(data_dir, cache_key)
    meta = _meta_path(path)
    with _lock:
        existed = path.exists() or meta.exists()
        if not existed:
            return False
        _mem_cache.pop(str(path), None)
        path.unlink(missing_ok=True)
        meta.unlink(missing_ok=True)
    return True
