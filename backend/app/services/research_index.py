"""Lightweight local SQLite cross-module metadata index (P2-1).

Canonical sources remain Parquet (market data) and JSON (user data/export/backup).
``data/user_data/research_index.db`` is a purely derived, idempotently rebuildable
index linking closed trades, journal entries, AI analysis sessions, and strategy
guardian profiles with market regime buckets for fast AI/agent memory retrieval.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.services import journal as journal_svc
from app.services import regime_builder
from app.services.guardian_store import GuardianStore
from app.strategy import lots as lots_domain

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()
_STRONG_STATES = frozenset({"strong", "lean_strong", "bull", "offensive"})
_WEAK_STATES = frozenset({"weak", "lean_weak", "bear", "defensive", "panic"})

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS closed_trades (
    id TEXT PRIMARY KEY,
    symbol TEXT,
    name TEXT,
    buy_date TEXT,
    sell_date TEXT,
    realized_pnl REAL,
    realized_pnl_pct REAL,
    r_multiple REAL,
    behavior_tags TEXT,
    note TEXT,
    regime TEXT
);
CREATE INDEX IF NOT EXISTS idx_trades_symbol ON closed_trades(symbol);
CREATE INDEX IF NOT EXISTS idx_trades_sell_date ON closed_trades(sell_date);
CREATE INDEX IF NOT EXISTS idx_trades_regime ON closed_trades(regime);

CREATE TABLE IF NOT EXISTS journal_entries (
    trade_date TEXT PRIMARY KEY,
    mood TEXT,
    discipline_score REAL,
    summary TEXT,
    plans_text TEXT,
    regime TEXT
);
CREATE INDEX IF NOT EXISTS idx_journal_regime ON journal_entries(regime);

CREATE TABLE IF NOT EXISTS ai_sessions (
    session_id TEXT PRIMARY KEY,
    title TEXT,
    created_at TEXT,
    saved_strategies TEXT,
    summary_text TEXT
);

CREATE TABLE IF NOT EXISTS strategy_profiles (
    strategy_id TEXT PRIMARY KEY,
    name TEXT,
    status TEXT,
    status_reason TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS index_meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def index_db_path(data_dir: Path | str) -> Path:
    return Path(data_dir) / "user_data" / "research_index.db"


def _bucket_regime(raw_state: str | None) -> str:
    s = (raw_state or "").strip().lower()
    if not s:
        return ""
    if s in _STRONG_STATES:
        return "strong"
    if s in _WEAK_STATES:
        return "weak"
    return "neutral"


def _load_regime_map(data_dir: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        rows = regime_builder.load_regime_history(data_dir)
    except Exception:  # noqa: BLE001
        return out
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        day = str(row.get("date") or row.get("trade_date") or "")[:10]
        state = str(row.get("state") or row.get("regime") or "")
        if day:
            out[day] = _bucket_regime(state)
    return out


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def rebuild_index(data_dir: Path | str, *, strategy_engine: Any = None) -> dict[str, Any]:
    """Idempotently rebuild ``research_index.db`` from canonical JSON stores."""
    root = Path(data_dir)
    db_path = index_db_path(root)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_suffix(".db.tmp")
    regime_map = _load_regime_map(root)

    try:
        closed_trades = lots_domain.load_closed_trades(root)
    except Exception:  # noqa: BLE001
        closed_trades = []

    try:
        journal_entries = journal_svc.list_entries(limit=500)
    except Exception:  # noqa: BLE001
        journal_entries = []

    ai_sessions: list[dict[str, Any]] = []
    try:
        from app.custom.trade_ai_analysis import store as trade_ai_store

        ai_sessions = trade_ai_store.list_sessions(root, limit=200)
    except Exception:  # noqa: BLE001
        ai_sessions = []

    try:
        guardian_profiles = GuardianStore(root).list_profiles()
    except Exception:  # noqa: BLE001
        guardian_profiles = []

    rebuilt_at = datetime.now(UTC).isoformat(timespec="seconds")

    with _LOCK:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        conn = sqlite3.connect(str(tmp_path))
        try:
            conn.executescript(_SCHEMA_SQL)
            cur = conn.cursor()

            trade_count = 0
            for idx, t in enumerate(closed_trades):
                if not isinstance(t, dict):
                    continue
                tid = str(t.get("id") or f"trade_{idx}")
                buy_date = str(t.get("buy_date") or "")[:10]
                sell_date = str(t.get("sell_date") or "")[:10]
                regime = regime_map.get(buy_date) or regime_map.get(sell_date) or ""
                tags = t.get("behavior_tags") or []
                tags_json = json.dumps(tags if isinstance(tags, list) else [], ensure_ascii=False)
                cur.execute(
                    """
                    INSERT OR REPLACE INTO closed_trades
                    (id, symbol, name, buy_date, sell_date, realized_pnl, realized_pnl_pct,
                     r_multiple, behavior_tags, note, regime)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tid,
                        str(t.get("symbol") or "").upper(),
                        str(t.get("name") or ""),
                        buy_date,
                        sell_date,
                        _safe_float(t.get("realized_pnl")),
                        _safe_float(t.get("realized_pnl_pct")),
                        _safe_float(t.get("r_multiple")),
                        tags_json,
                        str(t.get("note") or ""),
                        regime,
                    ),
                )
                trade_count += 1

            journal_count = 0
            for e in journal_entries:
                if not isinstance(e, dict):
                    continue
                tdate = str(e.get("trade_date") or "")[:10]
                if not tdate:
                    continue
                plans = e.get("tomorrow_plans") or []
                plans_text = " | ".join(
                    f"{p.get('target') or p.get('symbol') or ''} {p.get('condition') or ''} {p.get('action') or ''}".strip()
                    for p in plans
                    if isinstance(p, dict)
                )
                summary = " ".join(
                    str(e.get(k) or "").strip()
                    for k in ("summary", "reflection", "lessons", "market_note", "note")
                    if e.get(k)
                )[:2000]
                cur.execute(
                    """
                    INSERT OR REPLACE INTO journal_entries
                    (trade_date, mood, discipline_score, summary, plans_text, regime)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tdate,
                        str(e.get("mood") or ""),
                        _safe_float(e.get("discipline_score")),
                        summary,
                        plans_text[:2000],
                        regime_map.get(tdate, ""),
                    ),
                )
                journal_count += 1

            session_count = 0
            for s in ai_sessions:
                if not isinstance(s, dict):
                    continue
                sid = str(s.get("id") or s.get("session_id") or "")
                if not sid:
                    continue
                saved = s.get("saved_strategies") or []
                saved_ids = ",".join(
                    str(item.get("strategy_id") or "")
                    for item in saved
                    if isinstance(item, dict) and item.get("strategy_id")
                )
                summary_text = " ".join([
                    str(s.get("title") or ""),
                    str(s.get("ai_report_markdown") or "")[:1000],
                    str((s.get("profile") or {}).get("name") or "") if isinstance(s.get("profile"), dict) else "",
                ]).strip()
                cur.execute(
                    """
                    INSERT OR REPLACE INTO ai_sessions
                    (session_id, title, created_at, saved_strategies, summary_text)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        sid,
                        str(s.get("title") or sid),
                        str(s.get("created_at") or s.get("updated_at") or ""),
                        saved_ids,
                        summary_text[:2000],
                    ),
                )
                session_count += 1

            strategy_count = 0
            for p in guardian_profiles:
                if not isinstance(p, dict):
                    continue
                stid = str(p.get("strategy_id") or "")
                if not stid:
                    continue
                name = stid
                if strategy_engine is not None:
                    try:
                        name = str(strategy_engine.get(stid).meta.get("name") or stid)
                    except Exception:  # noqa: BLE001
                        name = stid
                cur.execute(
                    """
                    INSERT OR REPLACE INTO strategy_profiles
                    (strategy_id, name, status, status_reason, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        stid,
                        name,
                        str(p.get("status") or "active"),
                        str(p.get("status_reason") or ""),
                        str(p.get("updated_at") or ""),
                    ),
                )
                strategy_count += 1

            cur.execute(
                "INSERT OR REPLACE INTO index_meta (key, value) VALUES (?, ?)",
                ("rebuilt_at", rebuilt_at),
            )
            conn.commit()
        finally:
            conn.close()

        os.replace(tmp_path, db_path)

    return {
        "closed_trades": trade_count,
        "journal_entries": journal_count,
        "ai_sessions": session_count,
        "strategy_profiles": strategy_count,
        "rebuilt_at": rebuilt_at,
        "db_path": str(db_path),
    }


def search_trading_memory(
    data_dir: Path | str,
    *,
    query: str = "",
    regime: str = "",
    tag: str = "",
    symbol: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 20,
    auto_rebuild: bool = True,
) -> dict[str, Any]:
    """Search indexed trading records across trades, journals, AI sessions, and strategies."""
    root = Path(data_dir)
    db_path = index_db_path(root)
    if not db_path.is_file() and auto_rebuild:
        rebuild_index(root)

    safe_limit = max(1, min(int(limit or 20), 50))
    q = (query or "").strip()
    q_like = f"%{q}%"
    reg = _bucket_regime(regime) if regime else ""
    tg = (tag or "").strip()
    tg_like = f"%{tg}%"
    sym = (symbol or "").strip().upper()
    sym_like = f"%{sym}%"
    d_from = (date_from or "").strip()[:10]
    d_to = (date_to or "").strip()[:10]

    trades_out: list[dict[str, Any]] = []
    journals_out: list[dict[str, Any]] = []
    sessions_out: list[dict[str, Any]] = []
    strategies_out: list[dict[str, Any]] = []

    if db_path.is_file():
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        try:
            # closed_trades
            where = ["1=1"]
            params: list[Any] = []
            if q:
                where.append("(symbol LIKE ? OR name LIKE ? OR note LIKE ? OR behavior_tags LIKE ?)")
                params.extend([q_like, q_like, q_like, q_like])
            if reg:
                where.append("regime = ?")
                params.append(reg)
            if tg:
                where.append("behavior_tags LIKE ?")
                params.append(tg_like)
            if sym:
                where.append("symbol LIKE ?")
                params.append(sym_like)
            if d_from:
                where.append("sell_date >= ?")
                params.append(d_from)
            if d_to:
                where.append("sell_date <= ?")
                params.append(d_to)
            params.append(safe_limit)
            for row in conn.execute(
                f"SELECT * FROM closed_trades WHERE {' AND '.join(where)} ORDER BY sell_date DESC LIMIT ?",
                params,
            ):
                d = dict(row)
                try:
                    d["behavior_tags"] = json.loads(d.get("behavior_tags") or "[]")
                except json.JSONDecodeError:
                    d["behavior_tags"] = []
                trades_out.append(d)

            # journal_entries
            jwhere = ["1=1"]
            jparams: list[Any] = []
            if q:
                jwhere.append("(summary LIKE ? OR plans_text LIKE ? OR mood LIKE ?)")
                jparams.extend([q_like, q_like, q_like])
            if reg:
                jwhere.append("regime = ?")
                jparams.append(reg)
            if sym:
                jwhere.append("plans_text LIKE ?")
                jparams.append(sym_like)
            if d_from:
                jwhere.append("trade_date >= ?")
                jparams.append(d_from)
            if d_to:
                jwhere.append("trade_date <= ?")
                jparams.append(d_to)
            jparams.append(safe_limit)
            for row in conn.execute(
                f"SELECT * FROM journal_entries WHERE {' AND '.join(jwhere)} ORDER BY trade_date DESC LIMIT ?",
                jparams,
            ):
                journals_out.append(dict(row))

            # ai_sessions
            swhere = ["1=1"]
            sparams: list[Any] = []
            if q:
                swhere.append("(title LIKE ? OR summary_text LIKE ? OR saved_strategies LIKE ?)")
                sparams.extend([q_like, q_like, q_like])
            if d_from:
                swhere.append("created_at >= ?")
                sparams.append(d_from)
            if d_to:
                swhere.append("substr(created_at, 1, 10) <= ?")
                sparams.append(d_to)
            sparams.append(safe_limit)
            for row in conn.execute(
                f"SELECT * FROM ai_sessions WHERE {' AND '.join(swhere)} ORDER BY created_at DESC LIMIT ?",
                sparams,
            ):
                sessions_out.append(dict(row))

            # strategy_profiles
            pwhere = ["1=1"]
            pparams: list[Any] = []
            if q:
                pwhere.append("(strategy_id LIKE ? OR name LIKE ? OR status LIKE ? OR status_reason LIKE ?)")
                pparams.extend([q_like, q_like, q_like, q_like])
            pparams.append(safe_limit)
            for row in conn.execute(
                f"SELECT * FROM strategy_profiles WHERE {' AND '.join(pwhere)} ORDER BY updated_at DESC LIMIT ?",
                pparams,
            ):
                strategies_out.append(dict(row))
        finally:
            conn.close()

    total_hits = len(trades_out) + len(journals_out) + len(sessions_out) + len(strategies_out)
    return {
        "query": q,
        "filters": {
            "regime": reg or None,
            "tag": tg or None,
            "symbol": sym or None,
            "date_from": d_from or None,
            "date_to": d_to or None,
        },
        "total_hits": total_hits,
        "trades": trades_out,
        "journal_entries": journals_out,
        "ai_sessions": sessions_out,
        "strategies": strategies_out,
    }
