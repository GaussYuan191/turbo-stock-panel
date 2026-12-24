"""Compute dashboard statistics from completed public market observations."""

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from statistics import mean
from time import monotonic, sleep

import httpx
import polars as pl

from app.data_providers import custom
from app.data_providers.base import ProviderRequestError
from app.indicators.pipeline import compute_indicators
from app.market_time import CN_TZ, cn_now
from app.services.index_const import MAJOR_INDEX_NAMES as MAJOR
from app.services.periodic_klines import CHART_FIELDS, calendar_bars
from app.services.shared_work import SharedWork

from . import sources

logger = logging.getLogger(__name__)
_WORK = SharedWork("market_context", max_entries=120, size_of=lambda value: value.estimated_size()
                   if isinstance(value, pl.DataFrame) else 60_000)
_POOL = ThreadPoolExecutor(max_workers=10, thread_name_prefix="market-context")
_INDICES_SWR_LOCK = threading.Lock()
_INDICES_SWR_CACHE: dict[tuple, tuple[float, dict]] = {}
_INDICES_SWR_REFRESHING: set[tuple] = set()
_INDICES_FRESH_S = 90.0
_INDICES_STALE_S = 600.0
INSTRUMENTS = {
    **MAJOR, "000698.SH": "科创100", "000680.SH": "科创综指", "000016.SH": "上证50",
    "399303.SZ": "国证2000", "000985.SH": "中证全指", "399106.SZ": "深证综指",
    "399975.SZ": "证券公司", "513180.SH": "恒生科技ETF",
}
def _end(as_of: date | None, now: datetime | None = None) -> date:
    now = now or cn_now()
    completed = now.date() if now.time() >= time(15, 10) else now.date() - timedelta(days=1)
    return min(completed, as_of) if as_of else completed


def _daily(symbol: str, end: date, long: bool = False, *, refresh: bool = False) -> pl.DataFrame:
    def fetch():
        start = None if long else end - timedelta(days=430)
        provider = custom.get_provider("public_cn")
        frame = provider.get_daily([symbol], start, end, asset_type="etf" if symbol == "513180.SH" else "index")
        if frame.is_empty():
            return frame
        return frame.filter(pl.col("date") <= end).sort("date")

    return _WORK.run(("daily", symbol, end, long), fetch, ttl_s=300, refresh=refresh)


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


def _index_row(code: str, name: str, frame: pl.DataFrame, quote: dict | None = None) -> dict:
    row = {"code": code, "name": name}
    days = frame["date"].to_list() if not frame.is_empty() else []
    closes = frame["close"].to_list() if days else []
    if quote and (not days or days[-1] < quote["time"].date()):
        days.append(quote["time"].date())
        closes.append(quote["last_price"])
        row["quote_time"] = quote["time"]
    if not days:
        return row
    last = closes[-1]
    year_begin = date(days[-1].year, 1, 1)
    last_year = next((value for day, value in zip(reversed(days), reversed(closes), strict=True)
                      if day < year_begin), None)
    returns = {n: _relative(last, closes[-n - 1]) if len(closes) > n else None for n in (1, 5, 20, 60, 250)}
    if "quote_time" in row:
        returns[1] = _relative(last, quote["prev_close"])
    return {
        **row, "date": days[-1], "value": last,
        "returns": returns,
        "ytd": _relative(last, last_year),
        "from_high": _relative(last, max(closes[-250:])) if len(closes) >= 250 else None,
        "ma": {n: (last > avg) - (last < avg) if (avg := _average(closes, n)) is not None else None
               for n in (20, 60, 250)},
    }


def _index_quotes(day: date) -> dict:
    quotes = custom.get_provider("public_cn").get_realtime_indices(list(MAJOR))
    if quotes is None:
        raise ProviderRequestError("公开指数快照暂不可用")
    current = {}
    for quote in quotes:
        stamp = quote.get("timestamp")
        price = sources.number(quote.get("last_price"))
        if not stamp or price is None or price <= 0:
            continue
        observed = datetime.fromtimestamp(stamp / 1000, tz=CN_TZ)
        if observed.date() == day and observed.time() >= time(9, 30):
            current[quote["symbol"]] = {
                "time": observed, "last_price": price, "prev_close": sources.number(quote.get("prev_close")),
            }
    return current


def indices(as_of: date | None, *, refresh: bool = False) -> dict:
    now = cn_now()
    today = now.date()
    latest = as_of is None or as_of == today
    with_snapshots = latest and today.weekday() < 5 and now.time() >= time(9, 30)
    end = _end(as_of, now)

    def fetch():
        tasks = {code: (lambda code=code: _daily(code, end, refresh=refresh)) for code in MAJOR}
        if with_snapshots:
            tasks["quotes"] = lambda: _index_quotes(today)
        if latest:
            tasks |= {"tencent": lambda: sources.global_quotes(True), "sina": lambda: sources.global_quotes(False)}
        values, errors = _collect(tasks)
        quotes = values.get("quotes", {})
        rows = [_index_row(code, name, values.get(code, pl.DataFrame()), quotes.get(code))
                for code, name in MAJOR.items()]
        global_rows = values.get("tencent", []) + values.get("sina", [])
        if errors and not any("value" in row for row in rows) and not any(row["value"] for row in global_rows):
            raise ProviderRequestError("公开行情暂不可用")
        return {"indices": rows, "global": global_rows, "latest": latest,
                "fetched_at": cn_now().isoformat(), "errors": errors}

    key = ("indices", as_of or today, end, latest, with_snapshots)
    if not refresh:
        now_mono = monotonic()
        with _INDICES_SWR_LOCK:
            cached = _INDICES_SWR_CACHE.get(key)
            if cached is not None:
                age = now_mono - cached[0]
                if age < _INDICES_FRESH_S:
                    return cached[1]
                if age < _INDICES_STALE_S:
                    if key not in _INDICES_SWR_REFRESHING:
                        _INDICES_SWR_REFRESHING.add(key)

                        def _bg_refresh() -> None:
                            try:
                                fresh = _WORK.run(key, fetch, ttl_s=90, refresh=True)
                                with _INDICES_SWR_LOCK:
                                    _INDICES_SWR_CACHE[key] = (monotonic(), fresh)
                            except Exception:  # noqa: BLE001
                                logger.debug("market_context indices SWR refresh failed", exc_info=True)
                            finally:
                                with _INDICES_SWR_LOCK:
                                    _INDICES_SWR_REFRESHING.discard(key)

                        threading.Thread(target=_bg_refresh, name="market-context-swr", daemon=True).start()
                    return cached[1]

    result = _WORK.run(key, fetch, ttl_s=90, refresh=refresh)
    with _INDICES_SWR_LOCK:
        _INDICES_SWR_CACHE[key] = (monotonic(), result)
    return result


def _local_turnover(limit: int = 60) -> list[dict]:
    """本地指数 enriched 聚合两市成交额 (腾讯/新浪日线不带成交额时兜底)。"""
    from app.config import settings

    try:
        from app.tickflow.read_store import ReadStore

        compact = ReadStore(settings.data_dir).read_compact_table(
            "kline_index_enriched",
            symbols=["000001.SH", "399106.SZ"],
            columns=["date", "symbol", "amount"],
        )
        if compact is not None:
            frame = (
                compact.drop_nulls("amount")
                .group_by("date")
                .agg(pl.col("amount").sum().alias("value"), pl.len().alias("n"))
                .filter(pl.col("n") == 2)
                .sort("date")
                .tail(limit)
            )
        else:
            lf = pl.scan_parquet(
                str(settings.data_dir / "kline_index_enriched" / "**" / "*.parquet"),
                hive_partitioning=True, extra_columns="ignore",
            )
            frame = (
                lf.filter(pl.col("symbol").is_in(["000001.SH", "399106.SZ"]))
                .select("date", "symbol", "amount")
                .drop_nulls("amount")
                .group_by("date")
                .agg(pl.col("amount").sum().alias("value"), pl.len().alias("n"))
                .filter(pl.col("n") == 2)
                .sort("date")
                .tail(limit)
                .collect()
            )
    except Exception as exc:  # noqa: BLE001 — 本地缺表/格式差异按无数据处理
        logger.warning("本地成交额聚合失败: %s", exc)
        return []
    return frame.select("date", "value").to_dicts()


_SOHU_HIS_URL = "https://q.stock.sohu.com/hisHq"
_SOHU_TURNOVER_TTL = 600.0
_sohu_turnover_cache: tuple[float, list[dict]] = (0.0, [])


def _sohu_turnover() -> list[dict]:
    """两市成交额兜底: 搜狐指数日线 (含成交额, 单位万元)。

    腾讯/新浪的指数日线都不带 amount, 全新安装没有本地 amount 历史时
    成交额卡片会一直为空; 这里按需回源一次并缓存 10 分钟。
    """
    global _sohu_turnover_cache
    expires, cached = _sohu_turnover_cache
    if monotonic() < expires and cached:
        return cached
    end = cn_now().date()
    start = end - timedelta(days=120)
    totals: dict[date, float] = {}
    try:
        for code in ("zs_000001", "zs_399106"):
            response = None
            for attempt in range(2):
                try:
                    # 同包内的请求封装, 复用 UA/超时
                    response = sources._get(
                        _SOHU_HIS_URL,
                        params={
                            "code": code,
                            "start": start.strftime("%Y%m%d"),
                            "end": end.strftime("%Y%m%d"),
                            "stat": 1,
                            "order": "D",
                            "period": "d",
                            "rt": "json",
                        },
                        referer="https://q.stock.sohu.com/",
                    )
                    break
                except Exception:
                    # 搜狐偶发 503, 退避后重试一次; 两次都失败才整体放弃。
                    if attempt == 1:
                        raise
                    sleep(0.4)
            if response is None:
                continue
            payload = json.loads(response.content.decode("gb18030", errors="replace"))
            block = payload[0] if isinstance(payload, list) and payload else {}
            for row in block.get("hq") or []:
                if len(row) < 9:
                    continue
                try:
                    when = date.fromisoformat(str(row[0]))
                    amount = float(row[8]) * 1e4  # 万元 → 元
                except (TypeError, ValueError):
                    continue
                totals[when] = totals.get(when, 0.0) + amount
    except Exception as exc:  # noqa: BLE001 — 兜底失败按无数据处理
        logger.warning("搜狐两市成交额兜底失败: %s", exc)
        return []
    rows = [{"date": when, "value": value} for when, value in sorted(totals.items())][-60:]
    _sohu_turnover_cache = (monotonic() + _SOHU_TURNOVER_TTL, rows)
    return rows


def _realtime_turnover(day: date) -> dict | None:
    """当日实时成交额 (腾讯/新浪指数快照含 amount), 补齐本地尚未落库的当天。"""
    try:
        quotes = custom.get_provider("public_cn").get_realtime_indices(
            ["000001.SH", "399106.SZ"]
        ) or []
        by_symbol = {row.get("symbol"): row for row in quotes}
        value = sum(
            (by_symbol.get(code) or {}).get("amount") or 0
            for code in ("000001.SH", "399106.SZ")
        )
        if value > 0 and len(by_symbol) == 2:
            return {"date": day, "value": value}
    except Exception as exc:  # noqa: BLE001 — 快照失败不影响历史曲线
        logger.warning("实时两市成交额读取失败: %s", exc)
    return None


def _turnover(sh: pl.DataFrame, sz: pl.DataFrame, end: date | None = None) -> dict:
    rows: list[dict] = []
    if not sh.is_empty() and not sz.is_empty():
        aligned = sh.select("date", "amount").join(
            sz.select("date", "amount"), on="date"
        ).sort("date").with_columns((pl.col("amount") + pl.col("amount_right")).alias("value"))
        rows = aligned.select("date", "value").drop_nulls().tail(60).to_dicts()
    if not rows:
        rows = _local_turnover()
    if not rows:
        rows = _sohu_turnover()
    if end is not None and rows and rows[-1]["date"] < end:
        live = _realtime_turnover(end)
        if live is not None:
            rows = [*rows, live]
    if not rows:
        return {"rows": []}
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
            "turnover": _turnover(values.get("000001.SH", pl.DataFrame()), values.get("399106.SZ", pl.DataFrame()), end),
            "margin": _margin(values.get("margin", [])),
            "valuation": _valuation(values.get("valuation", []), values.get("bond", {})),
            "errors": errors,
        }

    return _WORK.run(("trends", end), fetch, ttl_s=300)


def industry() -> dict:
    def fetch():
        source = "eastmoney"
        try:
            rows = sources.industry()
        except (httpx.HTTPError, ValueError):
            rows = []
        if not rows:
            source = "sina"
            try:
                rows = sources.sina_industry()
            except (httpx.HTTPError, ValueError):
                rows = []
        if not rows:
            return {"errors": ["industry_in", "industry_out"]}
        return {
            "industry_in": sorted((r for r in rows if r["net"] > 0), key=lambda r: -r["net"])[:8],
            "industry_out": sorted((r for r in rows if r["net"] < 0), key=lambda r: r["net"])[:8],
            "industry_source": source,
            "errors": [],
        }

    return _WORK.run(("industry", cn_now().date()), fetch, ttl_s=120)


def flows(as_of: date | None, include_industry: bool = True) -> dict:
    end = _end(as_of)

    def fetch():
        index, index_errors = _collect({"business_date": lambda: _daily("000001.SH", end)})
        sh = index.get("business_date", pl.DataFrame())
        business_day = sh["date"][-1] if not sh.is_empty() else None
        tasks = {}
        if business_day is not None:
            tasks.update(dragon_in=lambda: sources.dragon(business_day, -1),
                         dragon_out=lambda: sources.dragon(business_day, 1))
        values, errors = _collect(tasks)
        return {"date": business_day, "errors": index_errors + errors, **values}

    report = _WORK.run(("flows", end), fetch, ttl_s=120)
    if as_of is not None or not include_industry:
        return report
    sectors = industry()
    return {**report, **sectors, "errors": report["errors"] + sectors["errors"]}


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
        return {"rows": bars.to_dicts(), "source": "公开 K 线"}

    return _WORK.run(("technical", symbol, period, end), fetch, ttl_s=300)
