"""Read-only OHLCV chart periods on top of the existing market-data routes."""
from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from typing import Literal

import polars as pl

from app.data_providers.base import ProviderRequestError
from app.indicators.pipeline import _apply_adj_factor, compute_indicators
from app.market_time import CN_TZ, cn_today
from app.services import daily_bootstrap, kline_sync
from app.services.shared_work import SharedWork, WorkBusyError

logger = logging.getLogger(__name__)

Period = Literal["week", "month", "year", "5m", "30m"]
PERIOD_YEARS = {"week": 4, "month": 10, "year": 36}
MINUTE_LOOKBACK = 41
PRICES = ("open", "high", "low", "close")
CHART_FIELDS = {
    "ma5", "ma10", "ma20", "ma60", "macd_dif", "macd_dea", "macd_hist",
    "rsi_6", "rsi_14", "rsi_24", "kdj_k", "kdj_d", "kdj_j", "boll_upper", "boll_lower",
}
_work = SharedWork("kline.period", max_pending=16, max_entries=96,
                   max_bytes=20 * 1024 * 1024, size_of=lambda frame: frame.estimated_size())


def _ohlcv(frame: pl.DataFrame) -> list[pl.Expr]:
    return [
        pl.col("open").first(), pl.col("high").max(), pl.col("low").min(), pl.col("close").last(),
        *[pl.when(pl.col(col).null_count() == 0).then(pl.col(col).sum()).alias(col)
          for col in ("volume", "amount") if col in frame.columns],
    ]


def calendar_bars(frame: pl.DataFrame, period: str) -> pl.DataFrame:
    if frame.is_empty() or period == "day":
        return frame
    key = {"week": "%G-%V", "month": "%Y-%m", "year": "%Y"}[period]
    return frame.sort("date").group_by(
        "symbol", pl.col("date").dt.strftime(key).alias("_period"), maintain_order=True,
    ).agg(pl.col("date").last(), *_ohlcv(frame)).drop("_period")


def _valid_bars(frame: pl.DataFrame) -> pl.DataFrame:
    if frame.is_empty() or not set(PRICES).issubset(frame.columns):
        return pl.DataFrame()
    return frame.filter(
        pl.all_horizontal(pl.col(*PRICES).is_finite() & (pl.col(*PRICES) > 0))
        & (pl.col("high") >= pl.max_horizontal("open", "close"))
        & (pl.col("low") <= pl.min_horizontal("open", "close")),
    )


def minute_bars(frame: pl.DataFrame, interval: int) -> pl.DataFrame:
    frame = _valid_bars(frame)
    if frame.is_empty():
        return frame
    clock = pl.col("datetime").dt.hour().cast(pl.Int16) * 60 + pl.col("datetime").dt.minute()
    morning = clock.is_between(9 * 60 + 30, 11 * 60 + 30)
    afternoon = clock.is_between(13 * 60, 15 * 60)
    session_start = pl.when(morning).then(9 * 60 + 30).otherwise(13 * 60)
    elapsed = (clock - session_start).clip(lower_bound=1)
    end = session_start + ((elapsed + interval - 1) // interval) * interval
    return frame.filter(morning | afternoon).sort("datetime").group_by(
        "symbol", (pl.col("datetime").dt.truncate("1d") + pl.duration(minutes=end)).alias("_bar_end"),
        maintain_order=True,
    ).agg(*_ohlcv(frame)).rename({"_bar_end": "datetime"})


def history_bounds(period: Period, start: date | None, end: date | None) -> tuple[date, date]:
    end = min(end or cn_today(), cn_today())
    if period in PERIOD_YEARS:
        earliest = date(max(1990, end.year - PERIOD_YEARS[period]), 1, 1)
    else:
        earliest = end - timedelta(days=MINUTE_LOOKBACK)
    return max(start, earliest) if start is not None else earliest, end


def read_routed_daily_window(capset, symbol, asset, start, end, refresh):
    source = kline_sync.preferences.data_source_stamp()
    key = ("daily", source, capset, symbol, asset, start, end)

    def fetch():
        chunks = list(kline_sync.iter_daily_frames(
            [symbol], capset, asset_type=asset, start_time=datetime.combine(start, time.min, CN_TZ),
            end_time=datetime.combine(end, time.max, CN_TZ),
        ))
        if not chunks:
            return pl.DataFrame()
        raw = _valid_bars(kline_sync._normalize_daily(pl.concat(chunks, how="diagonal_relaxed"), symbol))
        if raw.is_empty():
            return raw
        raw = raw.filter((pl.col("symbol") == symbol) & pl.col("date").is_between(start, end))
        raw = raw.unique(subset=["date"], keep="last").sort("date")
        if asset != "index" and not raw.is_empty():
            factors = kline_sync.fetch_adj_factor_single(symbol, asset_type=asset, capset=capset, strict=True)
            raw = _apply_adj_factor(raw, factors)
        if source != kline_sync.preferences.data_source_stamp():
            raise WorkBusyError("日K数据源已变化，请重新加载")
        return raw

    return _work.run(key, fetch, ttl_s=0 if refresh else 90)


def _minute_window(capset, symbol, asset, start, end, refresh):
    source = kline_sync.minute_source_stamp()
    key = ("minute", source, capset, symbol, asset, start, end)

    def fetch():
        first = datetime.combine(start, time.min, CN_TZ)
        last = datetime.combine(end, time.max, CN_TZ)
        for frequency in ("5m", "1m"):
            try:
                frame = kline_sync.fetch_minute_window(
                    symbol, first, last, asset, capset=capset, raw_basis=True, freq=frequency,
                )
            except ProviderRequestError:
                if frequency == "1m":
                    raise
                continue
            if not frame.is_empty():
                frame = frame.filter((pl.col("symbol") == symbol) & pl.col("datetime").dt.date().is_between(start, end))
                if not frame.is_empty():
                    break
        else:
            frame = pl.DataFrame()
        if source != kline_sync.minute_source_stamp():
            raise WorkBusyError("分钟数据源已变化，请重新加载")
        return frame

    return _work.run(key, fetch, ttl_s=0 if refresh else 20)


def _project_minutes(frame: pl.DataFrame, daily: pl.DataFrame) -> pl.DataFrame:
    # Local enriched closes provide the same price basis as the existing historical分时 chart.
    if frame.is_empty() or not {"date", "close", "raw_close"}.issubset(daily.columns):
        return frame
    ratios = daily.filter(pl.col("raw_close").is_finite() & (pl.col("raw_close") > 0))
    ratios = ratios.select("date", (pl.col("close") / pl.col("raw_close")).alias("_ratio"))
    return frame.with_columns(pl.col("datetime").dt.date().alias("_date")).join(
        ratios, left_on="_date", right_on="date", how="left",
    ).with_columns(pl.col(*PRICES) * pl.col("_ratio").fill_null(1)).drop("_date", "_ratio")


def _minutes(repo, capset, symbol, asset, start, end, refresh):
    local = (repo.get_minute_range([symbol], start, end, asset_type=asset)
             if asset != "index" else pl.DataFrame())
    local = minute_bars(local, 5)
    failed = False
    try:
        remote = _minute_window(capset, symbol, asset, start, end, refresh)
    except (ProviderRequestError, WorkBusyError) as exc:
        logger.warning("分钟周期取数失败 (%s): %s", symbol, exc)
        remote = pl.DataFrame()
        failed = True
        # 免费公开源的分钟端点只保留近期窗口 (腾讯 320 根 / 新浪 1023 根):
        # 长窗口失败时用最近 20 天再取一次 (新浪 5m 约覆盖 21 天),
        # 让图表显示可得区间并标记 partial, 而不是整块 502。
        # 写盘路径 (sync) 不走这里, 不受影响。
        recent = max(start, end - timedelta(days=20))
        if recent > start:
            try:
                remote = _minute_window(capset, symbol, asset, recent, end, refresh)
            except (ProviderRequestError, WorkBusyError):
                remote = pl.DataFrame()
    if asset != "index":
        daily = repo.get_daily_asset(asset, symbol, start, end, columns=["date", "close", "raw_close"])
        if remote.is_empty() and local.is_empty() and not daily.is_empty():
            # The chart archive can serve an older stock/ETF date beyond the live provider's window.
            days = daily["date"].tail(3).to_list()
            archived = [kline_sync.fetch_archived_chart_minute(symbol, day, refresh=refresh) for day in days]
            remote = pl.concat([frame for frame in archived if not frame.is_empty()] or [pl.DataFrame()])
        remote = _project_minutes(remote, daily)
    remote = minute_bars(remote, 5)
    if remote.is_empty() and local.is_empty() and failed:
        raise ProviderRequestError("分钟周期取数失败")
    samples = [frame for frame in (remote, local) if not frame.is_empty()]
    if not samples:
        return pl.DataFrame(), False
    combined = pl.concat(samples, how="diagonal_relaxed").unique(subset=["datetime"], keep="first").sort("datetime")
    return combined, failed


def read_period(repo, capset, symbol: str, period: Period, start: date, end: date, *,
                refresh: bool = False, local_only: bool = False,
                prepared_minutes: list[pl.DataFrame] | None = None) -> dict:
    asset = repo.resolve_asset_type(symbol)
    result = {"symbol": symbol, "asset_type": asset, "period": period, "rows": []}
    if start > end:
        return result
    if period in PERIOD_YEARS:
        partial = False
        local = _valid_bars(repo.get_daily_asset(asset, symbol, start, end, refresh_latest=False)
                            if local_only else repo.get_daily_asset(asset, symbol, start, end))
        frame = local
        if not local_only and daily_bootstrap.missing_windows(repo, symbol, asset, local, start, end):
            try:
                frame = daily_bootstrap.ensure_history(
                    repo, capset, symbol, asset, start, end, refresh=refresh, missing_only=True,
                )
            except (ProviderRequestError, kline_sync.DailySourceUnavailableError, WorkBusyError) as exc:
                if local.is_empty():
                    raise ProviderRequestError("日历周期取数失败") from exc
                logger.warning("日历周期取数失败 (%s): %s", symbol, exc)
                partial = True
        frame = calendar_bars(frame, period)
    else:
        if prepared_minutes is None:
            frame, partial = _minutes(repo, capset, symbol, asset, start, end, refresh)
        else:
            frame = (pl.concat([minute_bars(day, 5) for day in prepared_minutes], how="diagonal_relaxed")
                     if prepared_minutes else pl.DataFrame())
            partial = False
        if not frame.is_empty():
            if period == "30m":
                frame = minute_bars(frame, 30)
            frame = frame.rename({"datetime": "date"})
    if frame.is_empty():
        return result
    if "volume" not in frame.columns:
        frame = frame.with_columns(pl.lit(None, dtype=pl.Float64).alias("volume"))
    frame = compute_indicators(frame.sort("date"), CHART_FIELDS, assume_sorted=True).tail(1500)
    cols = [col for col in ("volume", "amount", *sorted(CHART_FIELDS)) if col in frame.columns]
    frame = frame.select("date", *PRICES, *cols).with_columns(
        pl.when(pl.col(col).is_finite()).then(pl.col(col)).otherwise(None).alias(col) for col in cols
    )
    return {**result, "rows": frame.to_dicts(), "partial": partial}
