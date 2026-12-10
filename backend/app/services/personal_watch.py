"""Shared projection for the holdings section and personal monitoring."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from math import isfinite
from pathlib import Path

from app.services import preferences, watchlist
from app.strategy import lots

logger = logging.getLogger(__name__)
PREFERENCE = "personal_monitoring_enabled"


@dataclass(frozen=True)
class WatchTarget:
    symbol: str
    qty: float
    accounts: tuple[tuple[str, float], ...]
    saved: bool
    focused: bool
    group_ids: tuple[str, ...]


@dataclass(frozen=True)
class PersonalWatch:
    targets: tuple[WatchTarget, ...]
    symbols: frozenset[str]


def enabled() -> bool:
    return preferences.load().get(PREFERENCE) is True


def _stamp(path: Path) -> tuple[int, int, int] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


def _membership_revision(data_dir: Path) -> tuple:
    user_data = data_dir / "user_data"
    return (
        watchlist.revision(), _stamp(user_data / "watchlist.parquet"),
        lots.revision(), _stamp(user_data / "lots"),
    )


def revision(data_dir: Path) -> tuple:
    return (*_membership_revision(data_dir), enabled())


def read(data_dir: Path) -> PersonalWatch:
    return _read(data_dir, _membership_revision(data_dir))


@lru_cache(maxsize=8)
def _holding_accounts(data_dir: Path, revision: tuple) -> dict[str, dict[str, float]]:
    if revision[-1] is None:
        return {}
    by_symbol: dict[str, dict[str, float]] = {}
    for lot in lots.load_all(data_dir):
        symbol = lot.get("symbol", "")
        qty = lot.get("qty")
        if not symbol or isinstance(qty, bool) or not isinstance(qty, (float, int)) or not isfinite(qty) or qty <= 0:
            continue
        accounts = by_symbol.setdefault(symbol, {})
        account = lot["account"]
        accounts[account] = accounts.get(account, 0) + qty
    return by_symbol


def holdings(data_dir: Path) -> frozenset[str]:
    return frozenset(_holding_accounts(data_dir, (lots.revision(), _stamp(data_dir / "user_data" / "lots"))))


@lru_cache(maxsize=8)
def _read(data_dir: Path, revision: tuple) -> PersonalWatch:
    saved = {entry["symbol"]: entry for entry in watchlist.list_symbols()}
    by_symbol = _holding_accounts(data_dir, revision[-2:])
    focused = [symbol for symbol, entry in saved.items() if entry.get("focused")]
    targets = []
    for symbol in dict.fromkeys([*by_symbol, *focused]):
        entry = saved.get(symbol, {})
        accounts = tuple(by_symbol.get(symbol, {}).items())
        targets.append(WatchTarget(
            symbol=symbol,
            qty=sum(qty for _, qty in accounts),
            accounts=accounts,
            saved=symbol in saved,
            focused=bool(entry.get("focused")),
            group_ids=tuple(entry.get("group_ids") or ()),
        ))
    return PersonalWatch(tuple(targets), frozenset(t.symbol for t in targets))


def notification_symbols(data_dir: Path | None) -> frozenset[str] | None:
    """None keeps the legacy scope. An unreadable personal list permits no stock alerts."""
    if not enabled():
        return None
    if data_dir is None:
        return frozenset()
    try:
        return read(data_dir).symbols
    except Exception:
        logger.exception("读取个人盯盘失败，已暂停个人提醒")
        return frozenset()


def filter_alerts(events: list[dict], symbols: frozenset[str] | None) -> list[dict]:
    if symbols is None:
        return events
    return [
        event for event in events
        if event.get("source") in ("paper", "depth") or event.get("symbol") in symbols
    ]
