"""Global trader profile & discipline guardrails shared across TSP modules (P1-2).

Stores one active confirmed profile at ``data/user_data/trader_profile.json``.
Provides deterministic advisory checks for Cockpit plans, compact checklist
prompts for Stock Analyzer & AI Assistant, and a 30-day discipline scorecard
reconciling ``lots`` closed trades with ``journal`` tomorrow plans.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.market_time import cn_today
from app.services import journal as journal_svc
from app.services.fs_utils import atomic_write_text
from app.strategy import lots as lots_domain

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()
_WEAK_REGIMES = frozenset({"weak", "lean_weak", "bear", "defensive", "panic"})


def _profile_path(data_dir: Path) -> Path:
    return Path(data_dir) / "user_data" / "trader_profile.json"


def extract_frequent_mistake_tags(data_dir: Path, *, limit: int = 5) -> list[dict[str, Any]]:
    """Aggregate behavior tags on losing closed trades (sorted by worst total loss)."""
    try:
        closed = lots_domain.load_closed_trades(data_dir)
    except Exception:  # noqa: BLE001
        return []
    buckets: dict[str, dict[str, Any]] = {}
    for t in closed:
        if not isinstance(t, dict):
            continue
        pnl = t.get("realized_pnl")
        try:
            pnl_f = float(pnl)
        except (TypeError, ValueError):
            continue
        if pnl_f >= 0:
            continue
        tags = t.get("behavior_tags") or []
        if not isinstance(tags, list):
            continue
        pct = t.get("realized_pnl_pct")
        pct_f = float(pct) if isinstance(pct, (int, float)) else None
        for raw_tag in tags:
            tag = str(raw_tag or "").strip()
            if not tag:
                continue
            b = buckets.setdefault(tag, {"tag": tag, "count": 0, "total_loss": 0.0, "pct_sum": 0.0, "pct_n": 0})
            b["count"] += 1
            b["total_loss"] += pnl_f
            if pct_f is not None:
                b["pct_sum"] += pct_f
                b["pct_n"] += 1
    ranked = sorted(buckets.values(), key=lambda x: x["total_loss"])
    return [
        {
            "tag": b["tag"],
            "count": b["count"],
            "total_loss": round(b["total_loss"], 2),
            "avg_pnl_pct": round(b["pct_sum"] / b["pct_n"], 2) if b["pct_n"] > 0 else None,
        }
        for b in ranked[:limit]
    ]


def load_global_profile(data_dir: Path) -> dict[str, Any] | None:
    path = _profile_path(data_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception as exc:  # noqa: BLE001
        logger.debug("Failed to read trader_profile.json: %s", exc)
        return None


def save_global_profile(
    data_dir: Path,
    profile: dict[str, Any],
    *,
    source_session_id: str | None = None,
    merge_mistake_tags: bool = True,
) -> dict[str, Any]:
    if not isinstance(profile, dict):
        raise ValueError("profile 必须是对象")
    record = dict(profile)
    record["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    if source_session_id is not None:
        record["source_session_id"] = source_session_id
    if merge_mistake_tags:
        record["frequent_mistake_tags"] = extract_frequent_mistake_tags(data_dir)
    path = _profile_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        atomic_write_text(path, json.dumps(record, ensure_ascii=False, indent=2))
    return record


def clear_global_profile(data_dir: Path) -> bool:
    path = _profile_path(data_dir)
    with _LOCK:
        if not path.is_file():
            return False
        path.unlink(missing_ok=True)
        return True


def _extract_max_chase_pct(profile: dict[str, Any]) -> float | None:
    raw = profile.get("max_chase_pct")
    if isinstance(raw, (int, float)) and raw > 0:
        return float(raw)
    text = " ".join([
        str(profile.get("entry_notes") or ""),
        str(profile.get("forbidden_rules") or ""),
        " ".join(str(x) for x in (profile.get("hard_constraints") or [])),
    ])
    m = re.search(r"不追(?:高|涨)?[^\d]{0,6}(\d+(?:\.\d+)?)\s*%", text)
    if m:
        return float(m.group(1))
    if any(kw in text for kw in ("不追高", "禁止追高")):
        return 6.0
    return None


def check_plan_against_profile(
    plan: dict[str, Any],
    profile: dict[str, Any] | None,
    *,
    regime: str | None = None,
) -> list[dict[str, str]]:
    """Deterministic advisory guardrail checks for a Cockpit ``tomorrow_plan``."""
    warnings: list[dict[str, str]] = []
    if not isinstance(plan, dict):
        return warnings

    regime_norm = (regime or "").strip().lower()
    if regime_norm in _WEAK_REGIMES:
        warnings.append({
            "rule": "regime_weak",
            "severity": "warn",
            "message": f"当前市场环境处于偏弱阶段（{regime_norm}），建议严控总仓位与试错频率。",
        })

    if not profile:
        return warnings

    # Stop loss discipline
    stop_loss = profile.get("stop_loss_pct")
    if stop_loss is not None and not plan.get("stop_price"):
        warnings.append({
            "rule": "missing_stop_price",
            "severity": "warn",
            "message": f"你的交易体系设定固定止损 {stop_loss}%，但该预案未填写止损价。",
        })

    # Chase-high guardrail
    max_chase = _extract_max_chase_pct(profile)
    ctype = str(plan.get("condition_type") or "")
    tval = plan.get("trigger_value")
    if max_chase is not None and ctype == "pct_above" and isinstance(tval, (int, float)) and float(tval) > max_chase:
        warnings.append({
            "rule": "chase_high",
            "severity": "danger",
            "message": f"触发涨幅 +{float(tval):g}% 超过个人不追高阈值（{max_chase:g}%）。",
        })

    # Forbidden patterns check
    forbidden_text = " ".join([
        str(profile.get("forbidden_rules") or ""),
        " ".join(str(x) for x in (profile.get("hard_constraints") or [])),
    ])
    combined = f"{plan.get('target') or ''} {plan.get('condition') or ''} {plan.get('action') or ''}"
    if "ST" in forbidden_text.upper() and "ST" in combined.upper():
        warnings.append({
            "rule": "forbidden_st",
            "severity": "danger",
            "message": "该预案包含 ST 标的描述，与你的个人禁区冲突。",
        })
    if "一字" in forbidden_text and "一字" in combined:
        warnings.append({
            "rule": "forbidden_one_word",
            "severity": "warn",
            "message": "该预案涉及一字板表述，请注意你的禁区与成交可行性。",
        })

    return warnings


def format_profile_prompt_block(profile: dict[str, Any] | None) -> str:
    """Render a compact personal trading checklist for AI prompts."""
    if not profile:
        return ""
    lines = ["", "## 用户个人交易体系与纪律清单（请逐项对照核验，不编造缺失数据）"]
    name = str(profile.get("name") or "").strip()
    if name:
        lines.append(f"- 画像名称: {name}")
    style = str(profile.get("holding_style") or "").strip()
    if style:
        lines.append(f"- 持仓风格: {style}")
    if profile.get("entry_tags"):
        lines.append(f"- 偏好买点: {', '.join(str(x) for x in profile['entry_tags'])}")
    if profile.get("entry_notes"):
        lines.append(f"- 买点要求: {str(profile['entry_notes'])[:300]}")
    risk_parts: list[str] = []
    if profile.get("stop_loss_pct") is not None:
        risk_parts.append(f"止损 -{abs(float(profile['stop_loss_pct'])):g}%")
    if profile.get("take_profit_pct") is not None:
        risk_parts.append(f"止盈 +{abs(float(profile['take_profit_pct'])):g}%")
    if profile.get("trailing_stop_pct") is not None:
        risk_parts.append(f"移动止损 {abs(float(profile['trailing_stop_pct'])):g}%")
    if profile.get("max_hold_days") is not None:
        risk_parts.append(f"最长持有 {profile['max_hold_days']} 日")
    if risk_parts:
        lines.append(f"- 风控纪律: {' / '.join(risk_parts)}")
    if profile.get("forbidden_rules"):
        lines.append(f"- 禁止事项: {str(profile['forbidden_rules'])[:300]}")
    mistakes = profile.get("frequent_mistake_tags") or []
    if mistakes:
        tag_str = "、".join(
            f"{m.get('tag')}({m.get('count')}次)"
            for m in mistakes[:5]
            if isinstance(m, dict) and m.get("tag")
        )
        if tag_str:
            lines.append(f"- 历史高频亏损标签（重点提醒）: {tag_str}")
    return "\n".join(lines)


def compute_discipline_scorecard(data_dir: Path, *, days: int = 30) -> dict[str, Any]:
    """Summarize discipline execution rate and mistake cost over the recent window."""
    cutoff = (cn_today() - timedelta(days=days)).isoformat()
    closed_count = 0
    mistake_count = 0
    discipline_cost = 0.0
    try:
        closed = lots_domain.load_closed_trades(data_dir)
        for t in closed:
            if not isinstance(t, dict):
                continue
            sell_date = str(t.get("sell_date") or "")[:10]
            if sell_date < cutoff:
                continue
            closed_count += 1
            pnl = t.get("realized_pnl")
            tags = t.get("behavior_tags") or []
            try:
                pnl_f = float(pnl)
            except (TypeError, ValueError):
                pnl_f = 0.0
            if tags and pnl_f < 0:
                mistake_count += 1
                discipline_cost += pnl_f
    except Exception:  # noqa: BLE001
        pass

    plan_total = 0
    plan_followed = 0
    try:
        entries = journal_svc.list_entries(limit=60)
        for e in entries:
            tdate = str(e.get("trade_date") or "")[:10]
            if tdate < cutoff:
                continue
            for p in (e.get("tomorrow_plans") or []):
                if not isinstance(p, dict):
                    continue
                status = str(p.get("status") or p.get("verified_status") or "").strip().lower()
                if status in {"triggered", "executed", "followed", "hit", "done"}:
                    plan_total += 1
                    plan_followed += 1
                elif status in {"missed", "violated", "broken", "ignored"}:
                    plan_total += 1
    except Exception:  # noqa: BLE001
        pass

    return {
        "window_days": days,
        "closed_count": closed_count,
        "tagged_mistake_count": mistake_count,
        "discipline_cost_yuan": round(discipline_cost, 2) if mistake_count > 0 else None,
        "plan_total": plan_total,
        "plan_followed": plan_followed,
        "plan_execution_rate_pct": round((plan_followed / plan_total) * 100.0, 1) if plan_total > 0 else None,
        "top_mistake_tags": extract_frequent_mistake_tags(data_dir, limit=3),
    }
