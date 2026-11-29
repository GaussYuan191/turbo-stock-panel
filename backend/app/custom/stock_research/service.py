from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, time, timedelta

import httpx

from app.market_time import cn_now
from app.services.periodic_klines import read_routed_daily_window
from app.services.shared_work import SharedWork

from . import analysis, sources
from .store import ResearchStore

logger = logging.getLogger(__name__)
_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="stock-research")
_WORK = SharedWork("stock-research", max_pending=12, max_entries=12)
BENCHMARK = "000300.SH"


def _market_days() -> tuple[date, date]:
    now = cn_now()
    return now.date(), now.date() - timedelta(days=now.time() < time(15, 30))


def _closes(repo, capset, symbol, asset, start, end, refresh) -> dict[str, float]:
    try:
        frame = read_routed_daily_window(capset, symbol, asset, start, end, refresh)
    except (RuntimeError, ValueError, httpx.HTTPError):
        logger.info("研究日 K 取数失败，尝试本地行情 (%s)", symbol, exc_info=True)
        frame = repo.get_daily_asset(asset, symbol, start, end, columns=["date", "close"])
    if frame.is_empty():
        frame = repo.get_daily_asset(asset, symbol, start, end, columns=["date", "close"])
    if frame.is_empty():
        raise sources.SourceError("暂无可用的日 K 收盘价")
    return {str(stamp)[:10]: close for stamp, value in frame.select("date", "close").iter_rows()
            if (close := sources.number(value)) is not None and close > 0}


def _fetch_inputs(store, symbol, plans):
    futures = {key: _POOL.submit(fetch) for key, (_, fetch) in plans.items()}
    found, writes, warnings, missing = {}, [], [], set()
    for key, future in futures.items():
        label = plans[key][0]
        try:
            found[key] = future.result()
            writes.append((symbol, key, found[key]))
        except (RuntimeError, ValueError, httpx.HTTPError) as exc:
            logger.warning("个股研究取数异常 %s %s: %s", symbol, key, exc)
            old = store.snapshot(symbol, key)
            if old is None:
                found[key] = None
                missing.add(key)
                warnings.append(f"{label}暂不可用。")
            else:
                found[key] = old["data"]
                warnings.append(f"{label}刷新失败，使用已入库数据。")
    return found, writes, warnings, missing


def _commit(store, symbol, key, result, writes, warnings, *, retain=()) -> dict:
    previous = store.snapshot(symbol, key)
    if retain and previous is not None:
        if writes:
            store.save_snapshots(writes)
        return {**previous, "warnings": [*warnings, "保留已入库的上一次结果。"]}
    if result is None:
        if writes:
            store.save_snapshots(writes)
        if previous is not None:
            return {**previous, "warnings": [*warnings, "保留已入库的上一次结果。"]}
        raise sources.SourceError(" ".join(warnings) or "暂无可计算的研究数据")
    result["notes"] = [*result.get("notes", []), *warnings]
    stamp, _ = store.save_snapshots([*writes, (symbol, key, result)])
    return {"saved_at": stamp, "origin": "公开 A 股数据", "data": result}


def earnings(repo, capset, symbol: str, *, refresh: bool = False) -> dict:
    store = ResearchStore(repo.store.data_dir)
    if not refresh and (cached := store.snapshot(symbol, "earnings")) is not None:
        return cached

    def fetch():
        today, end = _market_days()
        inputs, writes, warnings, missing = _fetch_inputs(store, symbol, {
            "reports": ("财报披露日", lambda: sources.report_rows(symbol, sources.DISCLOSURES, recent_only=True)),
            "consensus": ("同花顺一致预期", lambda: sources.consensus(symbol)),
            "events.raw.earnings_forecast": ("业绩预告", lambda: sources.report_rows(symbol, sources.FORECASTS)),
            "income": ("财报实际归母净利", lambda: sources.report_rows(symbol, sources.INCOME, recent_only=True)),
            "earnings.closes": ("前复权日 K", lambda: _closes(
                repo, capset, symbol, "stock", end - timedelta(days=850), end, refresh,
            )),
        })
        if {"reports", "consensus", "events.raw.earnings_forecast"} <= missing:
            return _commit(store, symbol, "earnings", None, writes, warnings)
        result = analysis.earnings(
            inputs["reports"] or [], inputs["consensus"] or [], inputs["events.raw.earnings_forecast"] or [],
            inputs["income"] or [], inputs["earnings.closes"] or {}, today.isoformat(),
        )
        result["sources"] = ["东方财富披露、业绩预告及利润表", "同花顺全年 EPS 一致预期", "当前路由的前复权日 K"]
        return _commit(store, symbol, "earnings", result, writes, warnings, retain=missing)

    # Coalesce simultaneous initial loads and manual retries.
    return _WORK.run((store.path, symbol, "earnings"), fetch)


def events(repo, capset, symbol: str, kind: str) -> dict:
    store = ResearchStore(repo.store.data_dir)

    def fetch():
        today, end = _market_days()
        key, input_key = f"events.{kind}", f"events.raw.{kind}"
        inputs, writes, warnings, missing = _fetch_inputs(store, symbol, {
            input_key: ("东方财富事件明细", lambda: sources.report_rows(symbol, sources.EVENT_REPORTS[kind])),
        })
        if missing:
            return _commit(store, symbol, key, None, writes, warnings)
        past, upcoming, notes = analysis.collect_events(kind, inputs[input_key], today.isoformat())
        stock, benchmark = {}, {}
        if past:
            start = date.fromisoformat(past[0]["date"]) - timedelta(days=45)
            prices, price_writes, price_warnings, price_missing = _fetch_inputs(store, symbol, {
                f"{key}.stock": ("前复权日 K", lambda: _closes(repo, capset, symbol, "stock", start, end, False)),
                f"{key}.benchmark": ("沪深300日 K", lambda: _closes(repo, capset, BENCHMARK, "index", start, end, False)),
            })
            writes.extend(price_writes)
            warnings.extend(price_warnings)
            stock, benchmark = prices[f"{key}.stock"], prices[f"{key}.benchmark"]
            if price_missing:
                return _commit(store, symbol, key, None, writes, warnings)
        result = analysis.event_study(kind, past, upcoming, stock, benchmark)
        result.update(notes=notes, sources=["东方财富事件公告", "当前路由的个股前复权日 K、沪深300价格指数"])
        return _commit(store, symbol, key, result, writes, warnings)

    return _WORK.run((store.path, symbol, kind), fetch)
