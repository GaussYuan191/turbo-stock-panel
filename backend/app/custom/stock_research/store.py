"""Durable snapshots and stock-specific research journal."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


class JournalConflictError(ValueError):
    pass


class EntryNotFoundError(ValueError):
    pass


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


class ResearchStore:
    def __init__(self, root: Path):
        self.path = root / "stock_research.sqlite3"

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                CREATE TABLE IF NOT EXISTS snapshots (
                    symbol TEXT NOT NULL, dataset TEXT NOT NULL,
                    saved_at TEXT NOT NULL, origin TEXT NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY (symbol, dataset)
                );
                CREATE TABLE IF NOT EXISTS journal (
                    symbol TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY (symbol, id)
                );
            """)
            with db:
                yield db

    def snapshot(self, symbol: str, dataset: str) -> dict | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT saved_at, origin, payload FROM snapshots WHERE symbol=? AND dataset=?",
                (symbol, dataset),
            ).fetchone()
        return (
            {"saved_at": row["saved_at"], "origin": row["origin"], "data": json.loads(row["payload"])}
            if row else None
        )

    def save_snapshots(self, entries: list[tuple[str, str, dict | list]], *,
                       origin: str = "公开 A 股数据", saved_at: str | None = None,
                       import_only: bool = False) -> tuple[str, int]:
        stamp = saved_at or utc_now()
        rows = [(symbol, dataset, stamp, origin, json.dumps(payload, ensure_ascii=False, allow_nan=False))
                for symbol, dataset, payload in entries]
        update = ("DO NOTHING" if import_only else
                  "DO UPDATE SET saved_at=excluded.saved_at, origin=excluded.origin, payload=excluded.payload "
                  "WHERE excluded.saved_at >= snapshots.saved_at")
        with self._connect() as db:
            cursor = db.executemany(
                "INSERT INTO snapshots VALUES (?, ?, ?, ?, ?) ON CONFLICT(symbol, dataset) " + update, rows,
            )
            return stamp, cursor.rowcount

    @staticmethod
    def _entry(row: sqlite3.Row) -> dict:
        return {**json.loads(row["payload"]), **{key: row[key] for key in
                ("symbol", "id", "kind", "created_at", "updated_at")}}

    def journal(self, symbol: str | None = None) -> list[dict]:
        order = " ORDER BY created_at DESC, id"
        where, args = (" WHERE symbol=?", (symbol,)) if symbol is not None else ("", ())
        with self._connect() as db:
            return [self._entry(row) for row in db.execute("SELECT * FROM journal" + where + order, args)]

    def save_entry(self, symbol: str, kind: str, data: dict, *, entry_id: str | None = None,
                   expected: str | None = None) -> dict:
        stamp = utc_now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            thesis_id = data.get("thesis_id")
            if thesis_id and not db.execute(
                "SELECT 1 FROM journal WHERE symbol=? AND id=? AND kind='thesis'", (symbol, thesis_id),
            ).fetchone():
                raise ValueError("关联论点不存在或属于其他股票")
            payload = json.dumps(data, ensure_ascii=False)
            if entry_id is None:
                entry_id = str(uuid4())
                created = stamp
                db.execute("INSERT INTO journal VALUES (?, ?, ?, ?, ?, ?)",
                           (symbol, entry_id, kind, created, stamp, payload))
            else:
                row = db.execute("SELECT * FROM journal WHERE symbol=? AND id=?", (symbol, entry_id)).fetchone()
                if row is None or row["kind"] != kind:
                    raise EntryNotFoundError("找不到该记录")
                if row["updated_at"] != expected:
                    raise JournalConflictError("记录已在别处更新，请重新读取后再保存")
                created = row["created_at"]
                db.execute("UPDATE journal SET updated_at=?, payload=? WHERE symbol=? AND id=?",
                           (stamp, payload, symbol, entry_id))
        return {**data, "symbol": symbol, "id": entry_id, "kind": kind, "created_at": created, "updated_at": stamp}

    def import_journal(self, rows: list[dict]) -> int:
        with self._connect() as db:
            cursor = db.executemany(
                "INSERT OR IGNORE INTO journal VALUES (?, ?, ?, ?, ?, ?)",
                [(row["symbol"], row["id"], row["kind"], row["created_at"], row["updated_at"],
                  json.dumps(row["data"], ensure_ascii=False)) for row in rows],
            )
            return cursor.rowcount
