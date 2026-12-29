"""Normalize public A-share feeds for the workbench capability router."""

from __future__ import annotations

import json
import logging
import math
import os
import random
import re
import threading
import time
from bisect import bisect_left
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from itertools import pairwise
from types import SimpleNamespace
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
import polars as pl

from app.data_providers.base import ProviderRequestError
from app.plugins.public_cn.sectors import get_memberships

logger = logging.getLogger(__name__)

_DATASETS = (
    "daily", "adj_factor", "realtime", "minute", "full_minute", "depth5",
    "financial", "stock_messages",
)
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
_DAILY_STREAM_CHUNK = 40
_DAILY_KLINE_WORKERS = min(6, max(2, os.cpu_count() or 4))
_LISTING_BATCH = 100
_LISTING_WORKERS = 4
_STOCK_FACTOR_WORKERS = 6
_STOCK_FACTOR_RETRY_SECONDS = 30 * 60


class _AdaptiveConcurrency:
    """线程安全的 AIMD 并发与按域名请求统计器。"""

    def __init__(self, *, max_workers: int = 4, min_workers: int = 2) -> None:
        self._lock = threading.Lock()
        self.min_workers = max(1, min_workers)
        self.max_workers = max(self.min_workers, max_workers)
        self.current_workers = min(4, self.max_workers)
        self._success_streak = 0
        self._domains: dict[str, dict[str, float | int]] = {}

    def record_success(self, domain: str, elapsed_ms: float) -> None:
        with self._lock:
            stat = self._domains.setdefault(domain, {"requests": 0, "errors": 0, "total_ms": 0.0})
            stat["requests"] = int(stat["requests"]) + 1
            stat["total_ms"] = float(stat["total_ms"]) + max(0.0, elapsed_ms)
            self._success_streak += 1
            if self._success_streak >= 10 and self.current_workers < self.max_workers:
                self.current_workers += 1
                self._success_streak = 0

    def record_error(self, domain: str, elapsed_ms: float, *, rate_limited: bool = False) -> float:
        with self._lock:
            stat = self._domains.setdefault(domain, {"requests": 0, "errors": 0, "total_ms": 0.0})
            stat["requests"] = int(stat["requests"]) + 1
            stat["errors"] = int(stat["errors"]) + 1
            stat["total_ms"] = float(stat["total_ms"]) + max(0.0, elapsed_ms)
            self._success_streak = 0
            self.current_workers = max(self.min_workers, self.current_workers // 2)
        if rate_limited:
            return random.uniform(0.2, 0.5)
        return 0.0

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "current_workers": self.current_workers,
                "min_workers": self.min_workers,
                "max_workers": self.max_workers,
                "domains": {k: dict(v) for k, v in self._domains.items()},
            }
_TENCENT_DAILY_LIMIT = 640
# 腾讯单次最多 640 根交易日K线; 分片按 600 自然日 (~420 交易日) 拉取以留出安全余量。
_TENCENT_CHUNK_CALENDAR_DAYS = 600
# 免费公开源没有全市场分时批量端点: full_minute 一轮 = 标的数 个单只请求。
# 8 并发下全市场一轮约 1.5~2 分钟, 由服务层按「仅修复轮」把节奏降到 60s+。
_FULL_MINUTE_WORKERS = 8
_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
_TRENDS_URL = "https://push2his.eastmoney.com/api/qt/stock/trends2/get"
_MINUTE_KLINE_URL = "https://ifzq.gtimg.cn/appstock/app/kline/mkline"
_TENCENT_DAILY_URL = "https://web.ifzq.gtimg.cn/appstock/app/newfqkline/get"
_SINA_KLINE_URL = (
    "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php"
    "/CN_MarketData.getKLineData"
)
_SINA_QUOTE_URL = "https://hq.sinajs.cn/list="
_SINA_QUOTE_BATCH = 400
_SINA_QUOTE_ROW = re.compile(r'var hq_str_((?:sh|sz|bj)[0-9]{6})="([^"]*)"')
# 东财连接级失败后的冷却时长: 期间直接走免费源, 不再每轮重试被封的端点。
_EM_COOLDOWN_SECONDS = 600
_MARKET_URL = "https://push2.eastmoney.com/api/qt/clist/get"
# 新浪行情中心列表 (免费, 无需 Key): 东财 clist 断连时的全市场维表兜底。
# 单页最多 100 条 (num 传更大也只返回 100), 按 symbol 升序翻页直至不足一页。
_SINA_LIST_URL = (
    "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php"
    "/Market_Center.getHQNodeData"
)
_SINA_LIST_NODES = {"stock": "hs_a", "etf": "etf_hq_fund"}
_SINA_LIST_PAGE = 100
_SINA_LIST_MAX_PAGES = 80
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
        if not isinstance(row, dict):
            raise ProviderRequestError(f"新浪 {symbol} 累积复权因子格式异常")
        event = _iso_date(row.get("d"))
        factor = _number(row.get("f"))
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
        self._client = httpx.Client(
            timeout=8,
            headers={"User-Agent": "Mozilla/5.0"},
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )
        # P0/P1 实时行情独立连接池，与批量日K同步物理隔离，避免被批量任务占满。
        self._realtime_client = httpx.Client(
            timeout=8,
            headers={"User-Agent": "Mozilla/5.0"},
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
        )
        self._market: tuple[float, list[dict]] = (0, [])
        self._market_meta: dict = {"fallback": False, "source": "unknown", "as_of": None}
        self._instruments_meta: dict[str, dict] = {}
        self._stock_factor_retry: tuple[date | None, float, dict[str, list[dict]]] = (None, 0, {})
        # 三域独立熔断: push2(行情/列表)、push2his(历史K线)、datacenter-web(财务/股本)
        self._em_down_until = 0.0
        self._em_kline_down_until = 0.0
        self._em_kline_failures = 0
        self._em_finance_down_until = 0.0
        self._em_finance_failures = 0
        self._kline_aimd = _AdaptiveConcurrency(max_workers=_DAILY_KLINE_WORKERS)

    def close(self) -> None:
        self._client.close()
        rt_client = getattr(self, "_realtime_client", None)
        if rt_client is not None:
            rt_client.close()

    def network_stats(self) -> dict:
        aimd = getattr(self, "_kline_aimd", None)
        now = time.monotonic()
        return {
            "aimd": aimd.snapshot() if aimd is not None else {},
            "breakers": {
                "push2_open": now < getattr(self, "_em_down_until", 0.0),
                "push2his_open": now < getattr(self, "_em_kline_down_until", 0.0),
                "datacenter_open": now < getattr(self, "_em_finance_down_until", 0.0),
            },
        }

    def get_sector_memberships(self, kind: str) -> list[dict]:
        return get_memberships(self._get, kind)

    def get_stock_messages(self, symbol: str, kind: str, name: str = "") -> list[dict]:
        from app.plugins.public_cn.stock_messages import fetch_stock_messages
        return fetch_stock_messages(self._get, symbol, kind, name)

    def _get(
        self,
        url: str,
        referer: str,
        params: dict | None = None,
        *,
        priority: bool = False,
    ) -> httpx.Response:
        client = (getattr(self, "_realtime_client", None) if priority else None) or self._client
        aimd = getattr(self, "_kline_aimd", None)
        domain = urlparse(url).hostname or "unknown"
        t0 = time.perf_counter()
        try:
            response = client.get(url, params=params, headers={"Referer": referer})
            response.raise_for_status()
        except httpx.HTTPError as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000
            if aimd is not None:
                status_code = getattr(getattr(exc, "response", None), "status_code", None)
                aimd.record_error(
                    domain,
                    elapsed_ms,
                    rate_limited=(status_code in (429, 503) or isinstance(exc, httpx.TransportError)),
                )
            raise ProviderRequestError(f"公开接口请求失败 ({exc})") from exc
        if aimd is not None:
            aimd.record_success(domain, (time.perf_counter() - t0) * 1000)
        return response

    def _eastmoney(
        self,
        url: str,
        params: dict,
        *,
        finance: bool = False,
        channel: str | None = None,
    ) -> dict:
        if finance:
            if time.monotonic() < self._em_finance_down_until:
                raise ProviderRequestError("东方财富财务接口连接失败，冷却中")
        elif channel == "kline":
            if time.monotonic() < getattr(self, "_em_kline_down_until", 0.0):
                raise ProviderRequestError("东方财富 K 线接口连接失败，冷却中")
        elif time.monotonic() < self._em_down_until:
            raise ProviderRequestError("东方财富连接失败，冷却中")
        referer = "https://data.eastmoney.com/" if finance else "https://quote.eastmoney.com/"
        try:
            payload = self._get(url, referer, params).json()
        except ProviderRequestError:
            if finance:
                self._em_finance_failures += 1
                if self._em_finance_failures >= 3:
                    self._em_finance_down_until = time.monotonic() + 60.0
            elif channel == "kline":
                failures = getattr(self, "_em_kline_failures", 0) + 1
                self._em_kline_failures = failures
                if failures >= 3:
                    self._em_kline_down_until = time.monotonic() + _EM_COOLDOWN_SECONDS
            else:
                # 连接级失败 (断连/超时/封禁): 熔断 10 分钟, 期间直接用免费源。
                self._em_down_until = time.monotonic() + _EM_COOLDOWN_SECONDS
            raise
        except ValueError as exc:
            raise ProviderRequestError("东方财富返回了无效 JSON") from exc
        if not isinstance(payload, dict) or payload.get("code" if finance else "rc") != 0:
            raise ProviderRequestError("东方财富接口拒绝请求或响应格式已变化")
        if finance:
            self._em_finance_failures = 0
            self._em_finance_down_until = 0.0
        elif channel == "kline":
            self._em_kline_failures = 0
            self._em_kline_down_until = 0.0
        return payload

    def _fetch_instruments(self, asset_type: str) -> list[dict]:
        """标的维表: 东财为主, 断连/限流时用新浪行情中心名单兜底。

        新浪只有股票与 ETF 节点 (指数节点为空), 指数仍以东财为唯一源;
        新浪名单不含上市日期与股本, 这些字段留给本地维表逐行补全
        (instrument_sync._preserve_instrument_fields 会 coalesce 历史值)。
        """
        try:
            items = self._eastmoney_instruments(asset_type)
        except ProviderRequestError as exc:
            if asset_type not in _SINA_LIST_NODES:
                raise
            logger.warning(
                "东方财富标的列表不可用 (%s), 回退新浪名单: %s", asset_type, exc
            )
            items = self._sina_instruments(asset_type)
        if asset_type == "stock":
            items = self._enrich_stock_shares(items)
            return self._enrich_stock_listing_dates(items)
        return items

    def _enrich_stock_listing_dates(self, items: list[dict]) -> list[dict]:
        """从东财 datacenter-web RPT_F10_BASIC_ORGINFO 批量补齐 A 股真实上市日期。

        新浪行情中心名单不含 listing_date; 若全表 listing_date 为空，新股过滤
        exclude_new_days 会将全部标的误判为未知并过滤掉，导致全市场 0 信号。
        """
        missing: dict[str, dict] = {}
        for item in items:
            ext = item.setdefault("ext", {})
            if not ext.get("listing_date"):
                sym = item.get("symbol")
                if sym:
                    missing[str(sym)] = ext
        if not missing:
            return items
        symbols = sorted(missing.keys())
        batches = [symbols[i : i + _LISTING_BATCH] for i in range(0, len(symbols), _LISTING_BATCH)]

        def _fetch_batch(batch: list[str]) -> list[tuple[str, str]]:
            sym_filter = ",".join(f'"{s}"' for s in batch)
            payload = self._eastmoney(
                _FINANCIAL_URL,
                {
                    "reportName": "RPT_F10_BASIC_ORGINFO",
                    "columns": "SECUCODE,LISTING_DATE",
                    "filter": f"(SECUCODE in ({sym_filter}))",
                    "pageNumber": 1,
                    "pageSize": 200,
                },
                finance=True,
            )
            found: list[tuple[str, str]] = []
            for row in (payload.get("result") or {}).get("data") or []:
                sym = str(row.get("SECUCODE") or "").strip()
                listed = _iso_date(row.get("LISTING_DATE"))
                if sym and listed is not None:
                    found.append((sym, listed.isoformat()))
            return found

        filled = 0
        try:
            if len(batches) <= 1:
                batch_results = [_fetch_batch(b) for b in batches]
            else:
                with ThreadPoolExecutor(max_workers=_LISTING_WORKERS) as pool:
                    batch_results = list(pool.map(_fetch_batch, batches))
        except Exception as exc:  # noqa: BLE001 — 上市日期补全失败不阻断维表同步
            logger.warning("RPT_F10_BASIC_ORGINFO 补齐上市日期失败 (%d/%d): %s", filled, len(missing), exc)
            return items
        for found in batch_results:
            for sym, iso in found:
                ext = missing.get(sym)
                if ext is not None and not ext.get("listing_date"):
                    ext["listing_date"] = iso
                    filled += 1
        if filled:
            logger.info("public_cn 上市日期补齐完成: %d/%d 只", filled, len(missing))
        return items

    def _enrich_stock_shares(self, items: list[dict]) -> list[dict]:
        """补齐 A 股总股本/流通股本 (从腾讯批量快照总市值/流通市值反算)。

        东财/新浪标的列表不含股本字段，缺失会导致 enriched.turnover_rate 与
        市值因子全部为空，进而使换手率/市值筛选策略命中 0 只。
        """
        missing: dict[str, dict] = {}
        for item in items:
            ext = item.setdefault("ext", {})
            if not ext.get("total_shares") or not ext.get("float_shares"):
                sym = item.get("symbol")
                if sym:
                    missing[str(sym)] = ext
        if not missing:
            return items
        filled = 0
        try:
            for symbol, fields in self._quotes(list(missing.keys())):
                ext = missing.get(symbol)
                if ext is None or len(fields) <= 45:
                    continue
                price = _number(fields[3])
                if price is None or price <= 0:
                    price = _number(fields[4])
                if price is None or price <= 0:
                    continue
                float_mv_yi = _number(fields[44])
                total_mv_yi = _number(fields[45])
                updated = False
                if not ext.get("float_shares") and float_mv_yi is not None and float_mv_yi > 0:
                    ext["float_shares"] = float(round(float_mv_yi * 1e8 / price))
                    updated = True
                if not ext.get("total_shares") and total_mv_yi is not None and total_mv_yi > 0:
                    ext["total_shares"] = float(round(total_mv_yi * 1e8 / price))
                    updated = True
                if updated:
                    filled += 1
        except Exception as exc:  # noqa: BLE001 — 股本补全失败不阻断维表同步
            logger.warning("腾讯批量快照补齐股本失败 (%d/%d): %s", filled, len(missing), exc)
            return items
        if filled:
            logger.info("public_cn 股本补齐完成: %d/%d 只", filled, len(missing))
        return items

    def _sina_instruments(self, asset_type: str) -> list[dict]:
        node = _SINA_LIST_NODES[asset_type]
        referer = "https://vip.stock.finance.sina.com.cn/"
        by_symbol: dict[str, dict] = {}
        page = 1
        while page <= _SINA_LIST_MAX_PAGES:
            payload = self._get(
                _SINA_LIST_URL,
                referer,
                {
                    "page": page,
                    "num": _SINA_LIST_PAGE,
                    "sort": "symbol",
                    "asc": 1,
                    "node": node,
                    "symbol": "",
                    "_s_r_a": "page",
                },
            ).json()
            if not isinstance(payload, list):
                raise ProviderRequestError("新浪标的列表格式异常")
            if not payload:
                break
            for item in payload:
                ticker = str(item.get("symbol") or "").strip().lower()
                code = str(item.get("code") or ticker[2:]).strip()
                market = {"sh": "SH", "sz": "SZ", "bj": "BJ"}.get(ticker[:2])
                if market is None:
                    continue
                symbol = f"{code}.{market}"
                if not _SYMBOL.fullmatch(symbol) or symbol in by_symbol:
                    continue
                by_symbol[symbol] = {
                    "symbol": symbol,
                    "code": code,
                    "exchange": market,
                    "region": "CN",
                    "name": item.get("name"),
                    "type": asset_type,
                    "ext": {"listing_date": None},
                }
            if len(payload) < _SINA_LIST_PAGE:
                break
            page += 1
        if not by_symbol:
            raise ProviderRequestError("新浪标的列表为空")
        logger.info("instruments via 新浪 %s: %d 只", node, len(by_symbol))
        return [by_symbol[symbol] for symbol in sorted(by_symbol)]

    def _eastmoney_instruments(self, asset_type: str) -> list[dict]:
        started = time.monotonic()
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
        logger.info(
            "instruments via 东方财富 %s: %d 只 (%d 页, %.0f ms)",
            asset_type,
            len(instruments),
            page,
            (time.monotonic() - started) * 1000.0,
        )
        return [instruments[symbol] for symbol in sorted(instruments)]

    def last_instruments_meta(self, asset_type: str = "stock") -> dict:
        """返回最近一次 get_instruments 的来源元信息 (供同步服务判断是否本地回退)。"""
        if asset_type == "stock":
            return dict(self._market_meta)
        return dict(self._instruments_meta.get(asset_type) or {"fallback": False, "source": "unknown", "as_of": None})

    def get_instruments(self, asset_type: str = "stock") -> list[dict]:
        """标的维表: 东财列表为主, 限流/断连时回退本地 parquet (短 TTL 后重试)。"""
        if asset_type != "stock":
            try:
                result = self._fetch_instruments(asset_type)
            except ProviderRequestError as exc:
                local, local_as_of = self._local_instruments_with_meta(asset_type)
                if not local:
                    raise
                self._instruments_meta[asset_type] = {
                    "fallback": True,
                    "source": "local_fallback",
                    "as_of": local_as_of,
                }
                logger.warning(
                    "东方财富标的列表不可用, 回退本地维表 (%s, as_of=%s): %s",
                    asset_type,
                    local_as_of or "未知",
                    exc,
                )
                return local
            self._instruments_meta[asset_type] = {
                "fallback": False,
                "source": "upstream",
                "as_of": None,
            }
            return result
        # Both the quote poll and the daily pipeline can refresh the universe.
        # Publish the complete new list in one assignment after all pages validate.
        expires, cached = self._market
        if time.monotonic() < expires:
            return cached
        try:
            result = self._fetch_instruments(asset_type)
        except ProviderRequestError as exc:
            local, local_as_of = self._local_instruments_with_meta(asset_type)
            if not local:
                raise
            meta = {
                "fallback": True,
                "source": "local_fallback",
                "as_of": local_as_of,
            }
            self._market_meta = meta
            self._instruments_meta[asset_type] = meta
            logger.warning(
                "东方财富标的列表不可用, 回退本地维表 (stock, as_of=%s): %s",
                local_as_of or "未知",
                exc,
            )
            # 东财熔断期间用本地维表 30 分钟: 宇宙变动低频, 避免每轮行情都重试撞墙。
            self._market = (time.monotonic() + 1800, local)
            return local
        meta = {
            "fallback": False,
            "source": "upstream",
            "as_of": None,
        }
        self._market_meta = meta
        self._instruments_meta[asset_type] = meta
        self._market = (time.monotonic() + _MARKET_CACHE_SECONDS, result)
        return result

    @staticmethod
    def _local_instruments_candidates(data_dir, asset_type: str) -> tuple:
        if asset_type == "stock":
            return (
                data_dir / "instruments" / "instruments.parquet",
                data_dir / "instruments" / "part.parquet",
            )
        paths = {
            "index": data_dir / "instruments_index" / "instruments_index.parquet",
            "etf": data_dir / "instruments_etf" / "instruments_etf.parquet",
        }
        target = paths.get(asset_type)
        return (target,) if target is not None else ()

    @classmethod
    def _local_instruments_with_meta(cls, asset_type: str) -> tuple[list[dict], str | None]:
        """本地 parquet 维表 → (provider 标准行, 原快照 as_of 日期字符串)。"""
        from app.config import settings

        for path in cls._local_instruments_candidates(settings.data_dir, asset_type):
            if not path.is_file():
                continue
            try:
                frame = pl.read_parquet(path)
            except Exception:  # noqa: BLE001 — 单文件损坏时继续尝试兼容文件
                continue
            if not {"symbol", "name", "code"}.issubset(frame.columns):
                continue
            local_as_of: str | None = None
            if "as_of" in frame.columns:
                as_of_vals = frame["as_of"].drop_nulls()
                if not as_of_vals.is_empty():
                    raw_as_of = as_of_vals.max()
                    local_as_of = raw_as_of.isoformat() if isinstance(raw_as_of, date) else str(raw_as_of)[:10]
            rows = []
            for row in frame.iter_rows(named=True):
                symbol = str(row.get("symbol") or "")
                if not _SYMBOL.fullmatch(symbol):
                    continue
                listing = row.get("listing_date")
                ext: dict = {"listing_date": str(listing) if listing else None}
                if row.get("total_shares") is not None:
                    ext["total_shares"] = row.get("total_shares")
                if row.get("float_shares") is not None:
                    ext["float_shares"] = row.get("float_shares")
                rows.append(
                    {
                        "symbol": symbol,
                        "code": str(row.get("code") or symbol[:6]),
                        "exchange": row.get("exchange") or symbol[-2:],
                        "region": row.get("region") or "CN",
                        "name": row.get("name"),
                        "type": row.get("type") or asset_type,
                        "ext": ext,
                    }
                )
            if rows:
                return rows, local_as_of
        return [], None

    @classmethod
    def _local_instruments(cls, asset_type: str) -> list[dict]:
        """本地 parquet 维表 → provider 标准行 (东财不可用时的只读兜底)。"""
        rows, _as_of = cls._local_instruments_with_meta(asset_type)
        return rows

    def _market_symbols(self) -> list[str]:
        # 优先读取现行 instruments.parquet; 仅当现行文件不存在或损坏/为空时才兼容旧 part.parquet。
        now = time.time()
        try:
            from app.config import settings

            candidates = self._local_instruments_candidates(settings.data_dir, "stock")
            for idx, inst_path in enumerate(candidates):
                if not inst_path.is_file():
                    continue
                try:
                    age_s = now - inst_path.stat().st_mtime
                except OSError:
                    continue
                if age_s >= 86400:
                    # 现行文件已过期时直接走在线刷新, 不再退回读旧 part.parquet。
                    if idx == 0:
                        break
                    continue
                try:
                    df = pl.read_parquet(inst_path, columns=["symbol"])
                    syms = [str(s) for s in df["symbol"].to_list() if s and _SYMBOL.fullmatch(str(s))]
                    if syms:
                        return list(dict.fromkeys(syms))
                except Exception:  # noqa: BLE001 — 现行文件损坏时允许尝试兼容文件
                    continue
        except Exception:  # noqa: BLE001 — 本地读取失败时回退原在线逻辑
            pass
        return [item["symbol"] for item in self.get_instruments()]

    def get_market_ranking(self, metric: str) -> list[dict]:
        """Read ranked stock quotes with the realtime dataset's amount/ratio units."""
        sort = {"amount": "amount", "turnover_rate": "turnoverratio"}[metric]
        try:
            payload = self._get(_SINA_LIST_URL, "https://vip.stock.finance.sina.com.cn/", {
                "page": 1, "num": 24, "sort": sort, "asc": 0, "node": _SINA_LIST_NODES["stock"],
            }).json()
        except ValueError as exc:
            raise ProviderRequestError("新浪行情榜返回了无效 JSON") from exc
        if not isinstance(payload, list):
            raise ProviderRequestError("新浪行情榜响应格式异常")
        candidates = {}
        for item in payload:
            ticker = str(item.get("symbol") or "").lower() if isinstance(item, dict) else ""
            symbol = f"{ticker[2:]}.{ticker[:2].upper()}"
            if _SYMBOL.fullmatch(symbol):
                candidates.setdefault(symbol, item)
        if not candidates:
            return []

        # 行情榜没有交易日期。用新浪同标的报价核对成交额后，才使用其交易日期。
        rows = []
        for quote in self._sina_realtime_rows(list(candidates)):
            item = candidates[quote["symbol"]]
            amount, quoted_amount = _number(item.get("amount")), quote.get("amount")
            stamp = quote.get("timestamp")
            if not stamp or amount is None or quoted_amount is None or amount <= 0 or abs(amount - quoted_amount) > 1:
                continue
            turnover = _number(item.get("turnoverratio"))
            change = _number(item.get("changepercent"))
            rows.append({
                **quote, "amount": amount,
                "turnover_rate": turnover / 100 if turnover is not None else None,
                "change_pct": change / 100 if change is not None else quote.get("change_pct"),
                "snapshot_date": datetime.fromtimestamp(stamp / 1000, _SHANGHAI).date(),
            })
        if not rows:
            return []
        latest = max(row["snapshot_date"] for row in rows)
        return [row for row in rows if row["snapshot_date"] == latest and (row.get(metric) or 0) > 0]

    def _quotes(self, symbols: list[str]) -> Iterator[tuple[str, list[str]]]:
        requested = {_ticker(symbol): symbol for symbol in _symbols(symbols)}
        tickers = list(requested)
        for index in range(0, len(tickers), _QUOTE_BATCH):
            batch = tickers[index : index + _QUOTE_BATCH]
            url = "https://qt.gtimg.cn/q=" + ",".join(batch)
            try:
                response = self._get(url, "https://gu.qq.com/", priority=True)
            except TypeError:
                # 兼容单测 monkeypatch 旧签名的 _get(url, referer)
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
        targets = _symbols(symbols)
        rows: dict[str, dict] = {}
        try:
            for symbol, fields in self._quotes(targets):
                row = _realtime_row(symbol, fields, asset_type)
                if row is not None:
                    rows[symbol] = row
        except ProviderRequestError as exc:
            logger.warning("腾讯实时行情请求失败, 回退新浪: %s", exc)
        missing = {symbol for symbol in targets if symbol not in rows or rows[symbol].get("timestamp") is None}
        if not missing:
            return list(rows.values())
        try:
            for row in self._sina_realtime_rows(sorted(missing), asset_type):
                symbol = row["symbol"]
                if symbol in missing and (symbol not in rows or row.get("timestamp") is not None):
                    rows[symbol] = row
        except ProviderRequestError as exc:
            logger.warning("新浪实时行情请求失败: %s", exc)
            return list(rows.values()) if rows else None
        return list(rows.values())

    def _sina_realtime_rows(self, symbols: list[str], asset_type: str = "stock") -> list[dict]:
        """新浪批量快照兜底 (hq.sinajs.cn, 400 只/批): 与腾讯行同形。

        成交量口径: 股票/ETF 按股返回 (÷100 为手), 指数本身已是手不换算。
        无换手率字段。
        """
        requested = {_ticker(symbol): symbol for symbol in _symbols(symbols)}
        tickers = list(requested)
        rows = []
        for index in range(0, len(tickers), _SINA_QUOTE_BATCH):
            batch = tickers[index : index + _SINA_QUOTE_BATCH]
            try:
                response = self._get(
                    _SINA_QUOTE_URL + ",".join(batch), "https://finance.sina.com.cn/", priority=True
                )
            except TypeError:
                response = self._get(
                    _SINA_QUOTE_URL + ",".join(batch), "https://finance.sina.com.cn/"
                )
            text = response.content.decode("gb18030", errors="replace")
            for ticker, raw in _SINA_QUOTE_ROW.findall(text):
                fields = raw.split(",")
                if ticker not in batch or len(fields) < 32:
                    continue
                price = _number(fields[3])
                prev_close = _number(fields[2])
                if price is None or price <= 0:
                    continue
                try:
                    stamp = datetime.strptime(
                        f"{fields[30]} {fields[31]}", "%Y-%m-%d %H:%M:%S"
                    ).replace(tzinfo=_SHANGHAI)
                    timestamp = int(stamp.timestamp() * 1000)
                except ValueError:
                    timestamp = None
                volume = _number(fields[8])
                rows.append(
                    {
                        "symbol": requested[ticker],
                        "name": fields[0] or None,
                        "last_price": price,
                        "prev_close": prev_close,
                        "open": _number(fields[1]),
                        "high": _number(fields[4]),
                        "low": _number(fields[5]),
                        "volume": (
                            volume if asset_type == "index" or volume is None else volume / 100
                        ),
                        "amount": _number(fields[9]),
                        "change_amount": price - prev_close if prev_close else None,
                        "change_pct": price / prev_close - 1 if prev_close else None,
                        "turnover_rate": None,
                        "timestamp": timestamp,
                    }
                )
        return rows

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

    def _intraday_frame(self, symbol: str, count: int) -> pl.DataFrame:
        """当日 1 分钟K: 腾讯 mkline 为主 (真实 OHLCV), 东财 trends2 兜底 (带成交额)。"""
        frame = self._tencent_intraday_frame(symbol)
        if frame.is_empty():
            frame = self._eastmoney_intraday_frame(symbol)
        if count and count > 0 and frame.height > count:
            frame = frame.tail(count)
        return frame

    def _tencent_intraday_frame(self, symbol: str) -> pl.DataFrame:
        """腾讯 mkline: 返回 [时间, 开, 收, 高, 低, 量, ...] 的真实分钟K。

        成交量口径: 主板/创业板按手, 科创板按股 (与实时快照一致) —— 库内统一为手。
        接口不带成交额, amount 置空 (分钟数据集契约允许 amount 为空)。
        """
        ticker = _ticker(symbol)
        response = self._get(
            _MINUTE_KLINE_URL,
            "https://gu.qq.com/",
            {"param": f"{ticker},m1,,320"},
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderRequestError("腾讯分钟K返回了无效 JSON") from exc
        data = payload.get("data") if isinstance(payload, dict) else None
        node = data.get(ticker) if isinstance(data, dict) else None
        bars = node.get("m1") if isinstance(node, dict) else None
        bars = bars if isinstance(bars, list) else []
        today = datetime.now(_SHANGHAI).date()
        star = symbol.startswith(("688", "689"))
        rows = []
        for bar in bars:
            if not isinstance(bar, list) or len(bar) < 6:
                continue
            try:
                moment = datetime.strptime(str(bar[0]), "%Y%m%d%H%M")
            except ValueError as exc:
                raise ProviderRequestError(f"腾讯 {symbol} 分钟时间格式异常") from exc
            if moment.date() != today:
                continue
            values = [_number(value) for value in bar[1:6]]
            if any(value is None for value in values) or min(values[:4]) <= 0:
                continue  # 停牌/无成交分钟
            open_, close_, high_, low_, volume = values
            if high_ < max(open_, close_) or low_ > min(open_, close_):
                continue
            rows.append(
                {
                    "symbol": symbol,
                    "datetime": moment,
                    "open": open_,
                    "high": high_,
                    "low": low_,
                    "close": close_,
                    "volume": volume / 100 if star else volume,
                    "amount": None,
                }
            )
        if not rows:
            return pl.DataFrame()
        # 腾讯不带成交额: 显式保持 Float64 空列, 避免全空帧落成 Null dtype,
        # 与既有分区 (东财/宝思源带 amount) 合并时口径一致。
        return pl.DataFrame(rows, infer_schema_length=None).with_columns(
            pl.col("amount").cast(pl.Float64)
        )

    def _eastmoney_intraday_frame(self, symbol: str) -> pl.DataFrame:
        """东财 trends2: 当日逐分钟 OHLCV + 成交额 (未复权)。"""
        secid = f"{int(symbol.endswith('.SH'))}.{symbol[:6]}"
        payload = self._eastmoney(
            _TRENDS_URL,
            {
                "secid": secid,
                "fields1": "f1,f2,f3,f4,f5,f6,f7,f8",
                "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
                "ndays": 1,
                "iscr": 0,
            },
            channel="kline",
        ).get("data") or {}
        if not isinstance(payload, dict) or payload.get("code") != symbol[:6]:
            return pl.DataFrame()
        rows = []
        try:
            for raw in payload.get("trends") or []:
                stamp, open_, close, high, low, volume, amount = raw.split(",")[:7]
                moment = datetime.strptime(stamp, "%Y-%m-%d %H:%M")
                values = [_number(value) for value in (open_, high, low, close, volume, amount)]
                if any(value is None for value in values) or min(values[:4]) <= 0:
                    continue
                rows.append(
                    {
                        "symbol": symbol,
                        "datetime": moment,
                        "open": values[0],
                        "high": values[1],
                        "low": values[2],
                        "close": values[3],
                        "volume": values[4],
                        "amount": values[5],
                    }
                )
        except (ValueError, TypeError) as exc:
            raise ProviderRequestError(f"东方财富 {symbol} 分时结构异常") from exc
        return pl.DataFrame(rows, infer_schema_length=None) if rows else pl.DataFrame()

    def get_intraday_batch(
        self, symbols, count: int = 300, asset_type: str = "stock"
    ) -> pl.DataFrame:
        """全市场当日 1 分钟K: 东财 trends2 逐只拉取 + 有界并发。

        免费公开源没有批量分时端点, 一轮请求数等于标的数; 单只失败跳过,
        不阻断整轮 (停牌/退市/限流都不应让全市场落盘整体失败)。
        """
        if asset_type != "stock":
            return pl.DataFrame()
        targets = _symbols(symbols)
        if not targets:
            return pl.DataFrame()

        def _fetch(symbol: str) -> pl.DataFrame:
            try:
                return self._intraday_frame(symbol, count)
            except (ProviderRequestError, KeyError, TypeError, ValueError) as exc:
                logger.debug("分时拉取失败 %s: %s", symbol, exc)
                return pl.DataFrame()

        frames = []
        with ThreadPoolExecutor(max_workers=_FULL_MINUTE_WORKERS) as pool:
            for frame in pool.map(_fetch, targets):
                if not frame.is_empty():
                    frames.append(frame)
        if not frames:
            return pl.DataFrame()
        return pl.concat(frames, how="vertical_relaxed")

    def _bars(
        self, symbol: str, period: int, start: datetime | None, end: datetime | None
    ) -> list[dict]:
        """K 线取数: 腾讯 → 新浪 → 东财 (熔断)。

        免费源优先: 东财被封/限流时不再让每个请求先吃一次失败; 两个免费源
        互相独立 (腾讯 ifzq / 新浪 money.finance), 单家限流不影响可用性。
        每家都按自身覆盖窗口判断, 长历史不会静默返回残缺数据。
        """
        beijing_50_daily = symbol == "899050.BJ" and period == 101
        if beijing_50_daily:
            # 腾讯的北证 50 日线只给当天快照，历史看板需要已收盘的行情。
            sources = [("东方财富", self._eastmoney_bars, None), ("新浪", self._sina_bars, self._sina_covers)]
        else:
            sources = [("腾讯", self._tencent_bars, self._tencent_covers)]
            if period in (101, 5, 15, 30, 60):
                sources.append(("新浪", self._sina_bars, self._sina_covers))
            sources.append(("东方财富", self._eastmoney_bars, None))

        errors: list[ProviderRequestError] = []
        empty = False
        for name, fetch, covers in sources:
            if covers is not None and not covers(period, start):
                continue
            try:
                rows = fetch(symbol, period, start, end)
                if rows:
                    return rows
                empty = True
            except ProviderRequestError as exc:
                errors.append(exc)
                if name != "东方财富":
                    logger.warning("%s K线不可用 (%s), 尝试下一个源: %s", name, symbol, exc)
        if empty:
            return []
        if (
            period == 101
            and not beijing_50_daily
            and start is not None
            and not self._tencent_covers(101, start)
            and errors
        ):
            # 长历史日K在东财不可用时，按 600 自然日分片走腾讯 newfqkline 拉取并去重合并。
            try:
                rows = self._tencent_daily_chunked(symbol, start, end)
            except ProviderRequestError as exc:
                errors.append(exc)
            else:
                if rows:
                    return rows
        if errors:
            raise errors[-1]
        raise ProviderRequestError(f"{symbol} 无覆盖该窗口的免费 K 线源")

    def _tencent_daily_chunked(
        self, symbol: str, start: datetime, end: datetime | None
    ) -> list[dict]:
        """将长区间日K拆为 ≤600 自然日的子窗口，经腾讯接口分段补齐并按日期升序去重。"""
        eff_end = end or datetime.now(_SHANGHAI).replace(tzinfo=None)
        if start > eff_end:
            return []
        by_date: dict[date, dict] = {}
        cur = start
        while cur <= eff_end:
            chunk_end = min(
                cur + timedelta(days=_TENCENT_CHUNK_CALENDAR_DAYS - 1, hours=23, minutes=59, seconds=59),
                eff_end,
            )
            chunk_rows = self._tencent_bars(symbol, 101, cur, chunk_end)
            for row in chunk_rows:
                by_date[row["date"]] = row
            cur = datetime.combine(chunk_end.date() + timedelta(days=1), datetime.min.time())
        return [by_date[d] for d in sorted(by_date)]

    @staticmethod
    def _sina_covers(period: int, start: datetime | None) -> bool:
        """新浪单次最多 1023 根: 日K ~4 年; 5m ~21 天, 30m ~127 天。"""
        if start is None:
            return True
        span_days = (datetime.now(_SHANGHAI).date() - start.date()).days
        if period == 101:
            return span_days <= 1400
        bars_per_day = 240 // period
        return span_days <= int(1023 / max(bars_per_day, 1)) - 1

    def _sina_bars(
        self, symbol: str, period: int, start: datetime | None, end: datetime | None
    ) -> list[dict]:
        """新浪 K 线: 不复权原始价, 成交量按股返回 (统一 ÷100 为手)。"""
        ticker = _ticker(symbol)
        if period not in (101, 5, 15, 30, 60):
            raise ProviderRequestError(f"新浪 K 线不支持周期 {period}")
        scale = 240 if period == 101 else period
        response = self._get(
            _SINA_KLINE_URL,
            "https://finance.sina.com.cn/",
            {"symbol": ticker, "scale": scale, "ma": "no", "datalen": 1023},
        )
        text = response.text.strip()
        if not text or text == "null":
            return []
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderRequestError("新浪 K 线返回了无效 JSON") from exc
        if not isinstance(data, list):
            raise ProviderRequestError("新浪 K 线响应结构异常")
        rows = []
        for item in data:
            if not isinstance(item, dict):
                continue
            raw_day = str(item.get("day") or "")
            try:
                moment = (
                    datetime.strptime(raw_day, "%Y-%m-%d")
                    if period == 101
                    else datetime.strptime(raw_day, "%Y-%m-%d %H:%M:%S")
                )
            except ValueError as exc:
                raise ProviderRequestError(f"新浪 {symbol} K 线时间格式异常") from exc
            if (start and moment < start) or (end and moment > end):
                continue
            values = [_number(item.get(key)) for key in ("open", "high", "low", "close", "volume")]
            if any(value is None for value in values) or min(values[:4]) <= 0:
                continue
            open_, high_, low_, close_, volume = values
            if high_ < max(open_, close_) or low_ > min(open_, close_):
                continue
            rows.append(
                {
                    "symbol": symbol,
                    **({"date": moment.date()} if period == 101 else {"datetime": moment}),
                    "open": open_,
                    "high": high_,
                    "low": low_,
                    "close": close_,
                    "volume": volume / 100,
                    "amount": None,
                }
            )
        return rows

    @staticmethod
    def _tencent_covers(period: int, start: datetime | None) -> bool:
        """腾讯只保留近期 K 线: 日K ~640 根、分钟 ~320 根。

        超出窗口的长历史回补不得静默用腾讯残缺数据, 直接抛出原始错误 (fail-closed)。
        """
        if start is None:
            return True
        span_days = (datetime.now(_SHANGHAI).date() - start.date()).days
        return span_days <= _TENCENT_DAILY_LIMIT if period == 101 else span_days <= 5

    def _tencent_bars(
        self, symbol: str, period: int, start: datetime | None, end: datetime | None
    ) -> list[dict]:
        """腾讯 K 线兜底: 日K 走 newfqkline 不复权 (含第 9 列成交额, 万元 × 10_000 转为元); 分钟仍走 mkline。

        成交量口径与本地库一致: 主板/创业板/ETF 为手, 科创板为股 (除以 100)。
        """
        ticker = _ticker(symbol)
        star = symbol.startswith(("688", "689"))
        daily = period == 101
        if daily:
            count = _TENCENT_DAILY_LIMIT
            if start is not None:
                # 用距最新交易日的日历跨度限制条数，返回后仍按请求区间过滤。
                span = (datetime.now(_SHANGHAI).date() - start.date()).days + 1
                count = max(1, min(count, span))
            first = start.date().isoformat() if start else ""
            last = end.date().isoformat() if end else ""
            response = self._get(
                _TENCENT_DAILY_URL, "https://gu.qq.com/", {"param": f"{ticker},day,{first},{last},{count},"}
            )
            key = "day"
        else:
            if period not in _FREQUENCIES.values():
                raise ProviderRequestError(f"腾讯 K 线不支持周期 {period}")
            response = self._get(
                _MINUTE_KLINE_URL, "https://gu.qq.com/", {"param": f"{ticker},m{period},,320"}
            )
            key = f"m{period}"
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderRequestError("腾讯 K 线返回了无效 JSON") from exc
        data = payload.get("data") if isinstance(payload, dict) else None
        node = data.get(ticker) if isinstance(data, dict) else None
        bars = node.get(key) if isinstance(node, dict) else None
        bars = bars if isinstance(bars, list) else []
        rows = []
        for bar in bars:
            if not isinstance(bar, list) or len(bar) < 6:
                continue
            try:
                if daily:
                    moment = datetime.combine(
                        datetime.strptime(str(bar[0]), "%Y-%m-%d").date(),
                        datetime.min.time(),
                    )
                else:
                    moment = datetime.strptime(str(bar[0]), "%Y%m%d%H%M")
            except ValueError as exc:
                raise ProviderRequestError(f"腾讯 {symbol} K 线时间格式异常") from exc
            if (start and moment < start) or (end and moment > end):
                continue
            values = [_number(value) for value in bar[1:6]]
            if any(value is None for value in values) or min(values[:4]) <= 0:
                continue
            open_, close_, high_, low_, volume = values
            if high_ < max(open_, close_) or low_ > min(open_, close_):
                continue
            amount_wan = _number(bar[8]) if daily and len(bar) >= 9 else None
            amount = amount_wan * 10_000.0 if amount_wan is not None and amount_wan > 0 else None
            rows.append(
                {
                    "symbol": symbol,
                    **({"date": moment.date()} if daily else {"datetime": moment}),
                    "open": open_,
                    "high": high_,
                    "low": low_,
                    "close": close_,
                    "volume": volume / 100 if star else volume,
                    "amount": amount,
                }
            )
        return rows

    def _eastmoney_bars(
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
            channel="kline",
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

    def _fetch_bar_with_retry(
        self, symbol: str, period: int, start: datetime | None, end: datetime | None
    ) -> list[dict] | ProviderRequestError:
        aimd = getattr(self, "_kline_aimd", None)
        t0 = time.perf_counter()
        try:
            rows = self._bars(symbol, period, start, end)
            if aimd is not None:
                aimd.record_success("kline_batch", (time.perf_counter() - t0) * 1000)
            return rows
        except ProviderRequestError as exc:
            delay = 0.0
            if aimd is not None:
                delay = aimd.record_error(
                    "kline_batch", (time.perf_counter() - t0) * 1000, rate_limited=True
                )
            if delay > 0:
                time.sleep(min(delay, 0.25))
            try:
                rows = self._bars(symbol, period, start, end)
                if aimd is not None:
                    aimd.record_success("kline_batch", (time.perf_counter() - t0) * 1000)
                return rows
            except ProviderRequestError:
                return exc

    def _iter_bars(
        self, symbols, period, start_time, end_time, on_chunk_done
    ) -> Iterator[pl.DataFrame]:
        start, end = _wall_clock(start_time), _wall_clock(end_time)
        targets = _symbols(symbols)
        if len(targets) <= 1:
            rows = []
            for index, symbol in enumerate(targets, 1):
                rows.extend(self._bars(symbol, period, start, end))
                if on_chunk_done:
                    on_chunk_done(index, len(targets))
                yield pl.DataFrame(rows, infer_schema_length=None)
                rows = []
            return

        completed = 0
        aimd = getattr(self, "_kline_aimd", None)
        for offset in range(0, len(targets), _DAILY_STREAM_CHUNK):
            chunk = targets[offset : offset + _DAILY_STREAM_CHUNK]
            workers = max(1, min(len(chunk), aimd.current_workers if aimd is not None else _DAILY_KLINE_WORKERS))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                results = list(
                    pool.map(lambda sym: self._fetch_bar_with_retry(sym, period, start, end), chunk)
                )
            rows: list[dict] = []
            first_error: ProviderRequestError | None = None
            failed_syms: list[str] = []
            for symbol, result in zip(chunk, results, strict=True):
                completed += 1
                if isinstance(result, ProviderRequestError):
                    if first_error is None:
                        first_error = result
                    failed_syms.append(symbol)
                else:
                    rows.extend(result)
                if on_chunk_done:
                    on_chunk_done(completed, len(targets))
            if failed_syms:
                if len(failed_syms) == len(chunk) and first_error is not None:
                    raise first_error
                logger.warning(
                    "并发K线分块部分失败 (%d/%d), 跳过失败标的: %s",
                    len(failed_syms),
                    len(chunk),
                    failed_syms[:5],
                )
            yield pl.DataFrame(rows, infer_schema_length=None)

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

    def get_recent_minute_closes(self, symbol: str, day: date) -> dict:
        from app.plugins.public_cn.minute_closes import fetch_minute_closes

        return fetch_minute_closes(self._get, _ticker(symbol), day)

    def get_industry_minute_sessions(self, code: str, *, history: bool = True) -> dict:
        from app.plugins.public_cn.industry_minutes import fetch_industry_sessions

        return fetch_industry_sessions(self._get, code, history=history)

    def get_adj_factors(
        self, symbols, start_time, end_time, asset_type="stock", on_chunk_done=None
    ):
        if asset_type not in self.adj_factor_asset_types:
            return pl.DataFrame()
        dates = [_wall_clock(value) for value in (start_time, end_time)]
        start, end = (value.date() if value else None for value in dates)
        targets = _symbols(symbols)
        if asset_type == "stock" and len(targets) > 1:
            return self._bulk_stock_factors(targets, start, end, on_chunk_done)
        if asset_type == "etf" and len(targets) > 1:
            def _fetch_etf(symbol: str) -> list[dict]:
                events = self._fetch_factor_data(symbol)
                try:
                    return self._etf_factors(symbol, events, start, end)
                except (ValueError, KeyError, TypeError) as exc:
                    raise ProviderRequestError(f"新浪 {symbol} 除权因子结构异常") from exc

            rows: list[dict] = []
            with ThreadPoolExecutor(max_workers=min(len(targets), _STOCK_FACTOR_WORKERS)) as pool:
                for index, chunk_rows in enumerate(pool.map(_fetch_etf, targets), 1):
                    rows.extend(chunk_rows)
                    if on_chunk_done:
                        on_chunk_done(index, len(targets))
            return pl.DataFrame(rows)
        rows = []
        for index, symbol in enumerate(targets, 1):
            events = self._fetch_factor_data(symbol)
            if asset_type == "etf":
                try:
                    rows.extend(self._etf_factors(symbol, events, start, end))
                except (ValueError, KeyError, TypeError) as exc:
                    raise ProviderRequestError(f"新浪 {symbol} 除权因子结构异常") from exc
            else:
                rows.extend(_factor_events(symbol, events, start, end))
            if on_chunk_done:
                on_chunk_done(index, len(targets))
        return pl.DataFrame(rows)

    def _fetch_factor_data(self, symbol: str) -> list[dict]:
        ticker = _ticker(symbol)
        response = self._get(
            f"https://finance.sina.com.cn/realstock/company/{ticker}/hfq.js",
            "https://finance.sina.com.cn/",
        )
        try:
            prefix = f"var {ticker}hfq="
            body = response.text.lstrip()
            if not body.startswith(prefix):
                raise ValueError("missing factor response header")
            data, _ = json.JSONDecoder().raw_decode(body[len(prefix) :].lstrip())
            events = data["data"]
            if not isinstance(events, list):
                raise ValueError("invalid factor event list")
            return events
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderRequestError(f"新浪 {symbol} 除权因子结构异常") from exc

    def _stock_factor_history(self, symbol: str) -> list[dict] | ProviderRequestError:
        try:
            try:
                events = self._fetch_factor_data(symbol)
            except ProviderRequestError as exc:
                if not isinstance(exc.__cause__, httpx.TransportError):
                    raise
                events = self._fetch_factor_data(symbol)
            return _factor_events(symbol, events, None, None)
        except ProviderRequestError as exc:
            return exc

    def _bulk_stock_factors(self, targets, start, end, on_chunk_done) -> pl.DataFrame:
        today = datetime.now(_SHANGHAI).date()
        now = time.monotonic()
        day, expires, previous = self._stock_factor_retry
        if day != today or expires <= now:
            expires, previous = now + _STOCK_FACTOR_RETRY_SECONDS, {}
        histories = {symbol: previous[symbol] for symbol in targets if symbol in previous}
        pending = [symbol for symbol in targets if symbol not in histories]
        completed = len(histories)
        uncovered: list[tuple[str, ProviderRequestError]] = []
        with ThreadPoolExecutor(max_workers=_STOCK_FACTOR_WORKERS) as pool:
            for offset in range(0, len(pending), _FRAME_BATCH):
                batch = pending[offset : offset + _FRAME_BATCH]
                error = None
                for symbol, result in zip(batch, pool.map(self._stock_factor_history, batch), strict=True):
                    if isinstance(result, ProviderRequestError):
                        cause = result.__cause__
                        if (symbol.endswith(".BJ") and isinstance(cause, httpx.HTTPStatusError)
                                and cause.response.status_code == 404):
                            uncovered.append((symbol, result))
                        elif error is None:
                            error = result
                    else:
                        histories[symbol] = result
                    completed += 1
                    if on_chunk_done:
                        on_chunk_done(completed, len(targets))
                if error is not None:
                    # 保留短期、完整验证过的单股历史，重试时仅拉未完成的标的。
                    self._stock_factor_retry = (today, expires, histories)
                    raise error
        self._stock_factor_retry = (None, 0, {})
        if uncovered:
            if not histories:
                raise uncovered[0][1]
            logger.warning(
                "新浪未提供 %d/%d 只北交所标的的除权因子 (404)，沿用本地记录。样例：%s",
                len(uncovered), len(targets), [symbol for symbol, _ in uncovered[:10]],
            )
        rows = [
            row for symbol in targets for row in histories.get(symbol, [])
            if (start is None or row["trade_date"] >= start) and (end is None or row["trade_date"] <= end)
        ]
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
        if table == "dividends":
            return self._get_dividends(symbols, latest_only=latest_only)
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
        consecutive_batch_errors = 0
        mainfinadata_failures = 0
        for index in range(0, len(targets), _FRAME_BATCH):
            batch = targets[index : index + _FRAME_BATCH]
            selected: dict[str, set[date]] = {symbol: set() for symbol in batch}
            symbol_filter = ",".join(f'"{symbol}"' for symbol in batch)
            page = 1
            batch_ok = False
            if table == "metrics" and mainfinadata_failures >= 3:
                try:
                    fb = self._get_metrics_fallback_cpd(batch, limit=limit)
                except ProviderRequestError as exc:
                    fb = pl.DataFrame()
                    consecutive_batch_errors += 1
                    if len(targets) <= _FRAME_BATCH or consecutive_batch_errors >= 5:
                        raise exc
                    logger.warning(
                        "财务表 metrics 降级批次 %d/%d 失败 (连续 %d), 跳过继续: %s",
                        index // _FRAME_BATCH + 1,
                        (len(targets) + _FRAME_BATCH - 1) // _FRAME_BATCH,
                        consecutive_batch_errors, exc,
                    )
                if not fb.is_empty():
                    rows.extend(fb.to_dicts())
                    consecutive_batch_errors = 0
                continue
            while True:
                params = {
                    "reportName": report,
                    "columns": ",".join(columns),
                    "filter": f"(SECUCODE in ({symbol_filter}))",
                    "sortColumns": f"{period_field},SECUCODE,NOTICE_DATE",
                    "sortTypes": "-1,1,-1",
                    "pageNumber": page,
                    "pageSize": 250,
                }
                try:
                    result = self._eastmoney(_FINANCIAL_URL, params, finance=True).get("result")
                except ProviderRequestError:
                    time.sleep(0.5)
                    try:
                        result = self._eastmoney(_FINANCIAL_URL, params, finance=True).get("result")
                    except ProviderRequestError as exc:
                        if table == "metrics":
                            mainfinadata_failures += 1
                            # 东财 RPT_F10_FINANCE_MAINFINADATA 繁忙时降级到 RPT_LICO_FN_CPD，
                            # 仅替代当前批次并继续拉取后续批次，不得提前 return 丢掉全市场。
                            try:
                                fb = self._get_metrics_fallback_cpd(batch, limit=limit)
                            except ProviderRequestError:
                                fb = pl.DataFrame()
                            if not fb.is_empty():
                                rows.extend(fb.to_dicts())
                                batch_ok = True
                                break
                        consecutive_batch_errors += 1
                        if len(targets) <= _FRAME_BATCH or consecutive_batch_errors >= 5:
                            raise exc
                        logger.warning(
                            "财务表 %s 批次 %d/%d 失败 (连续 %d), 跳过继续: %s",
                            table, index // _FRAME_BATCH + 1,
                            (len(targets) + _FRAME_BATCH - 1) // _FRAME_BATCH,
                            consecutive_batch_errors, exc,
                        )
                        break
                if table == "metrics":
                    mainfinadata_failures = 0
                batch_ok = True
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
            if batch_ok:
                consecutive_batch_errors = 0
        return pl.DataFrame(rows, infer_schema_length=None)

    def _get_metrics_fallback_cpd(self, batch: list[str], *, limit: int = 8) -> pl.DataFrame:
        """业绩快报/主要指标降级源 (RPT_LICO_FN_CPD), 仅在主表繁忙报错时触发."""
        symbol_filter = ",".join(f'"{symbol}"' for symbol in batch)
        cpd_fields = {
            "BASIC_EPS": "eps_basic",
            "WEIGHTAVG_ROE": "roe",
            "BPS": "bps",
            "XSMLL": "gross_margin",
            "YSTZ": "revenue_yoy",
            "SJLTZ": "net_income_yoy",
            "TOTAL_OPERATE_INCOME": "revenue",
            "PARENT_NETPROFIT": "net_profit",
        }
        selected: dict[str, set[date]] = {symbol: set() for symbol in batch}
        rows = []
        page = 1
        while True:
            params = {
                "reportName": "RPT_LICO_FN_CPD",
                "columns": "SECUCODE,REPORTDATE,NOTICE_DATE,UPDATE_DATE," + ",".join(cpd_fields),
                "filter": f"(SECUCODE in ({symbol_filter}))",
                "sortColumns": "REPORTDATE,SECUCODE,NOTICE_DATE",
                "sortTypes": "-1,1,-1",
                "pageNumber": page,
                "pageSize": 250,
            }
            result = self._eastmoney(_FINANCIAL_URL, params, finance=True).get("result")
            if not result:
                break
            data = result.get("data") or []
            for item in data:
                symbol = item.get("SECUCODE")
                period = _iso_date(item.get("REPORTDATE"))
                notice = _iso_date(item.get("NOTICE_DATE"))
                if symbol not in selected or notice is None or period is None or notice < period:
                    continue
                if len(selected[symbol]) == limit or period in selected[symbol]:
                    continue
                update = _iso_date(item.get("UPDATE_DATE"))
                parsed = {key: _number(item.get(src)) for src, key in cpd_fields.items()}
                rev = parsed.get("revenue")
                net = parsed.get("net_profit")
                parsed["net_margin"] = (
                    (net / rev * 100.0)
                    if (rev is not None and rev > 0 and net is not None)
                    else None
                )
                rows.append(
                    {
                        "symbol": symbol,
                        "period_end": period.isoformat(),
                        "announce_date": max(notice, update or notice).isoformat(),
                        **parsed,
                    }
                )
                selected[symbol].add(period)
            pages = int(result.get("pages") or 1)
            if page >= pages or all(len(periods) == limit for periods in selected.values()):
                break
            page += 1
        return pl.DataFrame(rows, infer_schema_length=None)

    def _get_dividends(self, symbols, latest_only=False):
        """已实施现金分红 (东财 RPT_SHAREBONUS_DET).

        PRETAX_BONUS_RMB 口径为「每10股派现(元)」(如 10派256.00元 -> 256),
        统一换算为每股派现 cash_div_per_share = PRETAX_BONUS_RMB / 10.0。
        严格只取 ASSIGN_PROGRESS == '实施分配' 且已除权除息的行, 以除息日作为 announce_date (T+1生效)。
        """
        targets = _symbols(symbols)
        limit = 2 if latest_only else 16
        rows = []
        seen: set[tuple[str, str, str]] = set()
        consecutive_batch_errors = 0
        for index in range(0, len(targets), _FRAME_BATCH):
            batch = targets[index : index + _FRAME_BATCH]
            counts: dict[str, int] = {symbol: 0 for symbol in batch}
            symbol_filter = ",".join(f'"{symbol}"' for symbol in batch)
            page = 1
            batch_ok = False
            while True:
                params = {
                    "reportName": "RPT_SHAREBONUS_DET",
                    "columns": "SECUCODE,REPORT_DATE,EX_DIVIDEND_DATE,PRETAX_BONUS_RMB,ASSIGN_PROGRESS",
                    "filter": f"(SECUCODE in ({symbol_filter}))",
                    "sortColumns": "REPORT_DATE,SECUCODE,EX_DIVIDEND_DATE",
                    "sortTypes": "-1,1,-1",
                    "pageNumber": page,
                    "pageSize": 250,
                }
                try:
                    result = self._eastmoney(_FINANCIAL_URL, params, finance=True).get("result")
                except ProviderRequestError:
                    time.sleep(0.5)
                    try:
                        result = self._eastmoney(_FINANCIAL_URL, params, finance=True).get("result")
                    except ProviderRequestError as exc:
                        consecutive_batch_errors += 1
                        if len(targets) <= _FRAME_BATCH or consecutive_batch_errors >= 5:
                            raise exc
                        logger.warning(
                            "分红批次 %d/%d 失败 (连续 %d), 跳过继续: %s",
                            index // _FRAME_BATCH + 1,
                            (len(targets) + _FRAME_BATCH - 1) // _FRAME_BATCH,
                            consecutive_batch_errors, exc,
                        )
                        break
                batch_ok = True
                if not result:
                    break
                for item in result["data"]:
                    if item.get("ASSIGN_PROGRESS") != "实施分配":
                        continue
                    symbol = item.get("SECUCODE")
                    period = _iso_date(item.get("REPORT_DATE"))
                    ex_date = _iso_date(item.get("EX_DIVIDEND_DATE"))
                    pretax = _number(item.get("PRETAX_BONUS_RMB"))
                    if (
                        symbol not in counts
                        or period is None
                        or ex_date is None
                        or pretax is None
                        or pretax <= 0
                        or counts[symbol] >= limit
                    ):
                        continue
                    key = (symbol, period.isoformat(), ex_date.isoformat())
                    if key in seen:
                        continue
                    seen.add(key)
                    rows.append({
                        "symbol": symbol,
                        "period_end": period.isoformat(),
                        "announce_date": ex_date.isoformat(),
                        "cash_div_per_share": pretax / 10.0,
                    })
                    counts[symbol] += 1
                if page >= result["pages"] or all(c >= limit for c in counts.values()):
                    break
                page += 1
            if batch_ok:
                consecutive_batch_errors = 0
        return pl.DataFrame(rows, infer_schema_length=None)

    def test_dataset(self, dataset: str, symbols: list[str] | None = None) -> dict:
        targets = symbols or ["600519.SH"]
        if dataset == "daily":
            end = datetime.now(_SHANGHAI)
            frame = self.get_daily(targets, end - timedelta(days=10), end)
        elif dataset == "minute":
            frame = self.get_minute(targets, None, None)
        elif dataset == "full_minute":
            frame = self.get_intraday_batch(targets[:3])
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
