"""Normalize public A-share feeds for the workbench capability router."""

from __future__ import annotations

import json
import logging
import math
import re
import time
from bisect import bisect_left
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from itertools import pairwise
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import polars as pl

from app.data_providers.base import ProviderRequestError
from app.plugins.public_cn.sectors import get_memberships

logger = logging.getLogger(__name__)

_DATASETS = ("daily", "adj_factor", "realtime", "minute", "depth5", "financial", "stock_messages")
_SHANGHAI = ZoneInfo("Asia/Shanghai")
_SYMBOL = re.compile(r"[0-9]{6}\.(?:SH|SZ|BJ)")
_QUOTE_ROW = re.compile(r'v_((?:sh|sz|bj)[0-9]{6})="([^"\r\n]*)"')
_QUOTE_BATCH = 200
_MARKET_PAGE = 100
_MARKET_CACHE_SECONDS = 6 * 60 * 60
_INSTRUMENT_FILTERS = {
    "stock": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048",
    "etf": "b:MK0021,b:MK0022,b:MK0023,b:MK0024",
    "index": "m:1+t:1,m:0+t:5",
}
_FRAME_BATCH = 20
_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
_MARKET_URL = "https://push2.eastmoney.com/api/qt/clist/get"
_FINANCIAL_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
_BAR_COLUMNS = ("open", "high", "low", "close", "volume", "amount")
_FREQUENCIES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "60m": 60}
_FINANCIAL_REPORTS = {
    "shares": (
        "RPT_F10_EH_EQUITY",
        {"TOTAL_SHARES": "total_shares", "LISTED_A_SHARES": "float_shares"},
    ),
    "metrics": (
        "RPT_F10_FINANCE_MAINFINADATA",
        {
            "EPSJB": "eps_basic",
            "BPS": "bps",
            "ROEJQ": "roe",
            "XSMLL": "gross_margin",
            "XSJLL": "net_margin",
            "ZCFZL": "debt_to_asset_ratio",
            "CHZZL": "inventory_turnover",
            "TOTALOPERATEREVETZ": "revenue_yoy",
            "PARENTNETPROFITTZ": "net_income_yoy",
        },
    ),
    "income": (
        "RPT_DMSK_FN_INCOME",
        {
            "TOTAL_OPERATE_INCOME": "revenue",
            "OPERATE_COST": "operating_cost",
            "SALE_EXPENSE": "selling_expense",
            "MANAGE_EXPENSE": "admin_expense",
            "FINANCE_EXPENSE": "financial_expense",
            "OPERATE_PROFIT": "operating_profit",
            "TOTAL_PROFIT": "total_profit",
            "INCOME_TAX": "income_tax",
            "PARENT_NETPROFIT": "net_income_attributable",
        },
    ),
    "balance_sheet": (
        "RPT_DMSK_FN_BALANCE",
        {
            "TOTAL_ASSETS": "total_assets",
            "ACCOUNTS_RECE": "accounts_receivable",
            "TOTAL_LIABILITIES": "total_liabilities",
            "TOTAL_EQUITY": "total_equity",
        },
    ),
    "cash_flow": (
        "RPT_DMSK_FN_CASHFLOW",
        {
            "NETCASH_OPERATE": "net_operating_cash_flow",
            "NETCASH_INVEST": "net_investing_cash_flow",
            "NETCASH_FINANCE": "net_financing_cash_flow",
            "CONSTRUCT_LONG_ASSET": "capex",
            "CCE_ADD": "net_cash_change",
        },
    ),
}


def _symbols(symbols: list[str]) -> list[str]:
    return list(dict.fromkeys(symbol for symbol in symbols if _SYMBOL.fullmatch(symbol)))


def _ticker(symbol: str) -> str:
    return symbol[-2:].lower() + symbol[:6]


def _number(value) -> float | None:
    try:
        number = float(value)
    except (ValueError, TypeError):
        return None
    return number if math.isfinite(number) else None


def _iso_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _wall_clock(value: date | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(_SHANGHAI).replace(tzinfo=None) if value.tzinfo else value
    return datetime.combine(value, datetime.min.time())


def _quote_timestamp(value: str) -> int | None:
    if not re.fullmatch(r"[0-9]{14}", value):
        return None
    try:
        stamp = datetime.strptime(value, "%Y%m%d%H%M%S").replace(tzinfo=_SHANGHAI)
    except ValueError:
        return None
    return int(stamp.timestamp() * 1000)


def _realtime_row(symbol: str, fields: list[str], asset_type: str) -> dict | None:
    price = _number(fields[3])
    if price is None or price <= 0:
        return None
    volume = _number(fields[36])
    # Tencent reports stock volume in lots except for STAR stocks, which use shares.
    # Five-level volumes are already in lots, including for STAR stocks.
    if volume is not None and asset_type == "stock" and symbol.startswith(("688", "689")):
        volume /= 100
    trade = fields[35].split("/")
    amount = _number(trade[2]) if len(trade) == 3 else None
    change = _number(fields[32])
    turnover = _number(fields[38]) if asset_type != "index" else None
    return {
        "symbol": symbol,
        "name": fields[1] or None,
        "last_price": price,
        "prev_close": _number(fields[4]),
        "open": _number(fields[5]),
        "high": _number(fields[33]),
        "low": _number(fields[34]),
        "volume": volume,
        "amount": amount,
        "change_amount": _number(fields[31]),
        "change_pct": change / 100 if change is not None else None,
        "turnover_rate": turnover / 100 if turnover is not None else None,
        "timestamp": _quote_timestamp(fields[30]),
    }


def _factor_events(
    symbol: str, rows: list[dict], start: date | None, end: date | None
) -> list[dict]:
    cumulative: dict[date, float] = {}
    for row in rows:
        event = _iso_date(row["d"])
        factor = _number(row["f"])
        if event is None or factor is None or factor <= 0 or event in cumulative:
            raise ProviderRequestError(f"新浪 {symbol} 累积复权因子格式异常")
        cumulative[event] = factor
    events = []
    for (_, previous), (event, current) in pairwise(sorted(cumulative.items())):
        if (
            current != previous
            and (start is None or event >= start)
            and (end is None or event <= end)
        ):
            events.append({"symbol": symbol, "trade_date": event, "ex_factor": current / previous})
    return events


def _etf_factor_changes(
    rows: list[dict], start: date | None, end: date | None,
) -> list[tuple[date, tuple[float, float], tuple[float, float]]]:
    levels: dict[date, tuple[float, float]] = {}
    for row in rows:
        event = _iso_date(row["d"])
        scale, cash = _number(row["s"]), _number(row["u"])
        if event is None or scale is None or scale <= 0 or cash is None or event in levels:
            raise ValueError("invalid ETF adjustment series")
        levels[event] = scale, cash
    return [(event, before, after) for (_, before), (event, after) in pairwise(sorted(levels.items()))
            if before != after and (start is None or event >= start) and (end is None or event <= end)]


class PublicChinaProvider:
    name = "public_cn"
    builtin = True
    minute_history_days = 1
    historical_chart_frequency = "5m"
    adj_factor_asset_types = frozenset({"stock", "etf"})

    def __init__(self) -> None:
        self.config = SimpleNamespace(datasets=dict.fromkeys(_DATASETS), path=None)
        self._client = httpx.Client(timeout=8, headers={"User-Agent": "Mozilla/5.0"})
        self._market: tuple[float, list[dict]] = (0, [])

    def close(self) -> None:
        self._client.close()

    def get_sector_memberships(self, kind: str) -> list[dict]:
        return get_memberships(self._get, kind)

    def get_stock_messages(self, symbol: str, kind: str, name: str = "") -> list[dict]:
        from app.plugins.public_cn.stock_messages import fetch_stock_messages
        return fetch_stock_messages(self._get, symbol, kind, name)

    def _get(self, url: str, referer: str, params: dict | None = None) -> httpx.Response:
        try:
            response = self._client.get(url, params=params, headers={"Referer": referer})
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderRequestError(f"公开接口请求失败 ({exc})") from exc
        return response

    def _eastmoney(self, url: str, params: dict, *, finance: bool = False) -> dict:
        referer = "https://data.eastmoney.com/" if finance else "https://quote.eastmoney.com/"
        try:
            payload = self._get(url, referer, params).json()
        except ValueError as exc:
            raise ProviderRequestError("东方财富返回了无效 JSON") from exc
        if not isinstance(payload, dict) or payload.get("code" if finance else "rc") != 0:
            raise ProviderRequestError("东方财富接口拒绝请求或响应格式已变化")
        return payload

    def _fetch_instruments(self, asset_type: str) -> list[dict]:
        instruments = {}
        seen = set()
        page = 1
        while True:
            payload = (
                self._eastmoney(
                    _MARKET_URL,
                    {
                        "pn": page,
                        "pz": _MARKET_PAGE,
                        "po": 0,
                        "np": 1,
                        "fltt": 2,
                        "fid": "f12",
                        "fs": _INSTRUMENT_FILTERS[asset_type],
                        "fields": "f12,f13,f14,f26",
                    },
                ).get("data")
                or {}
            )
            items, total = payload.get("diff"), payload.get("total")
            if not isinstance(items, list) or not items or not isinstance(total, int):
                raise ProviderRequestError("东方财富 A 股列表分页不完整")
            for item in items:
                code = str(item["f12"])
                source_key = (code, item["f13"])
                if source_key in seen:
                    raise ProviderRequestError("东方财富标的列表出现重复代码")
                seen.add(source_key)
                # The public index catalog also contains eight-digit variants outside TSP's symbol contract.
                if asset_type == "index" and re.fullmatch(r"[0-9]{8}", code):
                    continue
                if item["f13"] == 1:
                    market = "SH"
                elif item["f13"] == 0:
                    # Eastmoney groups Beijing and Shenzhen in market 0.
                    market = "BJ" if code.startswith(("4", "8", "92")) else "SZ"
                else:
                    raise ProviderRequestError("东方财富 A 股列表出现未知市场")
                symbol = f"{code}.{market}"
                if not _SYMBOL.fullmatch(symbol) or symbol in instruments:
                    raise ProviderRequestError("东方财富标的列表有无效代码或重复标的")
                listing_date = str(item.get("f26", ""))
                if len(listing_date) == 8:
                    listing_date = f"{listing_date[:4]}-{listing_date[4:6]}-{listing_date[6:]}"
                listed = _iso_date(listing_date)
                instruments[symbol] = {
                    "symbol": symbol,
                    "code": code,
                    "exchange": market,
                    "region": "CN",
                    "name": item.get("f14"),
                    "type": asset_type,
                    "ext": {"listing_date": listed.isoformat() if listed else None},
                }
            if page * _MARKET_PAGE >= total:
                break
            page += 1
        if len(seen) != total or not instruments:
            raise ProviderRequestError("东方财富标的列表分页不完整")
        return [instruments[symbol] for symbol in sorted(instruments)]

    def get_instruments(self, asset_type: str = "stock") -> list[dict]:
        if asset_type != "stock":
            return self._fetch_instruments(asset_type)
        # Both the quote poll and the daily pipeline can refresh the universe.
        # Publish the complete new list in one assignment after all pages validate.
        expires, cached = self._market
        if time.monotonic() < expires:
            return cached
        result = self._fetch_instruments(asset_type)
        self._market = (time.monotonic() + _MARKET_CACHE_SECONDS, result)
        return result

    def _market_symbols(self) -> list[str]:
        return [item["symbol"] for item in self.get_instruments()]

    def _quotes(self, symbols: list[str]) -> Iterator[tuple[str, list[str]]]:
        requested = {_ticker(symbol): symbol for symbol in _symbols(symbols)}
        tickers = list(requested)
        for index in range(0, len(tickers), _QUOTE_BATCH):
            batch = tickers[index : index + _QUOTE_BATCH]
            url = "https://qt.gtimg.cn/q=" + ",".join(batch)
            response = self._get(url, "https://gu.qq.com/")
            if not response.content.strip().startswith((b"v_", b"v_pv_none_match=")):
                raise ProviderRequestError("腾讯行情返回了无法识别的快照")
            for ticker, row in _QUOTE_ROW.findall(
                response.content.decode("gb18030", errors="replace")
            ):
                fields = row.split("~")
                if ticker not in batch or len(fields) <= 1:
                    continue
                if len(fields) < 39 or fields[2] != ticker[2:]:
                    raise ProviderRequestError(f"腾讯行情 {ticker} 字段格式已变化")
                yield requested[ticker], fields

    def get_realtime(self) -> list[dict]:
        try:
            return self.get_realtime_symbols(self._market_symbols()) or []
        except (ProviderRequestError, KeyError, TypeError) as exc:
            logger.warning("公开全市场行情请求失败: %s", exc)
            return []

    def get_realtime_symbols(
        self, symbols: list[str], *, asset_type: str = "stock"
    ) -> list[dict] | None:
        try:
            return [
                row
                for symbol, fields in self._quotes(symbols)
                if (row := _realtime_row(symbol, fields, asset_type)) is not None
            ]
        except ProviderRequestError as exc:
            logger.warning("腾讯实时行情请求失败: %s", exc)
            return None

    def get_realtime_indices(self, symbols: list[str]) -> list[dict] | None:
        return self.get_realtime_symbols(symbols, asset_type="index")

    def get_depth_batch(self, symbols: list[str]) -> dict[str, dict]:
        result = {}
        for symbol, fields in self._quotes(symbols):
            timestamp = _quote_timestamp(fields[30])
            levels = [_number(fields[i]) for i in range(9, 29)]
            if timestamp is None or any(value is None or value < 0 for value in levels):
                continue
            result[symbol] = {
                "bid_prices": levels[0:10:2],
                "bid_volumes": levels[1:10:2],
                "ask_prices": levels[10:20:2],
                "ask_volumes": levels[11:20:2],
                "timestamp": timestamp,
            }
        return result

    def _bars(
        self, symbol: str, period: int, start: datetime | None, end: datetime | None
    ) -> list[dict]:
        secid = f"{int(symbol.endswith('.SH'))}.{symbol[:6]}"
        payload = self._eastmoney(
            _KLINE_URL,
            {
                "secid": secid,
                "klt": period,
                "fqt": 0,
                "beg": start.strftime("%Y%m%d") if start else "19900101",
                "end": end.strftime("%Y%m%d") if end else "20500101",
                "fields1": "f1,f2,f3,f4,f5,f6",
                "fields2": "f51,f52,f53,f54,f55,f56,f57",
                # A one-minute request returns the latest session regardless of beg/end.
                "lmt": 100000,
            },
        ).get("data")
        if payload is None:
            return []
        if not isinstance(payload, dict) or (
            payload.get("code") != symbol[:6] or payload.get("market") != int(secid[0])
        ):
            raise ProviderRequestError(f"东方财富 K 线标的不匹配: {symbol}")
        daily = period == 101
        if daily:
            start = start.replace(hour=0, minute=0, second=0, microsecond=0) if start else None
            end = end.replace(hour=0, minute=0, second=0, microsecond=0) if end else None
        rows = []
        seen = set()
        try:
            for raw in payload["klines"]:
                timestamp, open_, close, high, low, volume, amount = raw.split(",")
                stamp = datetime.strptime(timestamp, "%Y-%m-%d" if daily else "%Y-%m-%d %H:%M")
                if (start and stamp < start) or (end and stamp > end):
                    continue
                values = [_number(value) for value in (open_, high, low, close, volume, amount)]
                if stamp in seen or any(v is None or v <= 0 for v in values[:4]):
                    raise ValueError("duplicate timestamp or invalid price")
                seen.add(stamp)
                rows.append(
                    {
                        "symbol": symbol,
                        "date" if daily else "datetime": stamp.date() if daily else stamp,
                        **dict(zip(_BAR_COLUMNS, values, strict=True)),
                    }
                )
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ProviderRequestError(f"东方财富 {symbol} K 线结构异常") from exc
        return rows

    def _iter_bars(
        self, symbols, period, start_time, end_time, on_chunk_done
    ) -> Iterator[pl.DataFrame]:
        start, end = _wall_clock(start_time), _wall_clock(end_time)
        targets = _symbols(symbols)
        rows = []
        for index, symbol in enumerate(targets, 1):
            rows.extend(self._bars(symbol, period, start, end))
            if on_chunk_done:
                on_chunk_done(index, len(targets))
            if index % _FRAME_BATCH == 0 or index == len(targets):
                yield pl.DataFrame(rows, infer_schema_length=None)
                rows = []

    def iter_daily(self, symbols, start_time, end_time, asset_type="stock", on_chunk_done=None):
        yield from self._iter_bars(symbols, 101, start_time, end_time, on_chunk_done)

    def get_daily(self, symbols, start_time, end_time, asset_type="stock", on_chunk_done=None):
        frames = [
            frame
            for frame in self.iter_daily(symbols, start_time, end_time, asset_type, on_chunk_done)
            if not frame.is_empty()
        ]
        return pl.concat(frames, how="vertical_relaxed") if frames else pl.DataFrame()

    def iter_minute(
        self, symbols, start_time, end_time, asset_type="stock", freq="1m", on_chunk_done=None
    ):
        if freq not in _FREQUENCIES:
            raise ProviderRequestError(f"东方财富不支持 {freq} 分钟周期")
        yield from self._iter_bars(symbols, _FREQUENCIES[freq], start_time, end_time, on_chunk_done)

    def get_minute(
        self, symbols, start_time, end_time, asset_type="stock", on_chunk_done=None, freq="1m"
    ):
        frames = [
            frame
            for frame in self.iter_minute(
                symbols, start_time, end_time, asset_type, freq, on_chunk_done
            )
            if not frame.is_empty()
        ]
        return pl.concat(frames, how="vertical_relaxed") if frames else pl.DataFrame()

    def get_archived_minute(self, symbol: str, day: date) -> pl.DataFrame:
        from app.plugins.public_cn.archive import minute

        return minute(symbol, day)

    def get_adj_factors(
        self, symbols, start_time, end_time, asset_type="stock", on_chunk_done=None
    ):
        if asset_type not in self.adj_factor_asset_types:
            return pl.DataFrame()
        dates = [_wall_clock(value) for value in (start_time, end_time)]
        start, end = (value.date() if value else None for value in dates)
        targets = _symbols(symbols)
        rows = []
        uncovered: list[tuple[str, ProviderRequestError]] = []
        for index, symbol in enumerate(targets, 1):
            ticker = _ticker(symbol)
            try:
                response = self._get(
                    f"https://finance.sina.com.cn/realstock/company/{ticker}/hfq.js",
                    "https://finance.sina.com.cn/",
                )
            except ProviderRequestError as exc:
                cause = exc.__cause__
                if not (
                    len(targets) > 1
                    and symbol.endswith(".BJ")
                    and isinstance(cause, httpx.HTTPStatusError)
                    and cause.response.status_code == 404
                ):
                    raise
                uncovered.append((symbol, exc))
                if on_chunk_done:
                    on_chunk_done(index, len(targets))
                continue
            try:
                prefix = f"var {ticker}hfq="
                if not response.text.lstrip().startswith(prefix):
                    raise ValueError("missing factor response header")
                data, _ = json.JSONDecoder().raw_decode(
                    response.text.lstrip()[len(prefix) :].lstrip()
                )
                if asset_type == "etf":
                    rows.extend(self._etf_factors(symbol, data["data"], start, end))
                else:
                    rows.extend(_factor_events(symbol, data["data"], start, end))
            except (ValueError, KeyError, TypeError) as exc:
                raise ProviderRequestError(f"新浪 {symbol} 除权因子结构异常") from exc
            if on_chunk_done:
                on_chunk_done(index, len(targets))
        if uncovered:
            if len(uncovered) == len(targets):
                raise uncovered[0][1]
            logger.warning(
                "新浪未提供 %d/%d 只北交所标的的除权因子 (404)，沿用本地记录。样例：%s",
                len(uncovered), len(targets), [symbol for symbol, _ in uncovered[:10]],
            )
        return pl.DataFrame(rows)

    def _etf_factors(self, symbol: str, events: list[dict], start: date | None, end: date | None) -> list[dict]:
        changes = _etf_factor_changes(events, start, end)
        if not changes:
            return []
        bars = sorted(self._bars(symbol, 101, None, None), key=lambda row: row["date"])
        days = [row["date"] for row in bars]
        result = []
        for event, (old_scale, old_cash), (new_scale, new_cash) in changes:
            index = bisect_left(days, event)
            if not 0 < index < len(bars):
                continue
            previous = bars[index - 1]["close"]
            # Sina's adjusted price is (raw + cash) × scale. Solve for the ex-date reference
            # at the previous close, then convert it into the repository's pre/post ratio.
            reference = (previous + old_cash) * old_scale / new_scale - new_cash
            if reference <= 0:
                raise ValueError("invalid ETF ex-date reference price")
            result.append({"symbol": symbol, "trade_date": event, "ex_factor": previous / reference})
        return result

    def get_financials(self, table, symbols, latest_only=False):
        if table not in _FINANCIAL_REPORTS:
            return pl.DataFrame()
        report, fields = _FINANCIAL_REPORTS[table]
        period_field = "END_DATE" if table == "shares" else "REPORT_DATE"
        columns = ["SECUCODE", period_field, "NOTICE_DATE", *fields]
        # UPDATE_DATE is available on metrics. Use the later publication date for restated values.
        if table == "metrics":
            columns.append("UPDATE_DATE")
        targets = _symbols(symbols)
        limit = 1 if latest_only else 8
        rows = []
        for index in range(0, len(targets), _FRAME_BATCH):
            batch = targets[index : index + _FRAME_BATCH]
            selected: dict[str, set[date]] = {symbol: set() for symbol in batch}
            symbol_filter = ",".join(f'"{symbol}"' for symbol in batch)
            page = 1
            while True:
                result = self._eastmoney(
                    _FINANCIAL_URL,
                    {
                        "reportName": report,
                        "columns": ",".join(columns),
                        "filter": f"(SECUCODE in ({symbol_filter}))",
                        "sortColumns": f"{period_field},SECUCODE,NOTICE_DATE",
                        "sortTypes": "-1,1,-1",
                        "pageNumber": page,
                        "pageSize": 250,
                    },
                    finance=True,
                ).get("result")
                if not result:
                    break
                for item in result["data"]:
                    symbol = item["SECUCODE"]
                    period = _iso_date(item.get(period_field))
                    notice = _iso_date(item.get("NOTICE_DATE"))
                    if (
                        symbol not in selected
                        or notice is None
                        or period is None
                        or (table != "shares" and notice < period)
                    ):
                        continue
                    if len(selected[symbol]) == limit or period in selected[symbol]:
                        continue
                    update = _iso_date(item.get("UPDATE_DATE"))
                    rows.append(
                        {
                            "symbol": symbol,
                            "period_end": period.isoformat(),
                            "announce_date": max(notice, update or notice).isoformat(),
                            **{key: _number(item.get(source)) for source, key in fields.items()},
                        }
                    )
                    selected[symbol].add(period)
                if page >= result["pages"] or all(
                    len(periods) == limit for periods in selected.values()
                ):
                    break
                page += 1
        return pl.DataFrame(rows, infer_schema_length=None)

    def test_dataset(self, dataset: str, symbols: list[str] | None = None) -> dict:
        targets = symbols or ["600519.SH"]
        if dataset == "daily":
            end = datetime.now(_SHANGHAI)
            frame = self.get_daily(targets, end - timedelta(days=10), end)
        elif dataset == "minute":
            frame = self.get_minute(targets, None, None)
        elif dataset == "adj_factor":
            frame = self.get_adj_factors(targets, None, None)
        elif dataset == "realtime":
            rows = self.get_realtime_symbols(targets)
            if rows is None:
                raise ProviderRequestError("腾讯实时行情试拉失败")
            frame = pl.DataFrame(rows)
        elif dataset == "depth5":
            frame = pl.DataFrame(
                [
                    {"symbol": symbol, **depth}
                    for symbol, depth in self.get_depth_batch(targets).items()
                ]
            )
        elif dataset == "financial":
            frame = self.get_financials("metrics", targets, latest_only=True)
        elif dataset == "stock_messages":
            frame = pl.DataFrame(self.get_stock_messages(targets[0], "announcements"))
        else:
            return {
                "provider": self.name,
                "dataset": dataset,
                "rows": 0,
                "columns": [],
                "preview": [],
                "error": "公开数据源未提供此能力",
            }
        return {
            "provider": self.name,
            "dataset": dataset,
            "rows": frame.height,
            "columns": frame.columns,
            "preview": frame.head(5).to_dicts(),
        }
