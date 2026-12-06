"""First broken streak and its next three market sessions."""

from datetime import date, datetime, time, timedelta
from math import isfinite

import polars as pl

from app.services.daily_health import DailyIntegrityError
from app.services.rps_rotation import _load_concept_map_df
from app.services.shared_work import SharedWork

_WORK = SharedWork("research.first_yin", max_entries=16, wait_timeout_s=20)
_COLUMNS = ["symbol", "date", "open", "close", "high", "low", "turnover_rate", "consecutive_limit_ups"]
_VISIBLE_AFTER_DIVERGENCE = 4


def _finite_price(value) -> bool:
    return value is not None and isfinite(value) and value > 0


def first_yin_event(peak: dict, sessions: list[date], bars: dict[date, dict]) -> dict | None:
    if not sessions:
        return None
    first_day, *followup = sessions
    first = bars.get(first_day)
    if first and (first.get("consecutive_limit_ups") or 0) > 0:
        return None
    high = first.get("high") if first else None
    low = first.get("low") if first else None
    days = followup[:3]
    state, reason, result_day = "divergence", "首次结束连板", None
    if not first or first.get("consecutive_limit_ups") is None or not all(map(_finite_price, (high, low))) or high < low:
        state, reason = "insufficient", "分歧日板态或高低点缺失"
    else:
        for after in days:
            close = bars.get(after, {}).get("close")
            if not _finite_price(close):
                state, reason = "insufficient", "修复窗口中缺少收盘事实"
                break
            if close < low:
                state, reason, result_day = "failed", "收盘跌破分歧日低点", after
                break
            if close > high:
                state, reason, result_day = "confirmed", "收盘站上分歧日高点", after
                break
            state, reason = "waiting", "收盘仍在分歧区间"
        if state == "waiting" and len(days) == 3:
            state, reason, result_day = "failed", "三个交易日修复窗口结束", days[-1]
    previous_turnover = peak.get("turnover_rate")
    turnover = first.get("turnover_rate") if first else None
    turnover_ratio = (
        turnover / previous_turnover
        if turnover is not None and isfinite(turnover) and _finite_price(previous_turnover)
        else None
    )
    current = bars.get(sessions[-1], {}).get("close")
    first_close = first.get("close") if first else None
    first_open = first.get("open") if first else None
    peak_close = peak.get("close") if _finite_price(peak.get("close")) else None
    divergence_change = (
        first_close / peak_close - 1
        if _finite_price(first_close) and _finite_price(peak_close)
        else None
    )
    amplitude = (
        (high - low) / peak_close
        if _finite_price(high) and _finite_price(low) and _finite_price(peak_close) and high >= low
        else None
    )
    dist_to_confirm = (
        (high - current) / current
        if _finite_price(high) and _finite_price(current)
        else None
    )
    dist_to_failure = (
        (current - low) / current
        if _finite_price(low) and _finite_price(current)
        else None
    )
    if turnover_ratio is None:
        volume_pattern = None
    elif turnover_ratio < 0.85:
        volume_pattern = "shrink"
    elif turnover_ratio <= 1.5:
        volume_pattern = "moderate"
    elif turnover_ratio <= 2.3:
        volume_pattern = "surge"
    else:
        volume_pattern = "extreme"

    daily_closes: list[dict] = []
    if _finite_price(peak_close):
        daily_closes.append({
            "date": peak["date"].isoformat(),
            "close": peak_close,
            "high": peak.get("high") if _finite_price(peak.get("high")) else None,
            "low": peak.get("low") if _finite_price(peak.get("low")) else None,
        })
    for session_day in [first_day, *days]:
        bar = bars.get(session_day) or {}
        bar_close = bar.get("close")
        if _finite_price(bar_close):
            daily_closes.append({
                "date": session_day.isoformat(),
                "close": bar_close,
                "high": bar.get("high") if _finite_price(bar.get("high")) else None,
                "low": bar.get("low") if _finite_price(bar.get("low")) else None,
            })

    return {
        "peak_date": peak["date"].isoformat(), "peak_boards": peak["consecutive_limit_ups"],
        "peak_close": peak_close,
        "divergence_date": first_day.isoformat(), "confirm_line": high, "failure_line": low,
        "divergence_close": first_close,
        "divergence_change": divergence_change,
        "amplitude": amplitude,
        "yin": first_close < first_open if _finite_price(first_close) and _finite_price(first_open) else None,
        "state": state, "reason": reason, "result_date": result_day.isoformat() if result_day else None,
        "sessions": len(days), "latest_close": current,
        "dist_to_confirm": dist_to_confirm,
        "dist_to_failure": dist_to_failure,
        "repair": (current - low) / (high - low)
        if _finite_price(current) and _finite_price(high) and _finite_price(low) and high > low else None,
        "turnover": turnover / 100 if turnover is not None and isfinite(turnover) else None,
        "turnover_ratio": turnover_ratio,
        "volume_pattern": volume_pattern,
        "daily_closes": daily_closes,
    }


def first_yin_snapshot(repo, requested: date | None, now: datetime) -> dict:
    today = now.date()
    last_local = repo.latest_enriched_date()
    closed_limit = today if now.time() >= time(15, 1) else today - timedelta(days=1)
    day = requested or min(last_local or closed_limit, closed_limit)
    if day > closed_limit:
        return {"date": day.isoformat(), "trading_dates": [], "items": [], "status": "waiting_close"}
    return _WORK.run(
        (repo.store.data_dir, day, requested is not None),
        lambda: _read_first_yin(repo, day, exact=requested is not None),
        ttl_s=30,
    )


def _read_first_yin(repo, day: date, *, exact: bool) -> dict:
    start = day - timedelta(days=40)
    try:
        frame = repo.get_persisted_enriched_range(start, day, columns=_COLUMNS)
    except DailyIntegrityError:
        frame = None
    if frame is None or frame.is_empty() or not set(_COLUMNS[:6]) <= set(frame.columns) or "consecutive_limit_ups" not in frame.columns:
        return {"date": day.isoformat(), "trading_dates": [], "items": [], "status": "daily_missing"}
    available = frame["date"].unique().sort().to_list()
    if not exact:
        day = available[-1]
    dates = available[-16:]
    if day not in available:
        return {"date": day.isoformat(), "trading_dates": [item.isoformat() for item in dates], "items": [], "status": "daily_missing"}
    try:
        benchmark = repo.get_index_daily("000300.SH", start, day, columns=["date"])
        if not benchmark.is_empty():
            dates = sorted(set(available).union(item for item in benchmark["date"] if item <= day))[-16:]
    except DailyIntegrityError:
        pass
    index = {item: position for position, item in enumerate(dates)}
    potential_peaks = dates[-(_VISIBLE_AFTER_DIVERGENCE + 2):-1]
    peaks = frame.filter(pl.col("date").is_in(potential_peaks) & (pl.col("consecutive_limit_ups") >= 3))
    symbols = peaks["symbol"].unique().to_list()
    selected = frame.filter(pl.col("symbol").is_in(symbols) & pl.col("date").is_in(dates))
    names = repo.get_name_map(symbols)
    concepts, _ = _load_concept_map_df(repo)
    themes = {
        row["_sym_up"]: sorted(row["concept"])
        for row in concepts.filter(pl.col("_sym_up").is_in([s.split(".")[0] for s in symbols]))
        .group_by("_sym_up").agg(pl.col("concept").unique()).to_dicts()
    }
    items = []
    for key, group in selected.partition_by("symbol", as_dict=True).items():
        symbol = key[0]
        bars = {row["date"]: row for row in group.iter_rows(named=True)}
        for peak_date in reversed(potential_peaks):
            peak = bars.get(peak_date)
            if not peak or (peak.get("consecutive_limit_ups") or 0) < 3:
                continue
            event = first_yin_event(peak, dates[index[peak_date] + 1:], bars)
            if event:
                items.append({
                    "symbol": symbol, "name": names.get(symbol), "themes": themes.get(symbol.split(".")[0], []), **event,
                })
            break
    items.sort(key=lambda event: (event["divergence_date"], event["peak_boards"], event["symbol"]), reverse=True)
    return {"date": day.isoformat(), "trading_dates": [item.isoformat() for item in dates], "items": items, "status": "ok"}
