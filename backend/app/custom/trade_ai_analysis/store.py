"""Atomic JSON storage for AI Trade Analysis profiles and sessions."""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_ID_RE = re.compile(r"^[a-z0-9_-]{3,48}$")
_LOCK = threading.Lock()

DEFAULT_PROFILES: list[dict[str, Any]] = [
    {
        "id": "pf_short_pullback",
        "name": "短线回踩波段",
        "holding_style": "short_swing",
        "boards": ["沪主板", "深主板", "创业板"],
        "exclude_st": True,
        "exclude_new_days": 30,
        "price_min": 5.0,
        "price_max": 120.0,
        "amount_min": 50_000_000.0,
        "market_cap_min": 2_000_000_000.0,
        "entry_tags": ["均线回踩", "缩量回调企稳"],
        "entry_notes": "趋势向上，回踩 MA10/MA20 缩量企稳后低吸",
        "entry_fill": "close_t",
        "regime_states": [],
        "stop_loss_pct": -6.0,
        "take_profit_pct": 18.0,
        "trailing_stop_pct": 7.0,
        "trailing_tp_activate_pct": 12.0,
        "trailing_tp_drawdown_pct": 5.0,
        "max_hold_days": 10,
        "exit_tags": ["跌破均线", "放量滞涨"],
        "exit_notes": "有效跌破 MA20 或超期不涨主动离场",
        "exit_fill": "close_t",
        "max_positions": 4,
        "max_exposure_pct": 1.0,
        "initial_capital": 200_000.0,
        "optimization_goal": "sharpe_balanced",
        "forbidden_rules": ["不追当日涨幅>6%", "不买一字涨停"],
        "notes": "",
    },
    {
        "id": "pf_trend_breakout",
        "name": "中线趋势突破",
        "holding_style": "mid_trend",
        "boards": ["沪主板", "深主板", "创业板", "科创板"],
        "exclude_st": True,
        "exclude_new_days": 60,
        "price_min": 8.0,
        "price_max": 200.0,
        "amount_min": 100_000_000.0,
        "market_cap_min": 5_000_000_000.0,
        "entry_tags": ["放量突破前高", "均线多头排列"],
        "entry_notes": "放量突破阶段平台，均线多头排列确认强度",
        "entry_fill": "close_t",
        "regime_states": [],
        "stop_loss_pct": -8.0,
        "take_profit_pct": 30.0,
        "trailing_stop_pct": 10.0,
        "trailing_tp_activate_pct": 15.0,
        "trailing_tp_drawdown_pct": 6.0,
        "max_hold_days": 30,
        "exit_tags": ["跌破均线", "趋势破位"],
        "exit_notes": "让利润奔跑，趋势不破不卖",
        "exit_fill": "open_t+1",
        "max_positions": 3,
        "max_exposure_pct": 1.0,
        "initial_capital": 500_000.0,
        "optimization_goal": "payoff_ratio",
        "forbidden_rules": ["不买高位连板", "单日换手率>20%剔除"],
        "notes": "",
    },
    {
        "id": "pf_ultra_short_first_yin",
        "name": "超短首阴反包",
        "holding_style": "ultra_short",
        "boards": ["沪主板", "深主板"],
        "exclude_st": True,
        "exclude_new_days": 30,
        "price_min": 4.0,
        "price_max": 80.0,
        "amount_min": 100_000_000.0,
        "market_cap_min": 2_000_000_000.0,
        "entry_tags": ["涨停后首阴", "缩量回调企稳"],
        "entry_notes": "强势涨停股次日首次回调不破关键位关注",
        "entry_fill": "close_t",
        "regime_states": [],
        "stop_loss_pct": -5.0,
        "take_profit_pct": 12.0,
        "trailing_stop_pct": 5.0,
        "trailing_tp_activate_pct": None,
        "trailing_tp_drawdown_pct": None,
        "max_hold_days": 3,
        "exit_tags": ["冲高回落", "次日不强"],
        "exit_notes": "快进快出，绝不拖成中长线",
        "exit_fill": "open_t+1",
        "max_positions": 3,
        "max_exposure_pct": 0.6,
        "initial_capital": 200_000.0,
        "optimization_goal": "drawdown",
        "forbidden_rules": ["不买一字涨停", "不追当日涨幅>7%"],
        "notes": "",
    },
]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _base_dir(data_dir: Path) -> Path:
    return data_dir / "user_data" / "trade_ai_analysis"


def _profiles_path(data_dir: Path) -> Path:
    return _base_dir(data_dir) / "profiles.json"


def _sessions_dir(data_dir: Path) -> Path:
    return _base_dir(data_dir) / "sessions"


def _validate_id(raw_id: str, label: str = "id") -> str:
    clean = (raw_id or "").strip().lower()
    if not _ID_RE.fullmatch(clean):
        raise ValueError(f"{label} 非法（仅允许小写字母、数字、下划线和短横线，长度 3–48）")
    return clean


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def list_profiles(data_dir: Path) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _read_json(_profiles_path(data_dir), None)
    if not isinstance(rows, list) or not rows:
        return [dict(p) for p in DEFAULT_PROFILES]
    return [r for r in rows if isinstance(r, dict)]


def upsert_profile(data_dir: Path, profile_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    pid = _validate_id(profile_id, "profile_id")
    item = dict(payload)
    item["id"] = pid
    item["updated_at"] = _now_iso()
    with _LOCK:
        p = _profiles_path(data_dir)
        rows = _read_json(p, None)
        if not isinstance(rows, list) or not rows:
            rows = [dict(d) for d in DEFAULT_PROFILES]
        updated = False
        for i, row in enumerate(rows):
            if isinstance(row, dict) and row.get("id") == pid:
                rows[i] = item
                updated = True
                break
        if not updated:
            rows.append(item)
        _atomic_write_json(p, rows)
    return item


def delete_profile(data_dir: Path, profile_id: str) -> bool:
    pid = _validate_id(profile_id, "profile_id")
    with _LOCK:
        p = _profiles_path(data_dir)
        rows = _read_json(p, None)
        if not isinstance(rows, list):
            return False
        kept = [r for r in rows if isinstance(r, dict) and r.get("id") != pid]
        if len(kept) == len(rows):
            return False
        _atomic_write_json(p, kept)
    return True


def _session_path(data_dir: Path, session_id: str) -> Path:
    sid = _validate_id(session_id, "session_id")
    root = _sessions_dir(data_dir).resolve()
    target = (root / f"{sid}.json").resolve()
    if target.parent != root:
        raise ValueError("session_id 路径非法")
    return target


def list_sessions(data_dir: Path, *, limit: int = 50) -> list[dict[str, Any]]:
    sdir = _sessions_dir(data_dir)
    if not sdir.is_dir():
        return []
    summaries: list[dict[str, Any]] = []
    with _LOCK:
        for path in sdir.glob("*.json"):
            data = _read_json(path, None)
            if not isinstance(data, dict) or not data.get("id"):
                continue
            summary_stats = ((data.get("diagnosis") or {}).get("summary") or {})
            summaries.append({
                "id": data["id"],
                "title": data.get("title") or "未命名分析",
                "created_at": data.get("created_at") or "",
                "updated_at": data.get("updated_at") or "",
                "paired_count": len(data.get("paired_trades") or []),
                "win_rate_pct": summary_stats.get("win_rate_pct"),
                "payoff_ratio": summary_stats.get("payoff_ratio"),
                "saved_strategies": data.get("saved_strategies") or [],
            })
    summaries.sort(key=lambda x: x.get("updated_at") or x.get("created_at") or "", reverse=True)
    return summaries[: max(1, min(limit, 200))]


def get_session(data_dir: Path, session_id: str) -> dict[str, Any] | None:
    path = _session_path(data_dir, session_id)
    with _LOCK:
        data = _read_json(path, None)
    return data if isinstance(data, dict) else None


def save_session(data_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    raw_id = (payload.get("id") or "").strip()
    if raw_id:
        sid = _validate_id(raw_id, "session_id")
    else:
        sid = f"ta_{int(time.time())}_{secrets.token_hex(3)}"
    path = _session_path(data_dir, sid)
    now = _now_iso()
    with _LOCK:
        existing = _read_json(path, None)
        created_at = existing.get("created_at", now) if isinstance(existing, dict) else now
        record = dict(payload)
        record["id"] = sid
        record["created_at"] = created_at
        record["updated_at"] = now
        if not record.get("title"):
            n = len(record.get("paired_trades") or [])
            record["title"] = f"交割单分析（{n}笔）"
        _atomic_write_json(path, record)
    return record


def append_saved_strategy_to_session(
    data_dir: Path,
    session_id: str,
    entry: dict[str, Any],
) -> None:
    path = _session_path(data_dir, session_id)
    with _LOCK:
        existing = _read_json(path, None)
        if not isinstance(existing, dict):
            return
        saved = list(existing.get("saved_strategies") or [])
        saved = [s for s in saved if s.get("strategy_id") != entry.get("strategy_id")]
        saved.append(entry)
        existing["saved_strategies"] = saved
        existing["updated_at"] = _now_iso()
        _atomic_write_json(path, existing)


def delete_session(data_dir: Path, session_id: str) -> bool:
    path = _session_path(data_dir, session_id)
    with _LOCK:
        if not path.is_file():
            return False
        path.unlink(missing_ok=True)
    return True
