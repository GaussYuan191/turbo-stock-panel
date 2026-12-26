"""项目级 Holdout Vault（锁定盲测仓）与不可绕过解锁审计。

在开发/调参/因子挖掘/AI 迭代阶段硬截断最近一段盲测期数据，防止研发过程中
无意识反复窥探样本外终端结果而导致自适应过拟合（Adaptive Overfitting）。
状态持久化于 ``data/user_data/holdout_vault.json``。
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

logger = logging.getLogger(__name__)

VAULT_FILENAME = "holdout_vault.json"
DEFAULT_HOLD_DAYS = 180
MIN_HOLD_DAYS = 14
MAX_HOLD_DAYS = 1095
MAX_AUDIT_LOG = 200

VaultMode = Literal["rolling_days", "fixed_date"]

_lock = threading.Lock()


def _vault_path(data_dir: Path) -> Path:
    return data_dir / "user_data" / VAULT_FILENAME


def _default_state() -> dict[str, Any]:
    return {
        "enabled": False,
        "mode": "rolling_days",
        "holdout_days": DEFAULT_HOLD_DAYS,
        "holdout_start": None,
        "note": "",
        "locked_at": None,
        "unlock_count": 0,
        "clamp_count": 0,
        "evaluation_count": 0,
        "audit_log": [],
    }


def _read_state_unlocked(data_dir: Path) -> dict[str, Any]:
    path = _vault_path(data_dir)
    base = _default_state()
    # Only a missing file means "never configured". Never release sealed history
    # or overwrite the operator's audit trail after a read/parse error.
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return base
    except (OSError, ValueError) as exc:
        raise ValueError("Holdout Vault 状态不可读；已阻止研究，请从备份恢复配置") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("enabled"), bool):
        raise ValueError("Holdout Vault 状态缺少有效 enabled 字段；已阻止研究")
    state = dict(base)
    state["enabled"] = raw["enabled"]
    mode = raw.get("mode", "rolling_days")
    if mode not in ("rolling_days", "fixed_date"):
        raise ValueError("Holdout Vault 模式无效；已阻止研究")
    state["mode"] = mode
    days = raw.get("holdout_days", DEFAULT_HOLD_DAYS)
    if not isinstance(days, int) or isinstance(days, bool) or not MIN_HOLD_DAYS <= days <= MAX_HOLD_DAYS:
        raise ValueError("Holdout Vault 保护天数无效；已阻止研究")
    state["holdout_days"] = days
    state["holdout_start"] = raw.get("holdout_start")
    if state["enabled"] and mode == "fixed_date":
        resolve_cutoff_date(state)
    state["note"] = str(raw.get("note") or "")
    locked_at = raw.get("locked_at")
    state["locked_at"] = int(locked_at) if isinstance(locked_at, (int, float)) else None
    for key in ("unlock_count", "clamp_count", "evaluation_count"):
        try:
            state[key] = max(0, int(raw.get(key) or 0))
        except (TypeError, ValueError):
            state[key] = 0
    log = raw.get("audit_log")
    state["audit_log"] = list(log[-MAX_AUDIT_LOG:]) if isinstance(log, list) else []
    return state


def _write_state_atomic_unlocked(data_dir: Path, state: dict[str, Any]) -> None:
    path = _vault_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    payload = dict(state)
    payload["audit_log"] = list(state.get("audit_log") or [])[-MAX_AUDIT_LOG:]
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _append_audit(
    state: dict[str, Any],
    *,
    action: str,
    source: str,
    strategy_id: str | None = None,
    reason: str = "",
    requested_end: str | None = None,
    effective_end: str | None = None,
    cutoff_date: str | None = None,
) -> None:
    log = list(state.get("audit_log") or [])
    log.append({
        "ts": int(time.time() * 1000),
        "action": action,
        "source": str(source or "system"),
        "strategy_id": str(strategy_id).strip() if strategy_id else None,
        "reason": str(reason or "").strip()[:300],
        "requested_end": requested_end,
        "effective_end": effective_end,
        "cutoff_date": cutoff_date,
    })
    state["audit_log"] = log[-MAX_AUDIT_LOG:]


def resolve_cutoff_date(
    state: dict[str, Any],
    *,
    reference_date: date | None = None,
) -> date | None:
    """计算盲测截止日（包含该日及之前允许研发，之后属于锁定盲测禁区）。"""
    if not state.get("enabled"):
        return None
    mode = state.get("mode", "rolling_days")
    if mode == "fixed_date":
        hs = state.get("holdout_start")
        try:
            holdout_start = date.fromisoformat(str(hs))
            return holdout_start - timedelta(days=1)
        except (ValueError, OverflowError) as exc:
            raise ValueError("Holdout Vault 锁定日期无效；已阻止研究") from exc
    ref = reference_date or date.today()
    days = max(MIN_HOLD_DAYS, min(MAX_HOLD_DAYS, int(state.get("holdout_days") or DEFAULT_HOLD_DAYS)))
    return ref - timedelta(days=days)


def _project_status(state: dict[str, Any], *, reference_date: date | None = None) -> dict[str, Any]:
    cutoff = resolve_cutoff_date(state, reference_date=reference_date)
    holdout_start_resolved = (cutoff + timedelta(days=1)).isoformat() if cutoff is not None else None
    recent_log = list(reversed(state.get("audit_log") or []))[:30]
    return {
        "enabled": bool(state.get("enabled", False)),
        "mode": state.get("mode", "rolling_days"),
        "holdout_days": int(state.get("holdout_days") or DEFAULT_HOLD_DAYS),
        "holdout_start": state.get("holdout_start"),
        "cutoff_date": cutoff.isoformat() if cutoff is not None else None,
        "holdout_start_resolved": holdout_start_resolved,
        "note": state.get("note") or "",
        "locked_at": state.get("locked_at"),
        "unlock_count": int(state.get("unlock_count") or 0),
        "clamp_count": int(state.get("clamp_count") or 0),
        "evaluation_count": int(state.get("evaluation_count") or 0),
        "audit_log": recent_log,
    }


def get_vault_status(
    data_dir: Path,
    *,
    reference_date: date | None = None,
) -> dict[str, Any]:
    with _lock:
        state = _read_state_unlocked(data_dir)
    return _project_status(state, reference_date=reference_date)


def update_vault_config(
    data_dir: Path,
    *,
    enabled: bool,
    mode: str = "rolling_days",
    holdout_days: int = DEFAULT_HOLD_DAYS,
    holdout_start: str | None = None,
    note: str = "",
    reason: str = "",
    source: str = "settings_ui",
    reference_date: date | None = None,
) -> dict[str, Any]:
    """更新锁定盲测仓配置；关闭锁定或放宽截断日均强制计入 unlock_count 审计。"""
    if mode not in ("rolling_days", "fixed_date"):
        raise ValueError("mode 必须为 'rolling_days' 或 'fixed_date'")
    days = int(holdout_days)
    if not (MIN_HOLD_DAYS <= days <= MAX_HOLD_DAYS):
        raise ValueError(f"holdout_days 必须在 {MIN_HOLD_DAYS} ~ {MAX_HOLD_DAYS} 之间")
    norm_start: str | None = None
    if mode == "fixed_date":
        if not holdout_start:
            raise ValueError("fixed_date 模式必须指定 holdout_start (YYYY-MM-DD)")
        try:
            norm_start = date.fromisoformat(str(holdout_start)[:10]).isoformat()
        except ValueError as exc:
            raise ValueError(f"holdout_start 日期格式无效: {holdout_start}") from exc
    elif holdout_start:
        try:
            norm_start = date.fromisoformat(str(holdout_start)[:10]).isoformat()
        except ValueError:
            norm_start = None

    with _lock:
        state = _read_state_unlocked(data_dir)
        old_enabled = bool(state.get("enabled", False))
        old_cutoff = resolve_cutoff_date(state, reference_date=reference_date)

        new_state = dict(state)
        new_state["enabled"] = bool(enabled)
        new_state["mode"] = mode
        new_state["holdout_days"] = days
        new_state["holdout_start"] = norm_start
        new_state["note"] = str(note or "")[:300]
        new_cutoff = resolve_cutoff_date(new_state, reference_date=reference_date)

        action = "update"
        if (old_enabled and not new_state["enabled"]) or (
            old_enabled and old_cutoff is not None and new_cutoff is not None and new_cutoff > old_cutoff
        ):
            new_state["unlock_count"] = int(state.get("unlock_count") or 0) + 1
            action = "unlock"
        elif (not old_enabled and new_state["enabled"]) or (
            old_enabled and old_cutoff is not None and new_cutoff is not None and new_cutoff < old_cutoff
        ):
            new_state["locked_at"] = int(time.time() * 1000)
            action = "lock"
        elif new_state["enabled"] and not new_state.get("locked_at"):
            new_state["locked_at"] = int(time.time() * 1000)

        _append_audit(
            new_state,
            action=action,
            source=source,
            reason=reason or ("放宽或关闭盲测锁" if action == "unlock" else ""),
            effective_end=new_cutoff.isoformat() if new_cutoff is not None else None,
            cutoff_date=new_cutoff.isoformat() if new_cutoff is not None else None,
        )
        _write_state_atomic_unlocked(data_dir, new_state)
    return _project_status(new_state, reference_date=reference_date)


def clamp_end_for_holdout(
    data_dir: Path,
    requested_end: date,
    *,
    source: str,
    strategy_id: str | None = None,
    reference_date: date | None = None,
    allow_holdout: bool = False,
    unlock_reason: str = "",
) -> dict[str, Any]:
    """对研发/优化/挖掘请求的结束日期执行盲测仓保护。"""
    with _lock:
        state = _read_state_unlocked(data_dir)
        cutoff = resolve_cutoff_date(state, reference_date=reference_date)
        vault_enabled = bool(state.get("enabled", False)) and cutoff is not None
        if not vault_enabled or cutoff is None or requested_end <= cutoff:
            return {
                "effective_end": requested_end,
                "requested_end": requested_end,
                "clamped": False,
                "unlocked": False,
                "vault_enabled": vault_enabled,
                "cutoff_date": cutoff.isoformat() if cutoff is not None else None,
                "unlock_count": int(state.get("unlock_count") or 0),
                "warning": None,
            }

        if allow_holdout:
            state["unlock_count"] = int(state.get("unlock_count") or 0) + 1
            _append_audit(
                state,
                action="unlock",
                source=source,
                strategy_id=strategy_id,
                reason=unlock_reason or "显式解锁盲测期",
                requested_end=requested_end.isoformat(),
                effective_end=requested_end.isoformat(),
                cutoff_date=cutoff.isoformat(),
            )
            _write_state_atomic_unlocked(data_dir, state)
            return {
                "effective_end": requested_end,
                "requested_end": requested_end,
                "clamped": False,
                "unlocked": True,
                "vault_enabled": True,
                "cutoff_date": cutoff.isoformat(),
                "unlock_count": int(state["unlock_count"]),
                "warning": (
                    f"已显式解锁 Holdout Vault（累计解锁 {state['unlock_count']} 次），"
                    f"本次运行访问了 {cutoff.isoformat()} 之后的盲测数据。"
                ),
            }

        state["clamp_count"] = int(state.get("clamp_count") or 0) + 1
        _append_audit(
            state,
            action="clamp",
            source=source,
            strategy_id=strategy_id,
            reason=f"自动截断至盲测截止日 {cutoff.isoformat()}",
            requested_end=requested_end.isoformat(),
            effective_end=cutoff.isoformat(),
            cutoff_date=cutoff.isoformat(),
        )
        _write_state_atomic_unlocked(data_dir, state)
        return {
            "effective_end": cutoff,
            "requested_end": requested_end,
            "clamped": True,
            "unlocked": False,
            "vault_enabled": True,
            "cutoff_date": cutoff.isoformat(),
            "unlock_count": int(state.get("unlock_count") or 0),
            "warning": (
                f"Holdout Vault 已保护：结束日期已从 {requested_end.isoformat()} "
                f"自动截断至 {cutoff.isoformat()}（之后为锁定盲测期）。"
            ),
        }


def check_holdout_overlap(
    data_dir: Path,
    end: date,
    *,
    reference_date: date | None = None,
) -> dict[str, Any]:
    """只读检查日期是否落入锁定盲测期（不截断、不写审计）。"""
    with _lock:
        state = _read_state_unlocked(data_dir)
    cutoff = resolve_cutoff_date(state, reference_date=reference_date)
    enabled = bool(state.get("enabled", False)) and cutoff is not None
    overlaps = bool(enabled and cutoff is not None and end > cutoff)
    return {
        "vault_enabled": enabled,
        "cutoff_date": cutoff.isoformat() if cutoff is not None else None,
        "overlaps": overlaps,
        "requested_end": end.isoformat(),
        "unlock_count": int(state.get("unlock_count") or 0),
        "clamp_count": int(state.get("clamp_count") or 0),
        "message": (
            f"本次回测结束日 ({end.isoformat()}) 已落入锁定盲测期（截止日 {cutoff.isoformat()}），请勿反复据此调参。"
            if overlaps and cutoff is not None
            else None
        ),
    }


def record_holdout_evaluation(
    data_dir: Path,
    *,
    strategy_id: str,
    source: str = "overfit_lab",
    note: str = "",
    reference_date: date | None = None,
) -> dict[str, Any]:
    """登记一次正式盲测验收记录。"""
    with _lock:
        state = _read_state_unlocked(data_dir)
        cutoff = resolve_cutoff_date(state, reference_date=reference_date)
        state["evaluation_count"] = int(state.get("evaluation_count") or 0) + 1
        _append_audit(
            state,
            action="evaluate",
            source=source,
            strategy_id=strategy_id,
            reason=note or "正式终极盲测验收",
            cutoff_date=cutoff.isoformat() if cutoff is not None else None,
        )
        _write_state_atomic_unlocked(data_dir, state)
    return _project_status(state, reference_date=reference_date)
