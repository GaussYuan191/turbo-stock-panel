"""Assemble the A-share event timeline and review queue from persisted sources."""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from functools import partial

import httpx

from app.custom.stock_research.store import ResearchStore
from app.data_providers.base import ProviderRequestError
from app.market_time import cn_now
from app.services import watchlist
from app.services.shared_work import SharedWork
from app.services.stock_messages import MessagesUnavailableError, get_stock_messages
from app.strategy import lots

from . import sources

_SYMBOL = re.compile(r"[0-9]{6}\.(?:SH|SZ|BJ)")
_MAX_STOCKS = 30
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="event-calendar")
_WORK = SharedWork("event-calendar", max_pending=4, max_entries=4, wait_timeout_s=120)
_SOURCE_WORK = SharedWork("event-calendar-source", max_pending=24, max_entries=12)
_ORDER = ("criterion", "review", "action", *sources.COMPANY_FEEDS, "macro")
_TYPES = ("decision_point", "falsifier")
logger = logging.getLogger(__name__)


def _cached(store, symbol, dataset, fetch, refresh, ttl_hours=6):
    def run():
        old = store.snapshot(symbol, dataset)
        if old is not None and not refresh:
            age = cn_now() - datetime.fromisoformat(old["saved_at"])
            if age < timedelta(hours=ttl_hours):
                return old, None
        try:
            rows = fetch()
        except (RuntimeError, ValueError, OSError, httpx.HTTPError, ProviderRequestError, MessagesUnavailableError) as exc:
            logger.info("事件日历取数失败 %s %s (%s)", symbol, dataset, type(exc).__name__)
            return old, "刷新失败，沿用已保存数据" if old is not None else "暂未取到数据"
        stamp = cn_now().astimezone(UTC).isoformat(timespec="microseconds")
        store.save_snapshots([(symbol, dataset, rows)], saved_at=stamp)
        return {"data": rows, "saved_at": stamp}, None

    return _SOURCE_WORK.run((store.path, symbol, dataset, refresh), run)


def _public_rows(store, symbols, names, start, end, refresh):
    tasks = []
    for symbol in symbols:
        for kind, (key, label, _, spec) in sources.COMPANY_FEEDS.items():
            fetch = partial(sources.report_rows, symbol, spec, recent_only=kind == "disclosure")
            job = _POOL.submit(_cached, store, symbol, key, fetch, refresh)
            tasks.append((symbol, kind, label, job))
    week = start - timedelta(days=start.weekday())
    while week <= end:
        stop = week + timedelta(days=6)
        label = f"宏观日历 {week} 至 {stop}"
        job = _POOL.submit(_cached, store, "@calendar", f"macro.{week}",
                           partial(sources.macro_week, week, stop), refresh)
        tasks.append((None, "macro", label, job))
        week += timedelta(days=7)

    result, gaps = [], []
    for symbol, kind, label, job in tasks:
        snapshot, issue = job.result()
        name = names.get(symbol) or symbol or ""
        if issue:
            gaps.append(f"{name} {label}：{issue}".lstrip())
        if snapshot is None:
            continue
        if kind == "macro":
            result.extend({**row, "source": sources.MACRO_SOURCE, "fetched_at": snapshot["saved_at"]}
                          for row in snapshot["data"])
        else:
            result.extend(sources.company_events(kind, symbol, name, snapshot, start.isoformat()))
    return result, gaps


def _event(row, name, day, kind, title, detail):
    return dict(date=day, kind=kind, symbol=row["symbol"], name=name, title=title, detail=detail,
                source="我的台账", fetched_at=None, ref=row["id"])


def _verdicts(criteria, theses, names, today):
    calibration, due, judged = [], [], []
    for kind in _TYPES:
        typed = [row for row in criteria if row["type"] == kind]
        pending = [row for row in typed if row["status"] == "pending"]
        calibration.append({
            "type": kind,
            **{status: sum(row["status"] == status for row in typed) for status in ("met", "broken", "dropped")},
            "due": sum(bool(row.get("due") and row["due"] <= today) for row in pending),
            "upcoming": sum(bool(row.get("due") and row["due"] > today) for row in pending),
            "unscheduled": sum(not row.get("due") for row in pending),
        })
    for entry in criteria:
        wrapped = {"entry": entry, "name": names.get(entry["symbol"]) or entry["symbol"],
                   "thesis": theses.get(entry.get("thesis_id"), {}).get("title")}
        if entry["status"] != "pending":
            judged.append(wrapped)
        elif entry.get("due") and entry["due"] <= today:
            due_at = date.fromisoformat(entry["due"])
            created = datetime.fromisoformat(entry["created_at"]).astimezone(sources.SHANGHAI).date()
            wrapped["since"] = min(created, due_at).isoformat()
            due.append(wrapped)
    due.sort(key=lambda item: (item["entry"]["due"], item["entry"]["created_at"]))
    judged.sort(key=lambda item: (item["entry"].get("judged_at") or "", item["entry"]["updated_at"]), reverse=True)
    return {"calibration": calibration, "due": due, "judged": judged[:20]}


def build(repo, days: int, *, refresh: bool = False) -> dict:
    now = cn_now()
    start = now.date()
    end = start + timedelta(days=days)
    today = start.isoformat()
    store = ResearchStore(repo.store.data_dir)
    holdings = lots.load_all(repo.store.data_dir)
    origins: dict[str, list[str]] = {}
    held = list(dict.fromkeys(row["symbol"] for row in holdings if (sources.number(row.get("qty")) or 0) > 0))
    watched = list(dict.fromkeys(row["symbol"] for row in watchlist.list_symbols()))
    for symbols, label in ((held, "持有"), (watched, "自选")):
        for symbol in symbols:
            origins.setdefault(symbol, []).append(label)
    names = repo.get_name_map(list(origins)) if origins else {}
    gaps, stocks = [], []
    unsupported = []
    for symbol in origins:
        if _SYMBOL.fullmatch(symbol) and repo.resolve_asset_type(symbol) == "stock":
            stocks.append(symbol)
        else:
            unsupported.append(symbol)
    if unsupported:
        gaps.append("公司事件仅覆盖 A 股个股，未查询 " + "、".join(unsupported))
    if len(stocks) > _MAX_STOCKS:
        gaps.append(f"公司事件优先查询持有标的。本次查询 {_MAX_STOCKS} 只，另有 {len(stocks) - _MAX_STOCKS} 只未查询")
    checked = tuple(stocks[:_MAX_STOCKS])
    events, source_gaps = _WORK.run(
        (store.path, checked, start, end, refresh),
        lambda: _public_rows(store, checked, names, start, end, refresh),
    )
    journal = store.journal()
    missing_names = {row["symbol"] for row in journal + holdings if row["symbol"] not in names}
    if missing_names:
        names.update(repo.get_name_map(list(missing_names)))
    criteria = [row for row in journal if row["kind"] == "criterion"]
    theses = {row["id"]: row for row in journal if row["kind"] == "thesis"}
    personal = []
    for row in criteria:
        if row["status"] == "pending" and (due := sources.day(row.get("due"))):
            title = "证伪条件到期" if row["type"] == "falsifier" else "裁决点到期"
            personal.append(_event(row, names.get(row["symbol"]) or row["symbol"], due, "criterion", title, [row["statement"]]))
    for row in theses.values():
        if row["status"] == "active" and (review := sources.day(row.get("review_by"))):
            personal.append(_event(row, names.get(row["symbol"]) or row["symbol"], review, "review", "论点复核日", [row["title"]]))
    for row in holdings:
        if (due := sources.day(row.get("remind_date"))) and due >= today:
            personal.append(_event(row, names.get(row["symbol"]) or row["symbol"], due, "action", "持仓提醒到期", []))
    ordered = sorted([*events, *personal], key=lambda row: (
        row["date"], _ORDER.index(row["kind"]), row.get("time") or "", row["symbol"] or "", row["title"],
    ))
    seen = set()
    unique = []
    for row in ordered:
        key = (row["kind"], row["date"], row["symbol"], row["name"], row.get("time"), row["title"], *row["detail"], row.get("ref"))
        if key not in seen:
            seen.add(key)
            unique.append(row)
    return {
        "window": {"from": today, "to": end.isoformat(), "days": days},
        "generated_at": now.isoformat(),
        "symbols": [{"symbol": symbol, "name": names.get(symbol) or symbol, "origins": labels}
                    for symbol, labels in origins.items()],
        "events": [row for row in unique if today <= row["date"] <= end.isoformat()],
        "overdue": [row for row in unique if row["date"] < today and row["kind"] in ("criterion", "review", "disclosure")],
        "gaps": [*gaps, *source_gaps],
        "verdicts": _verdicts(criteria, theses, names, today),
    }


def facts(repo, symbol: str, since: date, refresh: bool = False) -> dict:
    store = ResearchStore(repo.store.data_dir)
    snapshot, note = _cached(
        store, symbol, "calendar.announcements", partial(get_stock_messages, symbol, "announcements"),
        refresh, ttl_hours=2,
    )
    rows = snapshot["data"] if snapshot is not None else []
    today = cn_now().date().isoformat()
    dated = sorted(((day, row) for row in rows if (day := sources.day(row.get("published_at")))),
                   key=lambda entry: entry[0], reverse=True)
    matches = [{**row, "date": day} for day, row in dated if since.isoformat() <= day <= today]
    if dated and dated[-1][0] > since.isoformat() and len(rows) >= 50:
        coverage = f"来源仅返回最近公告，{dated[-1][0]} 以前未覆盖"
        note = f"{note}。{coverage}" if note else coverage
    return {"items": matches[:15], "total": len(matches),
            "fetched_at": snapshot["saved_at"] if snapshot else None, "note": note}
