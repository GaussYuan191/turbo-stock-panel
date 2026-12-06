"""Evaluate the seven trend dimensions using TSP's local adjusted daily data."""

from datetime import date, datetime, time, timedelta
from math import floor, isfinite
from statistics import fmean

import polars as pl

from app.services.daily_health import DailyIntegrityError

BENCHMARK = "000300.SH"
BAR_LIMIT = 150
WEIGHTS = (25, 20, 20, 15, 15, 10, 5)
TOTAL_WEIGHT = sum(WEIGHTS)
DAILY_COLUMNS = ["symbol", "date", "close", "ma5", "ma10", "ma20", "ma60", "turnover_rate", "macd_dea"]


def _positive(value) -> bool:
    return value is not None and isfinite(value) and value > 0


def relative_return(bars: list[dict], benchmark: dict[date, float]) -> float | None:
    if len(bars) < 21:
        return None
    first, last = bars[-21], bars[-1]
    index_start, index_end = benchmark.get(first["date"]), benchmark.get(last["date"])
    if _positive(index_start) and _positive(index_end):
        return last["close"] / first["close"] - index_end / index_start
    return None


def _score_detail(bars: list[dict], benchmark: dict[date, float]) -> tuple[int | None, int, bool | None, dict | None, dict | None]:
    if len(bars) < 20:
        return None, 0, None, None, None
    last = bars[-1]
    close = last["close"]
    ma5, ma10, ma20, ma60 = (last.get(key) for key in ("ma5", "ma10", "ma20", "ma60"))
    aligned_ma = None
    if all(map(_positive, (ma5, ma10, ma20))):
        aligned_ma = (int(close > ma5) + int(ma5 > ma10) + int(ma10 > ma20)) * 100 / 3
    above_ma60 = close > ma60 if len(bars) >= 60 and _positive(ma60) else None

    excess = relative_return(bars, benchmark)
    strength = min(100, max(0, (excess + 0.30) / 0.60 * 100)) if excess is not None else None

    window = [bar["close"] for bar in bars[-20:]]
    peak = window[0]
    drawdown = 0.0
    for price in window:
        peak = max(peak, price)
        drawdown = max(drawdown, 1 - price / peak)
    dd_score = max(0, 100 * (1 - drawdown / 0.20))

    turnover = [bar.get("turnover_rate") for bar in bars[-30:]]
    recent = list(filter(_positive, turnover[-10:]))
    prior = list(filter(_positive, turnover[:-10]))
    activity = None
    turnover_ratio = None
    if len(recent) >= 5 and len(prior) >= 10:
        turnover_ratio = fmean(recent) / fmean(prior)
        activity = max(0, min(turnover_ratio * 100, 150 - turnover_ratio * 50))

    dea = last.get("macd_dea")
    dea_ok = len(bars) >= 26 and dea is not None and isfinite(dea)
    ma20_ok = _positive(ma20)
    measures = (
        aligned_ma,
        100 * above_ma60 if above_ma60 is not None else None,
        strength,
        dd_score,
        activity,
        100 * (dea > 0) if dea_ok else None,
        100 * (close > ma20) if ma20_ok else None,
    )
    used = [(value, weight) for value, weight in zip(measures, WEIGHTS, strict=True) if value is not None]
    weight = sum(weight for _, weight in used)
    score = floor(sum(value * size for value, size in used) / weight + 0.5) if weight >= TOTAL_WEIGHT * 0.7 else None
    dimensions = {
        "ma_alignment": round(aligned_ma) if aligned_ma is not None else None,
        "above_ma60": 100 if above_ma60 else (0 if above_ma60 is False else None),
        "relative_strength": round(strength) if strength is not None else None,
        "drawdown_control": round(dd_score),
        "activity": round(activity) if activity is not None else None,
        "macd_momentum": 100 if (dea_ok and dea > 0) else (0 if dea_ok else None),
        "above_ma20": 100 if (ma20_ok and close > ma20) else (0 if ma20_ok else None),
    }
    metrics = {
        "close": close,
        "ma20": ma20 if ma20_ok else None,
        "ma60": ma60 if _positive(ma60) else None,
        "dist_ma20": (close / ma20 - 1) if ma20_ok and _positive(close) else None,
        "dist_ma60": (close / ma60 - 1) if _positive(ma60) and _positive(close) else None,
        "drawdown_20d": drawdown,
        "turnover_ratio": turnover_ratio,
    }
    return score, round(weight * 100 / TOTAL_WEIGHT), above_ma60, dimensions, metrics


def _score(bars: list[dict], benchmark: dict[date, float]) -> tuple[int | None, int, bool | None]:
    score, coverage, above_ma60, _, _ = _score_detail(bars, benchmark)
    return score, coverage, above_ma60


def _classify(score: int | None, above_ma60: bool | None, change_5: int | None) -> str:
    if score is None:
        return "insufficient"
    if above_ma60 is False or score < 45:
        return "broken"
    if change_5 is not None and change_5 <= -8:
        return "weakening"
    if score >= 70:
        return "strengthening" if change_5 is not None and change_5 >= 3 else "strong"
    return "stable"


def read_inputs(repo, symbols: list[str], now: datetime) -> tuple[dict[str, list[dict]], dict[date, float], set[str]]:
    if not symbols:
        return {}, {}, set()
    other_assets = repo.get_etf_symbol_set() | repo.get_index_symbol_set()
    stocks = [symbol for symbol in symbols if symbol not in other_assets]
    end = now.date() - timedelta(days=now.time() < time(15, 5))
    start = end - timedelta(days=280)
    frames = repo.get_daily_batch(stocks, start, end, columns=DAILY_COLUMNS) if stocks else pl.DataFrame()
    if frames.is_empty():
        return {}, {}, other_assets

    try:
        index = repo.get_index_daily(BENCHMARK, start, end, columns=["date", "close"])
    except DailyIntegrityError:
        index = pl.DataFrame()
    benchmark = {
        row["date"]: row["close"] for row in index.iter_rows(named=True)
        if row["date"] <= end and _positive(row["close"])
    }
    stock_bars = frames.filter(
        (pl.col("date") <= end) & pl.col("close").is_finite() & (pl.col("close") > 0),
    ).sort("date").partition_by("symbol", as_dict=True)
    bars_by_symbol = {key[0]: frame.tail(BAR_LIMIT).to_dicts() for key, frame in stock_bars.items()}
    return bars_by_symbol, benchmark, other_assets


def read_trends(repo, symbols: list[str], now: datetime) -> dict[str, dict]:
    grouped, benchmark, other_assets = read_inputs(repo, symbols, now)
    return {symbol: _trend(grouped.get(symbol, []), benchmark, supported=symbol not in other_assets) for symbol in symbols}


def workbench_trend(bars: list[dict], benchmark: dict[date, float], *, supported: bool) -> dict:
    item = _trend(bars, benchmark, supported=supported)
    previous, _, _ = _score(bars[:-20], benchmark)
    score = item["score"]
    _, _, _, dimensions, metrics = _score_detail(bars, benchmark)
    history = []
    for index in range(max(0, len(bars) - 30), len(bars)):
        point, _, _ = _score(bars[: index + 1], benchmark)
        history.append({"date": bars[index]["date"].isoformat(), "score": point})
    return {
        **item,
        "delta_20d": score - previous if score is not None and previous is not None else None,
        "excess_20d": relative_return(bars, benchmark),
        "history": history,
        "dimensions": dimensions,
        "metrics": metrics,
    }


def _trend(bars: list[dict], benchmark: dict[date, float], *, supported: bool) -> dict:
    score, coverage, above_ma60 = _score(bars, benchmark)
    previous, _, _ = _score(bars[:-5], benchmark)
    delta = score - previous if score is not None and previous is not None else None
    return {
        "state": _classify(score, above_ma60, delta) if supported else "unsupported",
        "score": score,
        "score_date": bars[-1]["date"].isoformat() if bars else None,
        "bars": len(bars),
        "coverage_pct": coverage,
        "delta_5d": delta,
    }
