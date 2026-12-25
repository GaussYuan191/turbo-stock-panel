"""主要指数的清单、历史行情与同步。"""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, timedelta
from typing import Annotated

import polars as pl
from fastapi import APIRouter, HTTPException, Query, Request

from app.data_providers import custom
from app.market_time import cn_now, cn_today
from app.services import daily_bootstrap, index_sync, kline_sync, preferences, trading_day
from app.services.index_const import INDEX_PAGE_NAMES
from app.tickflow.capabilities import Cap

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/index", tags=["index"])

# 指数分钟结果进程内缓存: 吸收板块切换卡片/指数页轮询与重挂载的重复请求
_INDEX_MINUTE_CACHE_TTL = 10.0
_INDEX_MINUTE_CACHE_MAX = 32
_index_minute_cache: dict[tuple, tuple[float, pl.DataFrame, str]] = {}
_index_minute_cache_lock = threading.Lock()


@router.get("/catalog")
def index_catalog():
    return {"rows": [{"symbol": symbol, "name": name, "asset_type": "index"}
                     for symbol, name in INDEX_PAGE_NAMES.items()]}


def _index_info(repo, symbol: str) -> dict:
    df = repo.get_index_instruments()
    if df.is_empty() or "symbol" not in df.columns:
        return {}
    hit = df.filter(pl.col("symbol") == symbol).head(1)
    if hit.is_empty():
        return {}
    return hit.to_dicts()[0]



@router.get("/daily")
def get_index_daily(
    request: Request,
    symbol: str = Query(..., description="指数代码, 如 000001.SH"),
    days: int = Query(120, ge=10, le=2000),
    start_date: str | None = Query(None, description="起始日期 YYYY-MM-DD, 优先于 days"),
    end_date: str | None = Query(None, description="截止日期 YYYY-MM-DD, 默认今天"),
):
    """读取指数日 K。指数数据使用独立 kline_index_* parquet。"""
    repo = request.app.state.repo
    # 未传 end_date 时用北京今天。实时注入只在内存缓存命中时补当日 K,
    # 缓存冷时 parquet 当日行能否进结果取决于这个窗口右端。
    end = date.fromisoformat(end_date) if end_date else cn_today()
    start = date.fromisoformat(start_date) if start_date else end - timedelta(days=days)
    info = _index_info(repo, symbol)

    df = repo.get_index_daily(symbol, start, end)
    if not df.is_empty() and not daily_bootstrap.needs_history(repo, symbol, "index", df, start, end):
        from app.api.kline import _maybe_inject_live_candle
        rows = _maybe_inject_live_candle(request, symbol, df.to_dicts(), "index")
        return {"symbol": symbol, "name": info.get("name"), "index_info": info, "rows": rows, "source": "index_enriched"}

    try:
        history = daily_bootstrap.ensure_history(
            repo, request.app.state.capabilities, symbol, "index", start, end,
        )
    except kline_sync.DailySourceUnavailableError:
        history = df
    except Exception as e:
        logger.warning("指数日K补齐失败 (%s): %s", symbol, e)
        if not df.is_empty():
            from app.api.kline import _maybe_inject_live_candle
            rows = _maybe_inject_live_candle(request, symbol, df.to_dicts(), "index")
            return {"symbol": symbol, "name": info.get("name"), "index_info": info, "rows": rows, "source": "index_enriched"}
        raise HTTPException(status_code=502, detail="当前数据源未能补齐指数日K") from e
    if history.is_empty() and not df.is_empty():
        history = df
    if not history.is_empty():
        from app.api.kline import _maybe_inject_live_candle
        rows = _maybe_inject_live_candle(request, symbol, history.to_dicts(), "index")
        return {"symbol": symbol, "name": info.get("name"), "index_info": info, "rows": rows, "source": "live" if history.height > df.height else "index_enriched"}
    return {"symbol": symbol, "name": info.get("name"), "index_info": info, "rows": [], "source": "none"}


@router.get("/minute")
def get_index_minute(
    request: Request,
    symbol: str = Query(..., description="指数代码, 如 000001.SH"),
    trade_date: Annotated[date | None, Query(alias="date", description="交易日期，休市时默认最近本地指数交易日")] = None,
):
    """实时读取指数分钟 K。不写入股票分钟 parquet。

    历史深度由当前分钟源决定, 显式日期不会因空数据而替换。
    未指定日期且确认休市时使用最近本地指数日 K 的日期。
    结果带 10s 进程内缓存, 不同指数、日期和分钟源分别缓存。
    """
    repo = request.app.state.repo
    capset = request.app.state.capabilities
    info = _index_info(repo, symbol)
    today = cn_today()
    day = trade_date or today
    if trade_date is None and trading_day.is_trading_day() is False:
        daily = repo.get_index_daily(symbol, today - timedelta(days=366), today, columns=["date"])
        if not daily.is_empty():
            day = daily["date"].max() or today
    if day > today:
        return {
            "symbol": symbol,
            "name": info.get("name"),
            "index_info": info,
            "date": str(day),
            "rows": [],
            "source": "future",
        }
    source = kline_sync._selected_minute_provider_name()
    cache_key = (symbol, day, source, kline_sync.minute_source_stamp())
    now = time.monotonic()
    with _index_minute_cache_lock:
        hit = _index_minute_cache.get(cache_key)
    if hit is not None and now - hit[0] < _INDEX_MINUTE_CACHE_TTL:
        df, frequency = hit[1:]
    else:
        frequency = "1m"
        df = kline_sync.fetch_minute_single(symbol, day, asset_type="index", capset=capset)
        if df.is_empty() and day < today:
            fallback = kline_sync.historical_minute_chart_frequency("index")
            if fallback:
                df = kline_sync.fetch_minute_single(symbol, day, asset_type="index", capset=capset, freq=fallback)
                if not df.is_empty():
                    frequency = fallback
        with _index_minute_cache_lock:
            _index_minute_cache[cache_key] = (time.monotonic(), df, frequency)
            while len(_index_minute_cache) > _INDEX_MINUTE_CACHE_MAX:
                oldest = min(_index_minute_cache, key=lambda k: _index_minute_cache[k][0])
                del _index_minute_cache[oldest]
    return {
        "symbol": symbol,
        "name": info.get("name"),
        "index_info": info,
        "date": str(day),
        "rows": df.to_dicts(),
        "frequency": frequency,
        "source": "live" if not df.is_empty() else "none",
    }


@router.post("/sync_instruments")
def sync_index_instruments(request: Request):
    """同步 CN_Index 指数标的列表。"""
    repo = request.app.state.repo
    count = index_sync.sync_index_instruments(repo)
    return {"status": "ok", "count": count}


@router.post("/sync_daily")
def sync_index_daily(
    request: Request,
    days: int = Query(365, ge=30, le=5000),
    symbols: str | None = Query(None, description="可选逗号分隔指数代码，默认同步核心指数"),
):
    """同步指数日K到独立 parquet。"""
    repo = request.app.state.repo
    capset = request.app.state.capabilities
    provider = preferences.get_daily_data_provider()
    if not custom.provider_has_dataset(provider, "daily") and not capset.has(Cap.KLINE_DAILY_BATCH):
        raise HTTPException(status_code=403, detail="当前数据源不支持指数日K同步")
    end = cn_now()
    start = end - timedelta(days=days)
    if symbols is not None:
        target_symbols = [s.strip() for s in symbols.split(",") if s.strip()]
        if not target_symbols:
            raise HTTPException(status_code=400, detail="未提供有效指数代码")
    else:
        target_symbols = list(INDEX_PAGE_NAMES)
    rows = index_sync.sync_and_persist_index_daily(
        repo, capset, start_date=start, end_date=end, symbols_override=target_symbols,
    )
    if not rows:
        raise HTTPException(status_code=502, detail="当前数据源未返回主要指数日K")
    return {"status": "ok", "index_count": len(target_symbols), "rows_written": rows}
