"""每日复盘总结 (Trading Journal) 领域服务。

定位与边界:
- 与「AI 大盘复盘」(market_recap.py, 客观第三方财经记者口径) 严格区隔:
  本模块服务于第一人称个人交易闭环:
  「昨日推演与关键位 → 今日走势验真 → 持仓/模拟盘操作归因 → 错题/纪律评估 → 明日 If-Then 预案 → 周/月行为体检」。
- 持久化: data/user_data/trading_journal.json (原子写 + 线程锁), 离线无 AI Key 时所有读写/统计/导出均 100% 可用。
- 单位与口径红线:
  - build_market_overview() 返回的 indices[].change_pct / breadth.up_pct / emotion.score 均已是「百分点」(如 1.25 表示 +1.25%), 不得 *100;
  - read_symbol_quotes() / paper.read_daily_bar() 返回的 change_pct 为「小数比值」(如 0.0366 表示 +3.66%), 装配展示百分比时显式 *100。
"""
from __future__ import annotations

import json
import logging
import math
import os
import secrets
import threading
import time
from collections.abc import AsyncIterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.config import settings
from app.market_time import cn_now, cn_today
from app.services import market_recap_reports, watchlist
from app.services.market_overview_builder import build_market_overview
from app.services.market_recap_context import SLOT_ORDER
from app.services.quote_freshness import QuoteFreshness
from app.services.screener import ScreenerService
from app.services.watchlist_quotes import read_symbol_quotes
from app.strategy import lots as lots_domain
from app.strategy import paper as paper_domain

logger = logging.getLogger(__name__)

_STORE_LOCK = threading.Lock()
_FILENAME = "trading_journal.json"

EMOTION_CYCLES: tuple[str, ...] = (
    "冰点",
    "修复",
    "启动",
    "发酵",
    "高潮",
    "分歧",
    "退潮",
    "混沌震荡",
)

MINDSET_OPTIONS: tuple[str, ...] = (
    "冷静客观",
    "略显急躁",
    "贪婪亢奋",
    "恐惧犹豫",
    "疲惫麻木",
)

MARKET_DIFFICULTY_OPTIONS: tuple[str, ...] = (
    "送钱行情",
    "结构机会",
    "均衡震荡",
    "退潮难做",
    "地狱模式",
)

PLAN_VERDICT_OPTIONS: tuple[str, ...] = (
    "pending",
    "matched",
    "exceeded",
    "missed",
    "untriggered",
)

PLAN_VERDICT_LABELS: dict[str, str] = {
    "pending": "待核验",
    "matched": "符合预期",
    "exceeded": "超预期",
    "missed": "不及预期",
    "untriggered": "未触发",
}

MISTAKE_TAGS: tuple[str, ...] = (
    "追高FOMO",
    "卖飞主升",
    "扛单未止损",
    "盘中临时改计划",
    "逆势抄底",
    "仓位过重",
    "频繁切换",
    "空仓期手痒",
    "忽视大盘环境",
)

GOOD_TAGS: tuple[str, ...] = (
    "知行合一",
    "严守止损",
    "空仓避险",
    "逻辑兑现止盈",
    "分批建仓",
)

_MISTAKE_SET = frozenset(MISTAKE_TAGS)
_GOOD_SET = frozenset(GOOD_TAGS)


def get_journal_meta() -> dict[str, Any]:
    """返回复盘总结表单枚举与预设标签清单。"""
    return {
        "emotion_cycles": list(EMOTION_CYCLES),
        "mindset_options": list(MINDSET_OPTIONS),
        "difficulty_options": list(MARKET_DIFFICULTY_OPTIONS),
        "plan_verdict_options": [
            {"id": k, "label": PLAN_VERDICT_LABELS[k]} for k in PLAN_VERDICT_OPTIONS
        ],
        "mistake_tags": list(MISTAKE_TAGS),
        "good_tags": list(GOOD_TAGS),
    }


def _finite(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _store_path() -> Path:
    p = settings.data_dir / "user_data" / _FILENAME
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _read_store_unlocked() -> dict[str, Any]:
    p = _store_path()
    if not p.exists():
        return {"version": 1, "entries": {}}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("entries"), dict):
            return {"version": 1, "entries": dict(raw["entries"])}
    except Exception as exc:  # noqa: BLE001
        logger.warning("trading_journal.json malformed: %s", exc)
    return {"version": 1, "entries": {}}


def _write_store_unlocked(store: dict[str, Any]) -> None:
    p = _store_path()
    text = json.dumps(store, indent=2, ensure_ascii=False)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


def _validate_date_str(trade_date: str) -> str:
    try:
        parsed = date.fromisoformat(str(trade_date).strip())
    except ValueError as exc:
        raise ValueError(f"trade_date 格式应为 YYYY-MM-DD, 收到: {trade_date!r}") from exc
    return parsed.isoformat()


def _normalize_sections(raw: Any) -> dict[str, str]:
    src = raw if isinstance(raw, dict) else {}
    return {
        "market_read": str(src.get("market_read") or "").strip(),
        "trade_attribution": str(src.get("trade_attribution") or "").strip(),
        "lessons": str(src.get("lessons") or "").strip(),
        "tomorrow_outlook": str(src.get("tomorrow_outlook") or "").strip(),
    }


PLAN_CONDITION_TYPES: tuple[str, ...] = (
    "text",
    "price_above",
    "price_below",
    "pct_above",
    "pct_below",
)


def _normalize_plans(raw: Any, default_prefix: str = "plan") -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        cond = str(item.get("condition") or "").strip()
        action = str(item.get("action") or "").strip()
        symbol = str(item.get("symbol") or "").strip().upper()
        ctype = str(item.get("condition_type") or "text").strip()
        if ctype not in PLAN_CONDITION_TYPES:
            ctype = "text"
        trigger_val = _finite(item.get("trigger_value"))
        if not cond and not action and not (symbol and ctype != "text" and trigger_val is not None):
            continue
        plan_obj: dict[str, Any] = {
            "id": str(item.get("id") or f"{default_prefix}_{idx + 1}"),
            "target": str(item.get("target") or "").strip(),
            "condition": cond,
            "action": action,
            "symbol": symbol,
            "condition_type": ctype,
            "trigger_value": round(trigger_val, 4) if trigger_val is not None else None,
        }
        stop_val = _finite(item.get("stop_price"))
        target_val = _finite(item.get("target_price"))
        if stop_val is not None:
            plan_obj["stop_price"] = round(stop_val, 4)
        if target_val is not None:
            plan_obj["target_price"] = round(target_val, 4)
        linked = item.get("linked_rule_id")
        if linked:
            plan_obj["linked_rule_id"] = str(linked).strip()
        out.append(plan_obj)
    return out


def _normalize_verdicts(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, str]] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        verdict = str(item.get("verdict") or "pending").strip()
        if verdict not in PLAN_VERDICT_OPTIONS:
            verdict = "pending"
        out.append({
            "plan_id": str(item.get("plan_id") or f"vp_{idx + 1}"),
            "target": str(item.get("target") or "").strip(),
            "condition": str(item.get("condition") or "").strip(),
            "action": str(item.get("action") or "").strip(),
            "verdict": verdict,
            "note": str(item.get("note") or "").strip(),
        })
    return out


def _normalize_trade_notes(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        symbol = str(item.get("symbol") or "").strip()
        name = str(item.get("name") or "").strip()
        note = str(item.get("note") or "").strip()
        if not symbol and not name and not note:
            continue
        side = str(item.get("side") or "observe").strip()
        if side not in {"buy", "sell", "hold", "observe"}:
            side = "observe"
        quality = str(item.get("quality") or "neutral").strip()
        if quality not in {"good", "bad", "neutral"}:
            quality = "neutral"
        pnl_pct = _finite(item.get("pnl_pct"))
        out.append({
            "id": str(item.get("id") or f"tn_{idx + 1}"),
            "symbol": symbol,
            "name": name,
            "side": side,
            "quality": quality,
            "pnl_pct": round(pnl_pct, 2) if pnl_pct is not None else None,
            "note": note,
        })
    return out


def _normalize_knowledge_links(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        aid = str(item.get("article_id") or "").strip()
        if not aid or aid in seen:
            continue
        seen.add(aid)
        out.append({
            "article_id": aid,
            "category": str(item.get("category") or "methods").strip(),
            "title": str(item.get("title") or aid).strip(),
        })
    return out


def _normalize_str_list(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for x in raw:
        s = str(x or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _normalize_entry(trade_date: str, raw: dict[str, Any]) -> dict[str, Any]:
    td = _validate_date_str(trade_date)
    score_raw = raw.get("discipline_score", 3)
    try:
        discipline_score = max(1, min(5, int(score_raw)))
    except (TypeError, ValueError):
        discipline_score = 3

    return {
        "trade_date": td,
        "title": str(raw.get("title") or "").strip(),
        "market_cycle": str(raw.get("market_cycle") or "混沌震荡").strip(),
        "market_difficulty": str(raw.get("market_difficulty") or "结构机会").strip(),
        "mindset": str(raw.get("mindset") or "冷静客观").strip(),
        "discipline_score": discipline_score,
        "behavior_tags": _normalize_str_list(raw.get("behavior_tags")),
        "sections": _normalize_sections(raw.get("sections")),
        "tomorrow_plans": _normalize_plans(raw.get("tomorrow_plans"), default_prefix=td),
        "prev_plan_date": str(raw.get("prev_plan_date") or "").strip() or None,
        "prev_plan_verdicts": _normalize_verdicts(raw.get("prev_plan_verdicts")),
        "trade_notes": _normalize_trade_notes(raw.get("trade_notes")),
        "knowledge_links": _normalize_knowledge_links(raw.get("knowledge_links")),
        "market_snapshot": raw.get("market_snapshot") if isinstance(raw.get("market_snapshot"), dict) else None,
        "created_at": str(raw.get("created_at") or ""),
        "updated_at": str(raw.get("updated_at") or ""),
    }


def list_entries(
    *,
    limit: int = 90,
    start: str | None = None,
    end: str | None = None,
) -> list[dict[str, Any]]:
    """按交易日期降序返回复盘总结列表。"""
    with _STORE_LOCK:
        store = _read_store_unlocked()
        rows = [
            _normalize_entry(k, v)
            for k, v in store["entries"].items()
            if isinstance(v, dict)
        ]
    if start:
        s = _validate_date_str(start)
        rows = [r for r in rows if r["trade_date"] >= s]
    if end:
        e = _validate_date_str(end)
        rows = [r for r in rows if r["trade_date"] <= e]
    rows.sort(key=lambda r: r["trade_date"], reverse=True)
    return rows[: max(1, limit)]


def get_entry(trade_date: str) -> dict[str, Any] | None:
    td = _validate_date_str(trade_date)
    with _STORE_LOCK:
        store = _read_store_unlocked()
        raw = store["entries"].get(td)
    if not isinstance(raw, dict):
        return None
    return _normalize_entry(td, raw)


def upsert_entry(trade_date: str, payload: dict[str, Any]) -> dict[str, Any]:
    """新建或更新指定交易日的复盘总结，保留原 created_at。"""
    td = _validate_date_str(trade_date)
    now_iso = cn_now().isoformat(timespec="seconds")
    with _STORE_LOCK:
        store = _read_store_unlocked()
        prev = store["entries"].get(td)
        created_at = (
            str(prev.get("created_at"))
            if isinstance(prev, dict) and prev.get("created_at")
            else now_iso
        )
        merged = dict(payload)
        merged["created_at"] = created_at
        merged["updated_at"] = now_iso
        if merged.get("market_snapshot") is None and isinstance(prev, dict):
            merged["market_snapshot"] = prev.get("market_snapshot")
        normalized = _normalize_entry(td, merged)
        store["entries"][td] = normalized
        _write_store_unlocked(store)
    return normalized


def delete_entry(trade_date: str) -> bool:
    td = _validate_date_str(trade_date)
    with _STORE_LOCK:
        store = _read_store_unlocked()
        if td not in store["entries"]:
            return False
        del store["entries"][td]
        _write_store_unlocked(store)
    return True


def resolve_prev_trading_day(repo, target_date: date) -> date | None:
    """严格按真实 A 股交易日库定位上一交易日，避免周一或节后回看前一天自然日。"""
    if repo is not None:
        for table in ("kline_index_daily", "kline_daily"):
            try:
                rows = repo.execute_all(
                    f"SELECT max(date) FROM {table} WHERE date < ?",
                    [target_date],
                )
            except Exception:  # noqa: BLE001
                rows = []
            if rows and rows[0] and rows[0][0] is not None:
                val = rows[0][0]
                if isinstance(val, date):
                    return val
                try:
                    return date.fromisoformat(str(val)[:10])
                except ValueError:
                    pass
    probe = target_date - timedelta(days=1)
    for _ in range(10):
        if probe.weekday() < 5:
            return probe
        probe -= timedelta(days=1)
    return None


def _compact_market_snapshot(overview: dict[str, Any]) -> dict[str, Any]:
    """从完整 market overview 中提取轻量、语义自洽的当日市场快照。"""
    indices_out: list[dict[str, Any]] = []
    for idx in (overview.get("indices") or [])[:4]:
        if not isinstance(idx, dict):
            continue
        indices_out.append({
            "symbol": idx.get("symbol"),
            "name": idx.get("name"),
            "last_price": _finite(idx.get("last_price")),
            # overview.indices[].change_pct 口径已是百分点 (如 1.25 = +1.25%)
            "change_pct": _finite(idx.get("change_pct")),
        })

    breadth = overview.get("breadth") or {}
    limit = overview.get("limit") or {}
    amount = overview.get("amount") or {}
    emotion = overview.get("emotion") or {}

    def _compact_sector(item: dict[str, Any]) -> dict[str, Any]:
        # build_market_overview() 产出的板块 avg_pct 为小数比值 (0.031 = +3.1%), 显式乘 100 转为百分点
        avg_ratio = _finite(item.get("avg_pct"))
        chg_pct = round(avg_ratio * 100, 2) if avg_ratio is not None else _finite(item.get("change_pct"))
        return {
            "name": item.get("name") or item.get("industry") or item.get("concept") or "—",
            "change_pct": chg_pct,
            "up_count": item.get("up_count"),
            "limit_up_count": item.get("limit_up_count"),
        }

    def _unpack_rank(raw_rank: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if isinstance(raw_rank, dict):
            lead = [r for r in (raw_rank.get("leading") or []) if isinstance(r, dict)]
            lag = [r for r in (raw_rank.get("lagging") or []) if isinstance(r, dict)]
            return [_compact_sector(x) for x in lead[:5]], [_compact_sector(x) for x in lag[:3]]
        if isinstance(raw_rank, list):
            rows = [r for r in raw_rank if isinstance(r, dict)]
            lead = [_compact_sector(x) for x in rows[:5]]
            lag = [_compact_sector(x) for x in reversed(rows[5:][-3:])] if len(rows) > 5 else []
            return lead, lag
        return [], []

    top_ind, tail_ind = _unpack_rank(overview.get("industry_rank"))
    top_con, _ = _unpack_rank(overview.get("concept_rank"))

    return {
        "as_of": overview.get("as_of"),
        "indices": indices_out,
        "breadth": {
            "total": breadth.get("total", 0),
            "up": breadth.get("up", 0),
            "down": breadth.get("down", 0),
            "flat": breadth.get("flat", 0),
            "up_pct": _finite(breadth.get("up_pct")),
            "median_pct": _finite(breadth.get("median_pct")),
        },
        "amount_total": _finite(amount.get("total")),
        "limit": {
            "limit_up": limit.get("limit_up", 0),
            "limit_down": limit.get("limit_down", 0),
            "broken": limit.get("broken", 0),
            "max_boards": limit.get("max_boards", 0),
            "seal_rate": _finite(limit.get("seal_rate")),
        },
        "emotion": {
            "score": _finite(emotion.get("score")),
            "label": emotion.get("label") or "—",
        },
        "top_industries": top_ind,
        "bottom_industries": tail_ind,
        "top_concepts": top_con,
    }


def _collect_recap_digests(as_of_str: str) -> list[dict[str, Any]]:
    try:
        reports = market_recap_reports.list_reports()
    except Exception:  # noqa: BLE001
        return []
    matched = [r for r in reports if r.get("as_of") == as_of_str]
    matched.sort(key=lambda r: SLOT_ORDER.get(str(r.get("slot") or "post_close"), 99))
    out: list[dict[str, Any]] = []
    for r in matched:
        raw_content = str(r.get("content") or "")
        body = raw_content.strip().replace("\n", " ")
        out.append({
            "id": r.get("id"),
            "slot": r.get("slot") or "post_close",
            "summary": r.get("summary") or "",
            "emotion_score": r.get("emotion_score"),
            "emotion_label": r.get("emotion_label") or "",
            "created_at": r.get("created_at") or "",
            "excerpt": body[:240] + ("…" if len(body) > 240 else ""),
            "content": raw_content,
        })
    return out


def _freshness_for(quote_service) -> QuoteFreshness:
    return QuoteFreshness(
        enabled=bool(quote_service and getattr(quote_service, "_enabled", False)),
        paused=bool(quote_service and getattr(quote_service, "_paused", False)),
        interval=getattr(quote_service, "_interval", 6) if quote_service else 6,
    )


def _safe_read_quotes(repo, quote_service, symbols: list[str]) -> dict[str, dict[str, Any]]:
    if not repo or not symbols:
        return {}
    try:
        rows = read_symbol_quotes(repo, quote_service, symbols, _freshness_for(quote_service))
    except Exception as exc:  # noqa: BLE001
        logger.warning("journal quote lookup failed: %s", exc)
        return {}
    return {str(r["symbol"]): r for r in rows if isinstance(r, dict) and r.get("symbol")}


def _collect_holdings(repo, quote_service, data_dir: Path) -> list[dict[str, Any]]:
    try:
        raw_lots = lots_domain.load_all(data_dir)
    except Exception:  # noqa: BLE001
        return []
    if not raw_lots:
        return []

    agg: dict[str, dict[str, Any]] = {}
    for lot in raw_lots:
        sym = str(lot.get("symbol") or "").strip()
        if not sym:
            continue
        qty = _finite(lot.get("qty")) or 0.0
        cost = _finite(lot.get("cost_price")) or 0.0
        bucket = agg.setdefault(sym, {"symbol": sym, "qty": 0.0, "cost_amt": 0.0, "batches": 0, "cost_sum": 0.0})
        bucket["batches"] += 1
        bucket["cost_sum"] += cost
        if qty > 0 and cost > 0:
            bucket["qty"] += qty
            bucket["cost_amt"] += qty * cost

    quotes = _safe_read_quotes(repo, quote_service, list(agg.keys()))
    out: list[dict[str, Any]] = []
    for sym, bucket in agg.items():
        q = quotes.get(sym, {})
        price = _finite(q.get("price"))
        # read_symbol_quotes().change_pct 为小数比值 (0.0366 = +3.66%), 显式乘 100 转为百分点
        ratio = _finite(q.get("change_pct"))
        day_change_pct = round(ratio * 100, 2) if ratio is not None else None
        qty = bucket["qty"]
        avg_cost = (bucket["cost_amt"] / qty) if qty > 0 else (bucket["cost_sum"] / bucket["batches"] if bucket["batches"] else None)
        pnl_pct = round((price - avg_cost) / avg_cost * 100, 2) if price and avg_cost and avg_cost > 0 else None
        unrealized_pnl = round((price - avg_cost) * qty, 2) if price and avg_cost and qty > 0 else None
        out.append({
            "symbol": sym,
            "name": q.get("name") or sym,
            "batches": bucket["batches"],
            "qty": qty,
            "avg_cost": round(avg_cost, 3) if avg_cost is not None else None,
            "price": price,
            "day_change_pct": day_change_pct,
            "pnl_pct": pnl_pct,
            "unrealized_pnl": unrealized_pnl,
        })
    out.sort(key=lambda r: abs(r["unrealized_pnl"] or 0.0), reverse=True)
    return out


def _collect_paper_fills(data_dir: Path, as_of_str: str) -> list[dict[str, Any]]:
    try:
        acc_ids = paper_domain.list_account_ids(data_dir)
    except Exception:  # noqa: BLE001
        return []
    out: list[dict[str, Any]] = []
    for acc_id in acc_ids:
        try:
            fills = paper_domain.load_fills(data_dir, acc_id)
        except Exception:  # noqa: BLE001
            continue
        for f in fills:
            if not isinstance(f, dict):
                continue
            f_date = str(f.get("date") or f.get("filled_at") or "")[:10]
            if f_date != as_of_str:
                continue
            out.append({
                "account_id": acc_id,
                "symbol": f.get("symbol"),
                "name": f.get("name") or f.get("symbol"),
                "side": f.get("side"),
                "qty": f.get("qty"),
                "price": _finite(f.get("price")),
                "amount": _finite(f.get("amount")),
                "fee": _finite(f.get("fee")),
                "realized_pnl": _finite(f.get("realized_pnl")),
            })
    return out


def _collect_watchlist_highlights(repo, quote_service) -> dict[str, Any]:
    try:
        _, _, symbols = watchlist.read_quote_selection(None)
    except Exception:  # noqa: BLE001
        symbols = []
    if not symbols:
        return {"total": 0, "top_up": [], "top_down": []}

    quotes = _safe_read_quotes(repo, quote_service, symbols[:80])
    items: list[dict[str, Any]] = []
    for sym in symbols[:80]:
        q = quotes.get(sym)
        if not q:
            continue
        ratio = _finite(q.get("change_pct"))
        # read_symbol_quotes().change_pct 为小数比值, 显式乘 100 转为百分点
        pct = round(ratio * 100, 2) if ratio is not None else None
        items.append({
            "symbol": sym,
            "name": q.get("name") or sym,
            "price": _finite(q.get("price")),
            "change_pct": pct,
        })
    valid = [x for x in items if x["change_pct"] is not None]
    valid.sort(key=lambda x: x["change_pct"], reverse=True)
    return {
        "total": len(symbols),
        "top_up": valid[:4],
        "top_down": list(reversed(valid[-4:])) if len(valid) > 4 else [],
    }


def _find_prev_plan_source(as_of_str: str, prev_trade_date: date | None) -> dict[str, Any] | None:
    entries = list_entries(limit=120)
    if prev_trade_date is not None:
        exact = next((e for e in entries if e["trade_date"] == prev_trade_date.isoformat()), None)
        if exact and (exact.get("tomorrow_plans") or exact["sections"].get("tomorrow_outlook")):
            return {
                "trade_date": exact["trade_date"],
                "tomorrow_outlook": exact["sections"].get("tomorrow_outlook", ""),
                "tomorrow_plans": exact.get("tomorrow_plans", []),
            }
    for e in entries:
        if e["trade_date"] < as_of_str and (e.get("tomorrow_plans") or e["sections"].get("tomorrow_outlook")):
            return {
                "trade_date": e["trade_date"],
                "tomorrow_outlook": e["sections"].get("tomorrow_outlook", ""),
                "tomorrow_plans": e.get("tomorrow_plans", []),
            }
    return None


def build_journal_snapshot(
    repo,
    quote_service=None,
    depth_service=None,
    target_date: date | None = None,
) -> dict[str, Any]:
    """装配指定日期的客观复盘底稿 (盘面快照 + 同日AI复盘摘要 + 持仓/模拟盘 + 昨日预案 + 已存日记)。"""
    resolved_date = target_date
    latest_data_date: date | None = None
    if resolved_date is None:
        latest_data_date = ScreenerService(repo).latest_date() if repo is not None else None
        resolved_date = latest_data_date or cn_today()
    as_of_str = resolved_date.isoformat()
    prev_trade_date = resolve_prev_trading_day(repo, resolved_date)

    # 无任何本地日线/指标数据时跳过重型市场总览计算，避免空库/同步期间卡住 30s 超时
    has_data = repo is not None and (target_date is not None or latest_data_date is not None)
    if has_data:
        overview = build_market_overview(repo, quote_service, depth_service, as_of=resolved_date)
    else:
        overview = {
            "as_of": as_of_str,
            "indices": [],
            "breadth": {},
            "amount": {},
            "limit": {},
            "emotion": {},
            "industry_rank": [],
            "concept_rank": [],
        }

    market_snap = _compact_market_snapshot(overview)
    data_dir = repo.store.data_dir if repo is not None else settings.data_dir

    recaps = _collect_recap_digests(as_of_str)
    holdings = _collect_holdings(repo, quote_service, data_dir) if repo is not None else []
    paper_fills = _collect_paper_fills(data_dir, as_of_str)
    watchlist_hl = _collect_watchlist_highlights(repo, quote_service) if repo is not None else {
        "total": 0, "top_up": [], "top_down": []
    }
    prev_plan_source = _find_prev_plan_source(as_of_str, prev_trade_date)
    existing_entry = get_entry(as_of_str)
    closed_today = [
        t for t in lots_domain.load_closed_trades(settings.data_dir)
        if (t.get("sell_date") or "") == as_of_str
    ]

    return {
        "trade_date": as_of_str,
        "prev_trade_date": prev_trade_date.isoformat() if prev_trade_date else None,
        "snapshot": {
            "market": market_snap,
            "recaps": recaps,
            "holdings": holdings,
            "paper_fills": paper_fills,
            "watchlist": watchlist_hl,
            "closed_trades": closed_today,
        },
        "prev_plan_source": prev_plan_source,
        "entry": existing_entry,
    }


def build_journal_stats(days: int = 30) -> dict[str, Any]:
    """聚合近 N 篇复盘总结的行为统计、错题-情绪交叉关联、预案兑现率与日历热力图。"""
    all_entries = list_entries(limit=500)
    total_entries = len(all_entries)
    window = all_entries[: max(1, days)]
    window_chrono = list(reversed(window))

    # 连续复盘篇数 (按已有最近一次倒推)
    streak_days = len(all_entries)

    disciplines = [e["discipline_score"] for e in window]
    avg_discipline = round(sum(disciplines) / len(disciplines), 2) if disciplines else 0.0

    mistake_map: dict[str, dict[str, Any]] = {}
    good_map: dict[str, int] = {}
    cycle_map: dict[str, list[int]] = {}
    mindset_map: dict[str, list[int]] = {}
    verdict_counts = {"matched": 0, "exceeded": 0, "missed": 0, "untriggered": 0, "pending": 0}
    trend_series: list[dict[str, Any]] = []

    for e in window_chrono:
        snap_market = (e.get("market_snapshot") or {}) if isinstance(e.get("market_snapshot"), dict) else {}
        emo_score = _finite(((snap_market.get("emotion") or {}) if isinstance(snap_market.get("emotion"), dict) else {}).get("score"))
        m_tags: list[str] = []
        for tag in e.get("behavior_tags") or []:
            if tag in _GOOD_SET:
                good_map[tag] = good_map.get(tag, 0) + 1
            else:
                m_tags.append(tag)
                bucket = mistake_map.setdefault(tag, {"tag": tag, "count": 0, "emo_scores": [], "dates": []})
                bucket["count"] += 1
                if emo_score is not None:
                    bucket["emo_scores"].append(emo_score)
                bucket["dates"].append(e["trade_date"])

        cyc = e.get("market_cycle") or "混沌震荡"
        cycle_map.setdefault(cyc, []).append(e["discipline_score"])
        ms = e.get("mindset") or "冷静客观"
        mindset_map.setdefault(ms, []).append(e["discipline_score"])

        for v in e.get("prev_plan_verdicts") or []:
            key = str(v.get("verdict") or "pending")
            if key in verdict_counts:
                verdict_counts[key] += 1

        trend_series.append({
            "trade_date": e["trade_date"],
            "discipline_score": e["discipline_score"],
            "emotion_score": emo_score,
            "mistake_count": len(m_tags),
        })

    mistake_counts = []
    for b in mistake_map.values():
        emos = b["emo_scores"]
        mistake_counts.append({
            "tag": b["tag"],
            "count": b["count"],
            "pct": round(b["count"] / len(window) * 100, 1) if window else 0.0,
            "avg_emotion_score": round(sum(emos) / len(emos), 1) if emos else None,
            "dates": b["dates"][-5:],
        })
    mistake_counts.sort(key=lambda x: (-x["count"], x["tag"]))

    good_tag_counts = [
        {
            "tag": k,
            "count": v,
            "pct": round(v / len(window) * 100, 1) if window else 0.0,
        }
        for k, v in sorted(good_map.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    cycle_distribution = [
        {"cycle": k, "count": len(vs), "avg_discipline": round(sum(vs) / len(vs), 2)}
        for k, vs in sorted(cycle_map.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]
    mindset_distribution = [
        {"mindset": k, "count": len(vs), "avg_discipline": round(sum(vs) / len(vs), 2)}
        for k, vs in sorted(mindset_map.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]

    judged = verdict_counts["matched"] + verdict_counts["exceeded"] + verdict_counts["missed"]
    hit = verdict_counts["matched"] + verdict_counts["exceeded"]
    verdict_total = sum(verdict_counts.values())

    calendar_days = []
    for e in all_entries[:240]:
        snap_market = (e.get("market_snapshot") or {}) if isinstance(e.get("market_snapshot"), dict) else {}
        emo = (snap_market.get("emotion") or {}) if isinstance(snap_market.get("emotion"), dict) else {}
        tags = e.get("behavior_tags") or []
        good_n = sum(1 for t in tags if t in _GOOD_SET)
        mistake_n = len(tags) - good_n
        calendar_days.append({
            "trade_date": e["trade_date"],
            "title": e.get("title") or "",
            "discipline_score": e["discipline_score"],
            "emotion_score": _finite(emo.get("score")),
            "emotion_label": emo.get("label") or "",
            "market_cycle": e.get("market_cycle") or "",
            "mistake_count": mistake_n,
            "good_count": good_n,
        })

    # T07: 关联已平仓实盘台账, 计算每个行为/错题标签的真实累计盈亏金额
    all_closed = lots_domain.load_closed_trades(settings.data_dir)
    entry_tags_by_date = {e["trade_date"]: list(e.get("behavior_tags") or []) for e in all_entries}
    pnl_attr_map: dict[str, dict[str, Any]] = {}
    realized_total_trades = 0
    realized_total_pnl = 0.0
    realized_has_pnl = False
    r_values: list[float] = []
    for ct in all_closed:
        pnl = _finite(ct.get("realized_pnl"))
        if pnl is None:
            continue
        realized_total_trades += 1
        realized_total_pnl += pnl
        realized_has_pnl = True
        rv = _finite(ct.get("r_multiple"))
        if rv is not None:
            r_values.append(rv)
        tags = [str(t).strip() for t in (ct.get("behavior_tags") or []) if str(t).strip()]
        if not tags:
            tags = entry_tags_by_date.get(str(ct.get("sell_date") or ""), [])
        for tag in dict.fromkeys(tags):
            bucket = pnl_attr_map.setdefault(
                tag,
                {
                    "tag": tag,
                    "is_good": tag in _GOOD_SET,
                    "trade_count": 0,
                    "total_pnl": 0.0,
                    "win_count": 0,
                    "loss_count": 0,
                },
            )
            bucket["trade_count"] += 1
            bucket["total_pnl"] += pnl
            if pnl > 0:
                bucket["win_count"] += 1
            elif pnl < 0:
                bucket["loss_count"] += 1

    behavior_pnl_attribution = sorted(
        [
            {
                **b,
                "total_pnl": round(b["total_pnl"], 2),
                "avg_pnl": round(b["total_pnl"] / b["trade_count"], 2) if b["trade_count"] > 0 else 0.0,
            }
            for b in pnl_attr_map.values()
        ],
        key=lambda x: abs(x["total_pnl"]),
        reverse=True,
    )

    return {
        "total_entries": total_entries,
        "window_days": days,
        "window_entries": len(window),
        "streak_days": streak_days,
        "avg_discipline_score": avg_discipline,
        "mistake_counts": mistake_counts,
        "good_tag_counts": good_tag_counts,
        "cycle_distribution": cycle_distribution,
        "mindset_distribution": mindset_distribution,
        "plan_verdict_summary": {
            **verdict_counts,
            "total": verdict_total,
            "hit_rate_pct": round(hit / judged * 100, 1) if judged > 0 else None,
        },
        "trend_series": trend_series,
        "calendar_days": calendar_days,
        "behavior_pnl_attribution": behavior_pnl_attribution,
        "realized_summary": {
            "total_trades": realized_total_trades,
            "total_realized_pnl": round(realized_total_pnl, 2) if realized_has_pnl else None,
            "avg_r_multiple": round(sum(r_values) / len(r_values), 2) if r_values else None,
        },
    }


def export_entry_markdown(entry: dict[str, Any]) -> str:
    """导出单日复盘总结为 Obsidian/Notion 友好型 Markdown。"""
    td = entry["trade_date"]
    title_suffix = f" · {entry['title']}" if entry.get("title") else ""
    lines: list[str] = [
        f"# {td} 交易复盘总结{title_suffix}",
        "",
        f"- **情绪周期**: {entry.get('market_cycle', '—')} | **行情难度**: {entry.get('market_difficulty', '—')}",
        f"- **交易心态**: {entry.get('mindset', '—')} | **纪律评分**: {'★' * entry.get('discipline_score', 3)}{'☆' * (5 - entry.get('discipline_score', 3))} ({entry.get('discipline_score', 3)}/5)",
    ]
    if entry.get("behavior_tags"):
        lines.append(f"- **行为标签**: {', '.join(entry['behavior_tags'])}")

    snap = entry.get("market_snapshot")
    if isinstance(snap, dict):
        indices = " / ".join(
            f"{x.get('name', x.get('symbol'))} {x.get('change_pct'):+.2f}%"
            for x in (snap.get("indices") or [])
            if _finite(x.get("change_pct")) is not None
        )
        amt = _finite(snap.get("amount_total"))
        amt_str = f"{amt / 1e8:.0f}亿" if amt else "—"
        breadth = snap.get("breadth") or {}
        limit = snap.get("limit") or {}
        emo = snap.get("emotion") or {}
        lines.extend([
            "",
            "## 客观盘面快照",
            f"- 指数: {indices or '—'} | 两市成交: {amt_str} | 涨跌家数: {breadth.get('up', '—')}↑ / {breadth.get('down', '—')}↓",
            f"- 涨停 {limit.get('limit_up', '—')} / 跌停 {limit.get('limit_down', '—')} / 炸板 {limit.get('broken', '—')} / 最高连板 {limit.get('max_boards', '—')} | 情绪分: {emo.get('score', '—')} ({emo.get('label', '—')})",
        ])

    verdicts = entry.get("prev_plan_verdicts") or []
    if verdicts:
        lines.extend(["", f"## 前日预案验真 ({entry.get('prev_plan_date') or '前序计划'})"])
        for v in verdicts:
            lbl = PLAN_VERDICT_LABELS.get(v.get("verdict", "pending"), "待核验")
            tgt = f"[{v['target']}] " if v.get("target") else ""
            note_suffix = f"（偏差说明：{v['note']}）" if v.get("note") else ""
            lines.append(f"- **{lbl}** · {tgt}若 {v.get('condition') or '—'} → {v.get('action') or '—'}{note_suffix}")

    sec = entry.get("sections") or {}
    lines.extend([
        "",
        "## 1. 今日盘面与情绪周期定性",
        sec.get("market_read") or "（待补充）",
        "",
        "## 2. 今日操作与持仓归因",
        sec.get("trade_attribution") or "（待补充）",
    ])
    for tn in entry.get("trade_notes") or []:
        q_badge = "好交易" if tn.get("quality") == "good" else "坏交易" if tn.get("quality") == "bad" else "记录"
        pnl = f" ({tn['pnl_pct']:+.2f}%)" if tn.get("pnl_pct") is not None else ""
        lines.append(f"- [{q_badge}] {tn.get('name') or tn.get('symbol')} {tn.get('symbol')}{pnl}: {tn.get('note') or ''}")

    lines.extend([
        "",
        "## 3. 得失与错题反思",
        sec.get("lessons") or "（待补充）",
        "",
        "## 4. 明日推演与 If-Then 预案",
        sec.get("tomorrow_outlook") or "（待补充）",
    ])
    for p in entry.get("tomorrow_plans") or []:
        tgt = f"[{p['target']}] " if p.get("target") else ""
        lines.append(f"- {tgt}若 {p.get('condition') or '—'} → 则 {p.get('action') or '—'}")

    klinks = entry.get("knowledge_links") or []
    if klinks:
        lines.extend(["", "## 关联投研知识"])
        for kl in klinks:
            lines.append(f"- {kl.get('title')} (`/knowledge/{kl.get('category')}?article={kl.get('article_id')}`)")

    lines.append("")
    return "\n".join(lines)


def export_period_markdown(days: int = 5) -> str:
    """汇总近 N 篇复盘总结导出周期复盘文档。"""
    entries = list_entries(limit=days)
    stats = build_journal_stats(days=days)
    lines = [
        f"# 周期交易复盘汇总 (近 {stats['window_entries']} 个记录日)",
        "",
        f"- 平均纪律评分: **{stats['avg_discipline_score']} / 5** | 预案兑现率: **{stats['plan_verdict_summary']['hit_rate_pct'] if stats['plan_verdict_summary']['hit_rate_pct'] is not None else '—'}%**",
    ]
    if stats["mistake_counts"]:
        top_m = ", ".join(f"{m['tag']}({m['count']}次)" for m in stats["mistake_counts"][:5])
        lines.append(f"- 高频失误标签: {top_m}")
    if stats["good_tag_counts"]:
        top_g = ", ".join(f"{g['tag']}({g['count']}次)" for g in stats["good_tag_counts"][:5])
        lines.append(f"- 正向纪律亮点: {top_g}")
    lines.append("")
    for e in reversed(entries):
        lines.append("---")
        lines.append("")
        lines.append(export_entry_markdown(e))
    return "\n".join(lines)


def _format_snapshot_for_prompt(bundle: dict[str, Any], raw_notes: str, mindset: str, discipline_score: int, behavior_tags: list[str], prev_plan_verdicts: list[dict[str, Any]]) -> str:
    snap = bundle["snapshot"]
    m = snap["market"]
    lines = [
        f"复盘目标日: {bundle['trade_date']} (上一交易日: {bundle.get('prev_trade_date') or '未知'})",
        "",
        "## 客观行情快照",
        "指数表现: " + (" / ".join(
            f"{x.get('name', x.get('symbol'))} {x.get('change_pct'):+.2f}%"
            for x in (m.get("indices") or []) if _finite(x.get("change_pct")) is not None
        ) or "暂无指数数据"),
        f"全市场宽度: 上涨 {m['breadth'].get('up', 0)} / 下跌 {m['breadth'].get('down', 0)} (上涨占比 {m['breadth'].get('up_pct', '—')}%, 中位数 {m['breadth'].get('median_pct', '—')}%)",
        f"两市成交额: {round((m.get('amount_total') or 0) / 1e8, 1) if m.get('amount_total') else '—'} 亿元",
        f"涨跌停结构: 涨停 {m['limit'].get('limit_up', 0)} / 跌停 {m['limit'].get('limit_down', 0)} / 炸板 {m['limit'].get('broken', 0)} / 最高连板 {m['limit'].get('max_boards', 0)} | 情绪分 {m['emotion'].get('score', '—')} ({m['emotion'].get('label', '—')})",
        "领涨行业: " + ("、".join(f"{x['name']}({x.get('change_pct') or 0:+.2f}%)" for x in m.get("top_industries") or []) or "—"),
        "领涨题材: " + ("、".join(f"{x['name']}({x.get('change_pct') or 0:+.2f}%)" for x in m.get("top_concepts") or []) or "—"),
    ]
    if snap.get("recaps"):
        lines.append("")
        lines.append("## 当日 AI 大盘复盘摘要")
        for r in snap["recaps"]:
            lines.append(f"- [{r['slot']}] {r.get('summary') or r.get('excerpt')}")
    if snap.get("holdings"):
        lines.append("")
        lines.append("## 登记持仓批次快照")
        for h in snap["holdings"][:12]:
            lines.append(f"- {h['name']}({h['symbol']}): 现价 {h.get('price')}, 成本 {h.get('avg_cost')}, 当日 {h.get('day_change_pct') if h.get('day_change_pct') is not None else '—'}%, 浮盈 {h.get('pnl_pct') if h.get('pnl_pct') is not None else '—'}%")
    if snap.get("paper_fills"):
        lines.append("")
        lines.append("## 模拟盘当日成交")
        for f in snap["paper_fills"][:12]:
            lines.append(f"- {f['name']}({f['symbol']}) {f['side']} {f['qty']}股 @ {f['price']}")

    prev = bundle.get("prev_plan_source")
    if prev:
        lines.append("")
        lines.append(f"## 上一交易日({prev['trade_date']})预案")
        if prev.get("tomorrow_outlook"):
            lines.append(f"推演文本: {prev['tomorrow_outlook']}")
        for p in prev.get("tomorrow_plans") or []:
            lines.append(f"- [{p.get('target') or '大盘'}] 若 {p.get('condition')} → 则 {p.get('action')}")

    if prev_plan_verdicts:
        lines.append("")
        lines.append("## 交易员自填昨日计划验真")
        for v in prev_plan_verdicts:
            lbl = PLAN_VERDICT_LABELS.get(v.get("verdict", "pending"), "待核验")
            lines.append(f"- {lbl}: [{v.get('target') or '大盘'}] 若 {v.get('condition')} → {v.get('action')} ({v.get('note') or ''})")

    lines.extend([
        "",
        "## 交易员主观输入",
        f"心态: {mindset} | 自评纪律分: {discipline_score}/5 | 标签: {', '.join(behavior_tags) if behavior_tags else '无'}",
        f"盘中零碎笔记/成交补充:\n{raw_notes.strip() or '（未额外填写，请严格基于上述客观盘面、持仓与前日预案起草）'}",
    ])
    return "\n".join(lines)


async def draft_journal_stream(
    repo,
    quote_service=None,
    depth_service=None,
    *,
    trade_date: date | None = None,
    raw_notes: str = "",
    mindset: str = "冷静客观",
    discipline_score: int = 3,
    behavior_tags: list[str] | None = None,
    prev_plan_verdicts: list[dict[str, Any]] | None = None,
) -> AsyncIterator[str]:
    """流式生成个人复盘总结四段式初稿 (NDJSON: meta/delta/error/done)。"""
    bundle = build_journal_snapshot(repo, quote_service, depth_service, target_date=trade_date)
    m = bundle["snapshot"]["market"]
    yield json.dumps({
        "type": "meta",
        "trade_date": bundle["trade_date"],
        "emotion_score": m["emotion"].get("score"),
        "emotion_label": m["emotion"].get("label"),
    }, ensure_ascii=False)

    system_prompt = """你是一位服务于职业 A 股交易员的资深复盘教练。请严格根据下面提供的「客观走势快照、持仓与成交记录、上一交易日预案验真、交易员盘中笔记」，以第一人称（「我 / 今日组合」）帮他起草一份可直接修改定稿的【每日复盘总结初稿】。

严格要求:
1. 必须严格输出以下 4 个二级标题，标题文字一字不改:
## 1. 今日盘面与情绪周期定性
## 2. 今日操作与持仓归因
## 3. 得失与错题反思
## 4. 明日推演与 If-Then 预案
2. 所有指数、成交额、涨跌停、持仓盈亏必须严格引用所给数据，严禁编造未提供的成交或新闻；没有持仓或笔记时聚焦大盘结构、预案核验与明日观察条件。
3. 不得给出任何第三方荐股或“明天必涨/必跌”的绝对化预测；第4段必须用可验证的「若……（信号/量能/板块阈值），则……（观察/应对节奏）」If-Then 条件句表达。
4. 语言简练硬核、直击矛盾，总字数 550-900 字。"""

    user_prompt = _format_snapshot_for_prompt(
        bundle,
        raw_notes=raw_notes,
        mindset=mindset,
        discipline_score=discipline_score,
        behavior_tags=behavior_tags or [],
        prev_plan_verdicts=prev_plan_verdicts or [],
    )

    try:
        from app.services.ai_provider import stream_ai_text

        got_content = False
        async for delta in stream_ai_text(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.45,
            max_tokens=None,
            prefer_final_answer=True,
        ):
            got_content = True
            yield json.dumps({"type": "delta", "content": delta}, ensure_ascii=False)
    except Exception as exc:
        logger.exception("Journal AI draft failed: %s", exc)
        yield json.dumps({"type": "error", "message": f"AI 起草失败: {exc}"}, ensure_ascii=False)
        return

    if not got_content:
        yield json.dumps({"type": "error", "message": "AI 未返回正文，请检查模型配置后重试"}, ensure_ascii=False)
        return
    yield json.dumps({"type": "done"}, ensure_ascii=False)


async def period_summary_stream(days: int = 20) -> AsyncIterator[str]:
    """流式生成近 N 个复盘记录日的行为与纪律体检报告。"""
    entries = list_entries(limit=days)
    stats = build_journal_stats(days=days)
    yield json.dumps({
        "type": "meta",
        "window_days": days,
        "window_entries": stats["window_entries"],
    }, ensure_ascii=False)

    if not entries:
        yield json.dumps({"type": "error", "message": "暂无复盘总结记录，请先保存至少 1 篇每日总结"}, ensure_ascii=False)
        return

    digest_lines = [
        f"统计窗口: 最近 {stats['window_entries']} 篇复盘 (请求窗口 {days} 篇)",
        f"平均纪律分: {stats['avg_discipline_score']}/5 | 预案兑现率: {stats['plan_verdict_summary'].get('hit_rate_pct')}%",
        "高频错题: " + ("、".join(f"{m['tag']}({m['count']}次, 当时均分情绪{m.get('avg_emotion_score')})" for m in stats["mistake_counts"]) or "无"),
        "正向标签: " + ("、".join(f"{g['tag']}({g['count']}次)" for g in stats["good_tag_counts"]) or "无"),
        "",
        "## 逐日样本摘要",
    ]
    for e in reversed(entries[:20]):
        digest_lines.append(
            f"- {e['trade_date']} | 周期:{e['market_cycle']} | 心态:{e['mindset']} | 纪律:{e['discipline_score']}/5 | 标签:{','.join(e['behavior_tags']) or '无'} | 反思:{(e['sections'].get('lessons') or '')[:120]}"
        )

    system_prompt = """你是一位专注交易心理学与执行力诊断的资深交易教练。请基于交易员最近一段时间真实的每日复盘数据，给出一份冷静、一针见血的【周期行为体检报告】（Markdown，600-900字），包含：
## 1. 核心行为画像与纪律趋势
## 2. 高频失误与市场情绪/心态关联诊断
## 3. 预案执行力评估（知行合一缺口）
## 4. 下一周期 3 条可量化的硬性交易纪律
严格基于给定数据归纳，不空泛说教，不提供任何个股买卖建议。"""

    try:
        from app.services.ai_provider import stream_ai_text

        got_content = False
        async for delta in stream_ai_text(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": "\n".join(digest_lines)},
            ],
            temperature=0.4,
            max_tokens=None,
            prefer_final_answer=True,
        ):
            got_content = True
            yield json.dumps({"type": "delta", "content": delta}, ensure_ascii=False)
    except Exception as exc:
        logger.exception("Journal AI period summary failed: %s", exc)
        yield json.dumps({"type": "error", "message": f"AI 周期体检失败: {exc}"}, ensure_ascii=False)
        return

    if not got_content:
        yield json.dumps({"type": "error", "message": "AI 未返回正文，请检查模型配置后重试"}, ensure_ascii=False)
        return
    yield json.dumps({"type": "done"}, ensure_ascii=False)


# ── T02: 结构化 If-Then 预案 → 监控规则桥接 & 盘后自动初判 ──────────────
def plan_to_monitor_rule(
    trade_date: str,
    plan_id: str,
    data_dir: Path,
    repo: Any = None,
    *,
    default_channels: list[str] | None = None,
) -> dict[str, Any]:
    """将复盘预案映射为幂等的监控规则 (change_pct 显式转小数比值)."""
    import hashlib

    from app.strategy import monitor_rules

    day = _validate_date_str(trade_date)
    with _STORE_LOCK:
        store = _read_store_unlocked()
        entry = (store.get("entries") or {}).get(day)
        if not entry:
            raise KeyError(f"未找到 {day} 的复盘总结")
        plans = entry.get("tomorrow_plans") or []
        plan = next((p for p in plans if p.get("id") == plan_id), None)
        if plan is None:
            raise KeyError(f"未找到预案 {plan_id}")

        symbol = str(plan.get("symbol") or "").strip().upper()
        ctype = str(plan.get("condition_type") or "text").strip()
        trigger_val = _finite(plan.get("trigger_value"))
        if not symbol:
            raise ValueError("该预案未填写证券代码，无法生成监控规则")
        if ctype == "text" or ctype not in PLAN_CONDITION_TYPES:
            raise ValueError("纯文本预案不支持一键转监控，请选择突破/跌破价格或涨跌幅条件")
        if trigger_val is None:
            raise ValueError("请先填写有效的触发阈值")

        short_hash = hashlib.sha1(f"{day}:{plan_id}".encode()).hexdigest()[:10]
        rule_id = f"jp_{day.replace('-', '')}_{short_hash}"

        if ctype == "price_above":
            cond = {"field": "close", "op": ">=", "value": round(trigger_val, 4)}
            desc = f"突破 ¥{trigger_val:g}"
        elif ctype == "price_below":
            cond = {"field": "close", "op": "<=", "value": round(trigger_val, 4)}
            desc = f"跌破 ¥{trigger_val:g}"
        elif ctype == "pct_above":
            # monitor.py 中 change_pct 为小数比值 (0.0366 == +3.66%)
            cond = {"field": "change_pct", "op": ">=", "value": round(trigger_val / 100.0, 6)}
            desc = f"涨幅 ≥ {trigger_val:g}%"
        else:
            cond = {"field": "change_pct", "op": "<=", "value": round(trigger_val / 100.0, 6)}
            desc = f"跌幅 ≤ {trigger_val:g}%"

        asset_type = "stock"
        if repo is not None:
            try:
                asset_type = repo.resolve_asset_type(symbol) or "stock"
            except Exception:  # noqa: BLE001
                asset_type = "stock"

        action_text = str(plan.get("action") or "").strip()
        msg = f"复盘预案({day}) · {symbol} {desc}"
        if action_text:
            msg += f" → {action_text}"

        rule: dict[str, Any] = {
            "id": rule_id,
            "name": f"预案 · {symbol} {desc}",
            "type": "price",
            "asset_type": asset_type,
            "scope": "symbols",
            "symbols": [symbol],
            "conditions": [cond],
            "logic": "and",
            "cooldown_seconds": 86400,
            "severity": "warn",
            "message": msg,
            "enabled": True,
            "webhook_channels": list(default_channels or []),
        }
        existing_rule = monitor_rules.load_one(data_dir, rule_id)
        if existing_rule and existing_rule.get("created_at"):
            rule["created_at"] = existing_rule["created_at"]
        monitor_rules.validate(rule)
        rule = monitor_rules.normalize(rule)
        monitor_rules.save_one(data_dir, rule)

        plan["linked_rule_id"] = rule_id
        entry["updated_at"] = cn_now().isoformat()
        _write_store_unlocked(store)
        return {"rule": rule, "entry": _normalize_entry(day, entry)}


def verify_prev_plans(trade_date: str, repo: Any) -> dict[str, Any]:
    """基于目标交易日原始 OHLC 对前一篇结构化预案进行盘后自动初判 (不覆盖人工已填结论)."""
    day_str = _validate_date_str(trade_date)
    target_day = date.fromisoformat(day_str)
    prev_source = _find_prev_plan_source(day_str, target_day - timedelta(days=1))
    if not prev_source:
        return {"trade_date": day_str, "prev_plan_date": None, "verdicts": [], "verified_count": 0}

    existing_entry = get_entry(day_str)
    existing_map = {
        v.get("plan_id"): v for v in (existing_entry.get("prev_plan_verdicts") if existing_entry else []) or []
    }
    verdicts: list[dict[str, Any]] = []
    verified_count = 0

    for plan in prev_source.get("tomorrow_plans") or []:
        pid = str(plan.get("id") or "")
        prev_v = existing_map.get(pid) or {}
        symbol = str(plan.get("symbol") or "").strip().upper()
        ctype = str(plan.get("condition_type") or "text").strip()
        trigger_val = _finite(plan.get("trigger_value"))

        base = {
            "plan_id": pid,
            "target": plan.get("target") or symbol,
            "condition": plan.get("condition") or "",
            "action": plan.get("action") or "",
            "verdict": prev_v.get("verdict") or "pending",
            "note": prev_v.get("note") or "",
        }
        # 保留人工已判定的非 pending 结果
        if base["verdict"] != "pending" or not symbol or ctype == "text" or trigger_val is None or repo is None:
            verdicts.append(base)
            continue

        auto_verdict = "untriggered"
        auto_note = "当日停牌或无行情数据"
        try:
            df = repo.get_daily(symbol, start=target_day - timedelta(days=10), end=target_day)
        except Exception:  # noqa: BLE001
            df = None

        if df is not None and not df.is_empty():
            sort_col = "trade_date" if "trade_date" in df.columns else ("date" if "date" in df.columns else None)
            if sort_col:
                df = df.sort(sort_col)
            rows = df.to_dicts()
            bar = next((r for r in rows if str(r.get(sort_col or "trade_date") or "")[:10] == day_str), None)
            if bar is not None:
                bar_idx = rows.index(bar)
                prev_close = _finite(rows[bar_idx - 1].get("close")) if bar_idx > 0 else None
                high = _finite(bar.get("high"))
                low = _finite(bar.get("low"))
                close = _finite(bar.get("close"))
                if ctype == "price_above" and high is not None and close is not None:
                    if high >= trigger_val and close >= trigger_val:
                        auto_verdict = "matched"
                        auto_note = f"自动初判：最高 {high:.2f} 突破且收盘站上 {close:.2f} (阈值 {trigger_val:g})"
                    elif high >= trigger_val:
                        auto_verdict = "missed"
                        auto_note = f"自动初判：盘中最高 {high:.2f} 触及，但收盘回落至 {close:.2f}"
                    else:
                        auto_verdict = "untriggered"
                        auto_note = f"自动初判：最高 {high:.2f} 未达 {trigger_val:g}"
                elif ctype == "price_below" and low is not None and close is not None:
                    if low <= trigger_val and close <= trigger_val:
                        auto_verdict = "matched"
                        auto_note = f"自动初判：最低 {low:.2f} 跌破且收盘 {close:.2f} (阈值 {trigger_val:g})"
                    elif low <= trigger_val:
                        auto_verdict = "missed"
                        auto_note = f"自动初判：盘中最低 {low:.2f} 触及，但收盘收回至 {close:.2f}"
                    else:
                        auto_verdict = "untriggered"
                        auto_note = f"自动初判：最低 {low:.2f} 未破 {trigger_val:g}"
                elif ctype in ("pct_above", "pct_below") and prev_close and prev_close > 0 and close is not None:
                    close_pct = (close / prev_close - 1.0) * 100.0
                    high_pct = (high / prev_close - 1.0) * 100.0 if high is not None else close_pct
                    low_pct = (low / prev_close - 1.0) * 100.0 if low is not None else close_pct
                    if ctype == "pct_above":
                        if close_pct >= trigger_val:
                            auto_verdict = "matched"
                            auto_note = f"自动初判：收盘涨幅 {close_pct:+.2f}% ≥ {trigger_val:g}%"
                        elif high_pct >= trigger_val:
                            auto_verdict = "missed"
                            auto_note = f"自动初判：盘中最高 {high_pct:+.2f}% 触及，收盘 {close_pct:+.2f}%"
                        else:
                            auto_verdict = "untriggered"
                            auto_note = f"自动初判：最高涨幅 {high_pct:+.2f}% 未达 {trigger_val:g}%"
                    else:
                        if close_pct <= trigger_val:
                            auto_verdict = "matched"
                            auto_note = f"自动初判：收盘涨跌 {close_pct:+.2f}% ≤ {trigger_val:g}%"
                        elif low_pct <= trigger_val:
                            auto_verdict = "missed"
                            auto_note = f"自动初判：盘中最低 {low_pct:+.2f}% 触及，收盘 {close_pct:+.2f}%"
                        else:
                            auto_verdict = "untriggered"
                            auto_note = f"自动初判：最低涨跌 {low_pct:+.2f}% 未破 {trigger_val:g}%"

        base["verdict"] = auto_verdict
        base["note"] = auto_note
        verified_count += 1
        verdicts.append(base)

    return {
        "trade_date": day_str,
        "prev_plan_date": prev_source.get("trade_date"),
        "verdicts": verdicts,
        "verified_count": verified_count,
    }


def append_tomorrow_plan(
    trade_date: str,
    plan_payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """原子追加一条 If-Then 预案到指定日期的复盘记录 (不覆写已有正文/核验/操作记录)."""
    day = _validate_date_str(trade_date)
    raw = dict(plan_payload or {})
    if not raw.get("id"):
        raw["id"] = f"plan_{int(time.time() * 1000):x}_{secrets.token_hex(2)}"
    normalized_list = _normalize_plans([raw], default_prefix=f"cp_{day.replace('-', '')}")
    if not normalized_list:
        raise ValueError("请填写有效的预案标的、条件或执行动作")
    new_plan = normalized_list[0]
    now_iso = cn_now().isoformat(timespec="seconds")

    with _STORE_LOCK:
        store = _read_store_unlocked()
        entries = store.setdefault("entries", {})
        existing = entries.get(day)
        if isinstance(existing, dict):
            entry = dict(existing)
            plans = list(entry.get("tomorrow_plans") or [])
            plans.append(new_plan)
            entry["tomorrow_plans"] = plans
            entry["updated_at"] = now_iso
        else:
            entry = {
                "tomorrow_plans": [new_plan],
                "created_at": now_iso,
                "updated_at": now_iso,
            }
        entries[day] = entry
        _write_store_unlocked(store)
        return new_plan, _normalize_entry(day, entry)
