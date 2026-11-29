"""Compute dashboard statistics from completed public market observations."""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, time, timedelta
from statistics import mean

import polars as pl

from app.data_providers import custom
from app.indicators.pipeline import compute_indicators
from app.market_time import cn_now
from app.services.index_const import MAJOR_INDEX_NAMES as MAJOR
from app.services.periodic_klines import CHART_FIELDS, calendar_bars
from app.services.shared_work import SharedWork

from . import sources

logger = logging.getLogger(__name__)
_WORK = SharedWork("market_context", max_entries=120, size_of=lambda value: value.estimated_size()
                   if isinstance(value, pl.DataFrame) else 60_000)
_POOL = ThreadPoolExecutor(max_workers=10, thread_name_prefix="market-context")
INSTRUMENTS = {
    **MAJOR, "000698.SH": "科创100", "000680.SH": "科创综指", "000016.SH": "上证50",
    "399303.SZ": "国证2000", "000985.SH": "中证全指", "399106.SZ": "深证综指",
    "399975.SZ": "证券公司", "513180.SH": "恒生科技ETF",
}
def _end(as_of: date | None) -> date:
    now = cn_now()
    completed = now.date() if now.time() >= time(15, 10) else now.date() - timedelta(days=1)
    return min(completed, as_of) if as_of else completed


def _daily(symbol: str, end: date, long: bool = False) -> pl.DataFrame:
    def fetch():
        start = None if long else end - timedelta(days=430)
        provider = custom.get_provider("public_cn")
        frame = provider.get_daily([symbol], start, end, asset_type="etf" if symbol == "513180.SH" else "index")
        if frame.is_empty():
            return frame
        return frame.filter(pl.col("date") <= end).sort("date")

    return _WORK.run(("daily", symbol, end, long), fetch, ttl_s=300)


def _collect(tasks: dict) -> tuple[dict, list[str]]:
    futures = {key: _POOL.submit(task) for key, task in tasks.items()}
    values, unavailable = {}, []
    for key, future in futures.items():
        try:
            values[key] = future.result()
        except Exception as exc:  # noqa: BLE001 — independent reports can be unavailable
            logger.warning("Market dashboard source %s failed: %s", key, exc)
            unavailable.append(key)
    return values, unavailable


def _relative(last: float, base: float | None) -> float | None:
    return (last / base - 1) * 100 if base and base > 0 else None


def _average(values: list[float], n: int) -> float | None:
    return mean(values[-n:]) if len(values) >= n else None


def _index_row(code: str, name: str, frame: pl.DataFrame) -> dict:
    row = {"code": code, "name": name}
    if frame.is_empty():
        return row
    days = frame["date"].to_list()
    closes = frame["close"].to_list()
    last = closes[-1]
    year_begin = date(days[-1].year, 1, 1)
    last_year = next((value for day, value in zip(reversed(days), reversed(closes), strict=True)
                      if day < year_begin), None)
    return {
        **row, "date": days[-1], "value": last,
        "returns": {n: _relative(last, closes[-n - 1]) if len(closes) > n else None for n in (1, 5, 20, 60, 250)},
        "ytd": _relative(last, last_year),
        "from_high": _relative(last, max(closes[-250:])) if len(closes) >= 250 else None,
        "ma": {n: (last > avg) - (last < avg) if (avg := _average(closes, n)) is not None else None
               for n in (20, 60, 250)},
    }


def indices(as_of: date | None) -> dict:
    end = _end(as_of)

    def fetch():
        tasks = {code: (lambda code=code: _daily(code, end)) for code in MAJOR}
        if as_of is None:
            tasks |= {"tencent": lambda: sources.global_quotes(True), "sina": lambda: sources.global_quotes(False)}
        values, errors = _collect(tasks)
        rows = [_index_row(code, name, values.get(code, pl.DataFrame())) for code, name in MAJOR.items()]
        return {"indices": rows, "global": values.get("tencent", []) + values.get("sina", []),
                "fetched_at": cn_now().isoformat(), "errors": errors}

    return _WORK.run(("indices", end, as_of is None), fetch, ttl_s=90)


def _turnover(sh: pl.DataFrame, sz: pl.DataFrame) -> dict:
    if sh.is_empty() or sz.is_empty():
        return {"rows": []}
    aligned = sh.select("date", "amount").join(
        sz.select("date", "amount"), on="date"
    ).sort("date").with_columns((pl.col("amount") + pl.col("amount_right")).alias("value"))
    rows = aligned.select("date", "value").drop_nulls().tail(60).to_dicts()
    amounts = [row["value"] for row in rows]
    return {"rows": rows, "ma20": _average(amounts, 20), "ma60": _average(amounts, 60)}


def _margin(rows: list[dict]) -> dict:
    if not rows:
        return {"rows": []}
    last = rows[-1]
    buys = [row["buy"] for row in rows[-5:]]
    return {
        "rows": [{"date": row["date"], "value": row["value"]} for row in rows],
        "change5": last["value"] - rows[-6]["value"] if len(rows) > 5 else None,
        "change20": last["value"] - rows[-21]["value"] if len(rows) > 20 else None,
        "buy5": sum(buys) if len(buys) == 5 and None not in buys else None,
        "ratio": last["ratio"],
    }


def _valuation(valuations: list[dict], yields: dict[date, float]) -> dict:
    latest = valuations[0] if valuations else {}
    bond_day = max(yields, default=None)
    # Keep the latest observations visible; compare only same-day observations.
    same_day_yield = yields.get(latest.get("date"))
    if same_day_yield is None:
        return {**latest, "bond": yields.get(bond_day), "bond_date": bond_day}
    earnings = 100 / latest["pe"] if latest["pe"] > 0 else None
    return {**latest, "bond": yields[bond_day], "bond_date": bond_day,
            "spread_date": latest["date"], "dividend_spread": latest["dividend"] - same_day_yield,
            "earnings_spread": earnings - same_day_yield if earnings is not None else None}


def trends(as_of: date | None) -> dict:
    end = _end(as_of)

    def fetch():
        tasks = {code: (lambda code=code: _daily(code, end)) for code in MAJOR}
        tasks |= {"399106.SZ": lambda: _daily("399106.SZ", end), "margin": lambda: sources.margin(end),
                  "valuation": lambda: sources.csi_valuation(end), "bond": lambda: sources.bond_yields(end)}
        values, errors = _collect(tasks)
        return {
            "indices": [_index_row(code, name, values.get(code, pl.DataFrame())) for code, name in MAJOR.items()],
            "turnover": _turnover(values.get("000001.SH", pl.DataFrame()), values.get("399106.SZ", pl.DataFrame())),
            "margin": _margin(values.get("margin", [])),
            "valuation": _valuation(values.get("valuation", []), values.get("bond", {})),
            "errors": errors,
        }

    return _WORK.run(("trends", end), fetch, ttl_s=300)


def flows(as_of: date | None) -> dict:
    end = _end(as_of)

    def fetch():
        index, index_errors = _collect({"business_date": lambda: _daily("000001.SH", end)})
        sh = index.get("business_date", pl.DataFrame())
        business_day = sh["date"][-1] if not sh.is_empty() else None
        tasks = {}
        if business_day is not None:
            tasks.update(dragon_in=lambda: sources.dragon(business_day, -1),
                         dragon_out=lambda: sources.dragon(business_day, 1))
        if as_of is None:
            tasks.update(industry_in=lambda: sources.industry(1), industry_out=lambda: sources.industry(-1))
        values, errors = _collect(tasks)
        return {"date": business_day, "errors": index_errors + errors, **values}

    return _WORK.run(("flows", end, as_of is None), fetch, ttl_s=120)


def technical(symbol: str, period: str, as_of: date | None) -> dict:
    end = _end(as_of)

    def fetch():
        frame = _daily(symbol, end, long=True)
        if frame.is_empty():
            return {"rows": []}
        bars = compute_indicators(calendar_bars(frame, period), CHART_FIELDS, assume_sorted=True).tail(1500)
        bars = bars.select("date", "open", "high", "low", "close", "volume", "amount", *sorted(CHART_FIELDS))
        bars = bars.with_columns(
            pl.when(pl.col(name).is_finite()).then(pl.col(name)).otherwise(None).alias(name)
            for name in bars.columns if name != "date"
        )
        return {"rows": bars.to_dicts(), "source": "东方财富公开 K 线"}

    return _WORK.run(("technical", symbol, period, end), fetch, ttl_s=300)
