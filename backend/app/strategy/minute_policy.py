"""Deployment-specific confirmation boundaries. Keep user strategy source intact."""
from datetime import datetime, time

import polars as pl

CONFIRMATIONS = {"custom_30m_reversal_scanner": time(14, 30)}


def signal_window(sid, bars, day, review=False):
    if sid not in CONFIRMATIONS or bars.is_empty():
        return bars
    at = datetime.combine(day, time(15) if review else CONFIRMATIONS[sid])
    ts = pl.col("datetime")
    eligible = bars.filter(ts == at)["symbol"].unique()
    return bars.filter((ts <= at) & pl.col("symbol").is_in(eligible.implode()))


def supplement(ctx, end, symbols, capabilities, now):
    """仅补已具备本地历史的规则标的，不写入行情库。"""
    from dataclasses import replace

    from app.services import kline_sync
    from app.services.screener import ScreenerService, latest_minute_bar

    bars = ctx.minute_30m_history
    if bars is None or bars.is_empty():
        return ctx
    day = ctx.as_of
    at = datetime.combine(day, end)
    past = bars.filter(pl.col("datetime").dt.date() < day)
    confirmed = bars.filter(pl.col("datetime") == at)
    missing = (set(past["symbol"]) & set(symbols)) - set(confirmed["symbol"])
    if not missing:
        return ctx
    capacity = int(kline_sync.intraday_monitor_support(capabilities)["max_symbols"])
    if not capacity:
        return ctx
    live = kline_sync.fetch_intraday_monitor_batch(sorted(missing)[:capacity], capabilities, now=now, raw_basis=True)
    if live.is_empty():
        return ctx
    complete = ScreenerService._aggregate_1m_to_30m(live, complete_only=True)
    complete = complete.filter((pl.col("datetime").dt.date() == day) & (pl.col("datetime") <= at))
    if complete.is_empty():
        return ctx
    merged = (pl.concat([bars, complete], how="diagonal_relaxed")
              .unique(["symbol", "datetime"], keep="last").sort("symbol", "datetime"))
    stamp = latest_minute_bar(merged, now.replace(tzinfo=None))
    return replace(ctx, minute_30m_history=merged, minute_data_at={**ctx.minute_data_at, "30m": stamp})
