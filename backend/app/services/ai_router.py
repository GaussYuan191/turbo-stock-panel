"""Multi-profile AI model routing & privacy-safe usage observability ledger (P1-1).

Design goals:
- 100% backward compatible: when a profile is unconfigured or disabled,
  ``resolve_profile_override`` returns ``None`` and callers transparently fall
  back to the existing global AI settings in ``secrets.json``.
- Privacy-safe usage ledger: ``data/user_data/ai_usage/YYYY-MM.jsonl`` stores
  ONLY metadata (timestamp, task, profile, provider, model, elapsed_ms,
  estimated token counts, status, error kind, retry count). Never logs prompts,
  responses, or API keys.
"""
from __future__ import annotations

import json
import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from app import secrets_store
from app.config import settings

logger = logging.getLogger(__name__)

PROFILES: tuple[str, ...] = ("fast", "reasoning", "coding_agent")
CLI_PROVIDERS: frozenset[str] = frozenset({"codex_cli", "claude_cli", "gemini_cli"})
VALID_PROVIDERS: frozenset[str] = frozenset({"openai_compat", "openai", *CLI_PROVIDERS})
VALID_PROTOCOLS: frozenset[str] = frozenset({"chat_completions", "responses"})

TASK_PROFILE_MAP: dict[str, str] = {
    # High-reasoning tasks
    "trade_ai.diagnose": "reasoning",
    "trade_ai.strategy_gen": "reasoning",
    "trade_ai.strategy_refine": "reasoning",
    "trade_ai.ab_critique": "reasoning",
    "strategy.gen": "reasoning",
    "weekly_coach": "reasoning",
    "guardian.attribute": "reasoning",
    "stock.analyze": "reasoning",
    # Fast / low-latency tasks
    "stock.followup": "fast",
    "market.recap": "fast",
    "concept.rotation": "fast",
    "financial.analyze": "fast",
    "journal.draft": "fast",
    "news.summary": "fast",
    # Coding agent tasks
    "strategy.iterate": "coding_agent",
    # Default profile
    "assistant.chat": "default",
}

_ACTIVE_TASK: ContextVar[str | None] = ContextVar("_active_ai_task", default=None)
_USAGE_LOCK = threading.Lock()


def current_ai_task() -> str | None:
    return _ACTIVE_TASK.get()


@contextmanager
def ai_task_context(task: str | None) -> Iterator[None]:
    token = _ACTIVE_TASK.set(task)
    try:
        yield
    finally:
        _ACTIVE_TASK.reset(token)


def profile_for_task(task: str | None) -> str:
    if not task:
        return "default"
    if task in PROFILES:
        return task
    return TASK_PROFILE_MAP.get(task, "default")


def _api_origin(base_url: str) -> str:
    try:
        parsed = urlsplit((base_url or "").strip())
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}".lower()
    except Exception:  # noqa: BLE001
        pass
    return ""


def _stored_profiles() -> dict[str, dict[str, Any]]:
    raw = secrets_store.load().get("ai_profiles")
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if k in PROFILES and isinstance(v, dict)}


def resolve_profile_override(task: str | None) -> dict[str, Any] | None:
    """Resolve an active routing profile override for ``task``, or ``None`` for global fallback."""
    profile = profile_for_task(task)
    if profile == "default":
        return None
    entry = _stored_profiles().get(profile)
    if not entry or not entry.get("enabled"):
        return None
    provider = str(entry.get("provider") or "").strip()
    if provider not in VALID_PROVIDERS:
        return None
    model = str(entry.get("model") or "").strip()
    if provider in CLI_PROVIDERS:
        return {
            "profile": profile,
            "provider": provider,
            "base_url": "",
            "api_key": "",
            "model": model,
            "protocol": "chat_completions",
            "reasoning_effort": str(entry.get("reasoning_effort") or "").strip(),
        }
    base_url = str(entry.get("base_url") or "").strip()
    api_key = str(entry.get("api_key") or "").strip()
    if not (base_url and model and api_key):
        return None
    protocol = str(entry.get("protocol") or "chat_completions").strip().lower()
    if protocol not in VALID_PROTOCOLS:
        protocol = "chat_completions"
    return {
        "profile": profile,
        "provider": provider,
        "base_url": base_url,
        "api_key": api_key,
        "model": model,
        "protocol": protocol,
        "reasoning_effort": str(entry.get("reasoning_effort") or "").strip(),
    }


def get_routing_config() -> dict[str, Any]:
    """Return masked routing profiles + static task map (never leaks raw API keys)."""
    stored = _stored_profiles()
    profiles_out: dict[str, dict[str, Any]] = {}
    for name in PROFILES:
        entry = stored.get(name) or {}
        raw_key = str(entry.get("api_key") or "")
        profiles_out[name] = {
            "enabled": bool(entry.get("enabled", False)),
            "provider": str(entry.get("provider") or "openai_compat"),
            "base_url": str(entry.get("base_url") or ""),
            "model": str(entry.get("model") or ""),
            "protocol": str(entry.get("protocol") or "chat_completions"),
            "reasoning_effort": str(entry.get("reasoning_effort") or ""),
            "has_api_key": bool(raw_key),
            "api_key_masked": secrets_store.mask(raw_key) if raw_key else "",
        }
    return {
        "profiles": profiles_out,
        "task_map": dict(TASK_PROFILE_MAP),
    }


def save_routing_config(profiles_in: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist optional per-profile AI routing settings."""
    if not isinstance(profiles_in, dict):
        raise ValueError("profiles 必须是对象")
    existing = _stored_profiles()
    updated: dict[str, dict[str, Any]] = dict(existing)

    for name, raw in profiles_in.items():
        if name not in PROFILES:
            raise ValueError(f"不支持的模型档位: {name}（可选: {', '.join(PROFILES)}）")
        if not isinstance(raw, dict):
            raise ValueError(f"档位 {name} 配置必须是对象")
        provider = str(raw.get("provider") or "openai_compat").strip()
        if provider not in VALID_PROVIDERS:
            raise ValueError(f"档位 {name} 不支持的 provider: {provider}")
        protocol = str(raw.get("protocol") or "chat_completions").strip().lower()
        if protocol not in VALID_PROTOCOLS:
            raise ValueError(f"档位 {name} 不支持的 protocol: {protocol}")
        base_url = str(raw.get("base_url") or "").strip()
        model = str(raw.get("model") or "").strip()
        reasoning_effort = str(raw.get("reasoning_effort") or "").strip()
        enabled = bool(raw.get("enabled", False))

        prev = existing.get(name) or {}
        incoming_key = raw.get("api_key")
        if incoming_key is not None and str(incoming_key).strip():
            api_key = str(incoming_key).strip()
        elif incoming_key == "":
            api_key = ""
        else:
            # Preserve saved key only when API origin is unchanged
            prev_origin = _api_origin(str(prev.get("base_url") or ""))
            next_origin = _api_origin(base_url)
            api_key = (
                str(prev.get("api_key") or "")
                if (prev_origin and prev_origin == next_origin)
                else ""
            )

        updated[name] = {
            "enabled": enabled,
            "provider": provider,
            "base_url": base_url,
            "model": model,
            "protocol": protocol,
            "reasoning_effort": reasoning_effort,
            "api_key": api_key if provider not in CLI_PROVIDERS else "",
        }

    secrets_store.save({"ai_profiles": updated})
    return get_routing_config()


def _usage_dir(data_dir: Path | None = None) -> Path:
    base = Path(data_dir) if data_dir is not None else Path(settings.data_dir)
    return base / "user_data" / "ai_usage"


def record_ai_usage(
    *,
    task: str | None,
    profile: str,
    provider: str,
    model: str,
    elapsed_ms: int,
    est_input_tokens: int,
    est_output_tokens: int,
    ok: bool,
    error_kind: str = "",
    retry_count: int = 0,
    data_dir: Path | None = None,
) -> None:
    """Append one privacy-safe usage metadata record to monthly JSONL ledger (fail-open)."""
    try:
        now = datetime.now(UTC)
        folder = _usage_dir(data_dir)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{now.strftime('%Y-%m')}.jsonl"
        record = {
            "ts": now.isoformat(timespec="seconds"),
            "task": (task or "default")[:64],
            "profile": (profile or "default")[:32],
            "provider": (provider or "")[:32],
            "model": (model or "")[:96],
            "elapsed_ms": max(0, int(elapsed_ms)),
            "est_input_tokens": max(0, int(est_input_tokens)),
            "est_output_tokens": max(0, int(est_output_tokens)),
            "ok": bool(ok),
            "error_kind": (error_kind or "")[:64],
            "retry_count": max(0, int(retry_count)),
        }
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with _USAGE_LOCK, path.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except Exception as exc:  # noqa: BLE001
        logger.debug("AI usage record skipped: %s", exc)


def _estimate_text_tokens(text: str) -> int:
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    return max(1, cjk + (len(text) - cjk) // 4 + 1)


def summarize_ai_usage(days: int = 7, data_dir: Path | None = None) -> dict[str, Any]:
    """Aggregate recent AI call metadata from monthly JSONL files."""
    folder = _usage_dir(data_dir)
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=days)

    months: set[str] = set()
    cursor = cutoff
    while cursor <= now:
        months.add(cursor.strftime("%Y-%m"))
        cursor += timedelta(days=20)
    months.add(now.strftime("%Y-%m"))

    total = 0
    ok_count = 0
    elapsed_sum = 0
    in_tokens = 0
    out_tokens = 0
    by_task: dict[str, dict[str, int]] = {}
    by_provider: dict[str, dict[str, int]] = {}
    recent_errors: list[dict[str, Any]] = []

    if folder.is_dir():
        for month in sorted(months):
            fp = folder / f"{month}.jsonl"
            if not fp.is_file():
                continue
            try:
                lines = fp.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            for line in lines:
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts_raw = str(rec.get("ts") or "")
                try:
                    ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=UTC)
                except ValueError:
                    continue
                if ts < cutoff:
                    continue
                total += 1
                is_ok = bool(rec.get("ok"))
                if is_ok:
                    ok_count += 1
                elapsed = int(rec.get("elapsed_ms") or 0)
                est_in = int(rec.get("est_input_tokens") or 0)
                est_out = int(rec.get("est_output_tokens") or 0)
                elapsed_sum += elapsed
                in_tokens += est_in
                out_tokens += est_out

                tkey = str(rec.get("task") or "default")
                tb = by_task.setdefault(tkey, {"calls": 0, "ok": 0, "failed": 0})
                tb["calls"] += 1
                tb["ok" if is_ok else "failed"] += 1

                pkey = str(rec.get("provider") or "unknown")
                pb = by_provider.setdefault(pkey, {"calls": 0, "ok": 0, "failed": 0})
                pb["calls"] += 1
                pb["ok" if is_ok else "failed"] += 1

                if not is_ok:
                    recent_errors.append({
                        "ts": ts_raw,
                        "task": tkey,
                        "provider": pkey,
                        "model": str(rec.get("model") or ""),
                        "error_kind": str(rec.get("error_kind") or "error"),
                        "elapsed_ms": elapsed,
                    })

    return {
        "days": days,
        "total_calls": total,
        "success_count": ok_count,
        "failure_count": total - ok_count,
        "success_rate_pct": round((ok_count / total) * 100.0, 1) if total > 0 else None,
        "avg_elapsed_ms": round(elapsed_sum / total, 1) if total > 0 else None,
        "total_est_input_tokens": in_tokens,
        "total_est_output_tokens": out_tokens,
        "by_task": by_task,
        "by_provider": by_provider,
        "recent_errors": recent_errors[-20:][::-1],
    }
