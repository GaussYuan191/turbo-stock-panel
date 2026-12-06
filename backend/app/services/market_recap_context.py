"""AI 大盘复盘多时段上下文装配与格式化。

统一封装:
  1. 5 个标准交易时段注册表 (09:26 盘前 / 10:00 早盘 / 12:55 午盘 / 14:30 尾盘 / 16:00 盘后)
  2. 外围市场走势 (美股 / 港股 / 日韩 / 黄金 / 原油; 历史日期严格不回填当日实时外围)
  3. 实时财经快讯按时段与自选标的相关性筛选 (委托给 market_news)
  4. 自选股联动 (按分组或全部分组读取最新/指定历史日行情并标注快讯提及)
  5. 盘中成交额 U 型分布折算全天预估成交额 (避免 10:00 / 12:55 / 14:30 被误判为缩量)
  6. 日内与跨日复盘预期脉络串联 (前序时段预期 → 本时段验证)
"""
from __future__ import annotations

import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from datetime import time as dt_time
from typing import Any

import polars as pl

from app.market_time import CN_TZ, cn_now, cn_today
from app.services import market_news, market_recap_reports, trading_day, watchlist
from app.services.quote_freshness import QuoteFreshness
from app.services.screener import ScreenerService
from app.services.watchlist_quotes import read_symbol_quotes

logger = logging.getLogger(__name__)

# ================================================================
# 1. 标准复盘时段定义 (前后端/调度器单一权威)
# ================================================================

REVIEW_SLOTS: tuple[dict[str, Any], ...] = (
    {
        "id": "pre_open",
        "label": "盘前竞价",
        "short": "盘前",
        "default_hour": 9,
        "default_minute": 26,
        "default_time": "09:26",
        "description": "外围映射 + 隔夜/盘前快讯 + 竞价异动与昨日预期对照",
    },
    {
        "id": "morning",
        "label": "早盘定调",
        "short": "早盘",
        "default_hour": 10,
        "default_minute": 0,
        "default_time": "10:00",
        "description": "首半小时量能预估 + 开盘真主线辨识 + 外围/快讯与自选承接",
    },
    {
        "id": "midday",
        "label": "午盘前瞻",
        "short": "午盘",
        "default_hour": 12,
        "default_minute": 55,
        "default_time": "12:55",
        "description": "半日量能与轮动节奏 + 午间快讯与外围变化 + 午后关键位前瞻",
    },
    {
        "id": "late_session",
        "label": "尾盘决策",
        "short": "尾盘",
        "default_hour": 14,
        "default_minute": 30,
        "default_time": "14:30",
        "description": "全天格局定型 + 尾盘回流/兑现/炸板风险 + 自选共振核查",
    },
    {
        "id": "post_close",
        "label": "盘后总复盘",
        "short": "盘后",
        "default_hour": 16,
        "default_minute": 0,
        "default_time": "16:00",
        "description": "全天完整结构复盘 + 日内预期演变串联 + 龙虎榜/外围与明日观察要点",
    },
)

SLOT_META_BY_ID: dict[str, dict[str, Any]] = {s["id"]: dict(s) for s in REVIEW_SLOTS}
VALID_REVIEW_SLOTS: frozenset[str] = frozenset(SLOT_META_BY_ID)
SLOT_ORDER: dict[str, int] = {s["id"]: idx for idx, s in enumerate(REVIEW_SLOTS)}
INTRADAY_SLOTS: frozenset[str] = frozenset({"pre_open", "morning", "midday", "late_session"})

_GLOBAL_CACHE_TTL_S = 60.0
_GLOBAL_LOCK = threading.Lock()
_GLOBAL_CACHE_TS = 0.0
_GLOBAL_CACHE_DATA: dict[str, Any] | None = None

_BASIS_CACHE_TTL_S = 60.0
_BASIS_LOCK = threading.Lock()
_BASIS_CACHE_TS = 0.0
_BASIS_CACHE_DATA: dict[str, Any] | None = None

_FUTURES_BASIS_PAIRS: tuple[tuple[str, str, str, str], ...] = (
    ("IF", "沪深300", "nf_IF0", "sh000300"),
    ("IH", "上证50", "nf_IH0", "sh000016"),
    ("IC", "中证500", "nf_IC0", "sh000905"),
    ("IM", "中证1000", "nf_IM0", "sh000852"),
)

_CODE6_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")

# A 股经验日内累计成交额 U 型分布曲线: (已开盘交易分钟, 占全天总成交比例)
_INTRADAY_AMOUNT_CURVE: tuple[tuple[int, float], ...] = (
    (0, 0.00),
    (15, 0.15),
    (30, 0.26),
    (60, 0.42),
    (90, 0.51),
    (120, 0.60),
    (150, 0.69),
    (180, 0.78),
    (210, 0.88),
    (240, 1.00),
)


def reset_global_cache() -> None:
    """清空外围市场行情缓存 (主要供单元测试使用)。"""
    global _GLOBAL_CACHE_TS, _GLOBAL_CACHE_DATA
    with _GLOBAL_LOCK:
        _GLOBAL_CACHE_TS = 0.0
        _GLOBAL_CACHE_DATA = None


def reset_basis_cache() -> None:
    """清空股指期货基差缓存 (主要供单元测试使用)。"""
    global _BASIS_CACHE_TS, _BASIS_CACHE_DATA
    with _BASIS_LOCK:
        _BASIS_CACHE_TS = 0.0
        _BASIS_CACHE_DATA = None


def normalize_slot(slot: str | None, default: str = "post_close") -> str:
    if isinstance(slot, str) and slot in VALID_REVIEW_SLOTS:
        return slot
    return default


def get_slot_meta(slot: str | None) -> dict[str, Any]:
    return dict(SLOT_META_BY_ID[normalize_slot(slot)])


def recommend_slot(now: datetime | None = None) -> str:
    """按北京时间推荐当前最贴近交易节奏的复盘时段。"""
    cur = (now or cn_now()).astimezone(CN_TZ)
    if cur.weekday() >= 5:
        return "post_close"
    hm = cur.hour * 60 + cur.minute
    if hm < 9 * 60 + 50:
        return "pre_open"
    if hm < 11 * 60 + 25:
        return "morning"
    if hm < 14 * 60 + 15:
        return "midday"
    if hm < 15 * 60 + 25:
        return "late_session"
    return "post_close"


def _finite(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


# ================================================================
# 2. 外围市场走势
# ================================================================

def fetch_global_markets(*, as_of: date | None = None, refresh: bool = False) -> dict[str, Any]:
    """获取外围指数/商品实时表现 (change 单位: 百分点, 如 -1.25 表示 -1.25%)。

    历史日期 (as_of < cn_today()) 严格不回填当日实时外围, 避免未来函数污染复盘。
    """
    global _GLOBAL_CACHE_TS, _GLOBAL_CACHE_DATA
    now = cn_now()
    if as_of is not None and as_of < now.date():
        return {
            "items": [],
            "fetched_at": now.isoformat(timespec="seconds"),
            "error": "历史日期暂未归档外围实时切片",
            "historical": True,
        }

    now_mono = time.monotonic()
    if not refresh:
        with _GLOBAL_LOCK:
            if _GLOBAL_CACHE_DATA is not None and (now_mono - _GLOBAL_CACHE_TS) < _GLOBAL_CACHE_TTL_S:
                return {
                    **_GLOBAL_CACHE_DATA,
                    "items": [dict(x) for x in _GLOBAL_CACHE_DATA.get("items", [])],
                }

    from app.custom.market_context import sources as mc_sources

    rows: list[dict[str, Any]] = []
    errors: list[str] = []

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="recap-global") as pool:
        f_tx = pool.submit(mc_sources.global_quotes, True)
        f_sina = pool.submit(mc_sources.global_quotes, False)
        for label, fut in (("美港外围", f_tx), ("亚太商品", f_sina)):
            try:
                part = fut.result()
                if isinstance(part, list):
                    rows.extend(part)
            except Exception as exc:  # noqa: BLE001 — 单组外围源异常不影响另一组
                logger.warning("外围行情组 %s 获取失败: %s", label, exc)
                errors.append(f"{label}: {exc}")

    normalized: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        val = _finite(row.get("value"))
        chg = _finite(row.get("change"))
        if val is None and chg is None:
            continue
        normalized.append({
            "code": str(row.get("code") or ""),
            "name": str(row.get("name") or row.get("code") or ""),
            "market": str(row.get("market") or ""),
            "source": str(row.get("source") or ""),
            "value": val,
            "change": chg,
            "time": row.get("time"),
        })

    payload = {
        "items": normalized,
        "fetched_at": cn_now().isoformat(timespec="seconds"),
        "error": "; ".join(errors) if errors and not normalized else None,
        "historical": False,
    }
    with _GLOBAL_LOCK:
        _GLOBAL_CACHE_TS = time.monotonic()
        _GLOBAL_CACHE_DATA = {
            **payload,
            "items": [dict(x) for x in normalized],
        }
    return payload


def _parse_sina_hq_map(raw_text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for code, body in re.findall(r'hq_str_(\w+)="([^"]*)"', raw_text):
        out[code] = body.split(",")
    return out


def fetch_futures_basis(*, as_of: date | None = None, refresh: bool = False) -> dict[str, Any]:
    """获取四大股指期货主力(IF/IH/IC/IM)与对应现货指数基差 (fail-closed, 历史日零前瞻)。"""
    global _BASIS_CACHE_TS, _BASIS_CACHE_DATA
    now = cn_now()
    if as_of is not None and as_of < now.date():
        return {
            "items": [],
            "fetched_at": now.isoformat(timespec="seconds"),
            "error": "历史日期暂未归档期指基差切片",
            "historical": True,
        }

    now_mono = time.monotonic()
    if not refresh:
        with _BASIS_LOCK:
            if _BASIS_CACHE_DATA is not None and (now_mono - _BASIS_CACHE_TS) < _BASIS_CACHE_TTL_S:
                return {
                    **_BASIS_CACHE_DATA,
                    "items": [dict(x) for x in _BASIS_CACHE_DATA.get("items", [])],
                }

    codes = ",".join(c for _, _, fut_c, spot_c in _FUTURES_BASIS_PAIRS for c in (fut_c, spot_c))
    try:
        import httpx

        resp = httpx.get(
            f"https://hq.sinajs.cn/list={codes}",
            headers={"Referer": "https://finance.sina.com.cn/", "User-Agent": "Mozilla/5.0"},
            timeout=3.5,
        )
        resp.raise_for_status()
        fields = _parse_sina_hq_map(resp.content.decode("gb18030", errors="replace"))
        items: list[dict[str, Any]] = []
        for code, spot_name, fut_c, spot_c in _FUTURES_BASIS_PAIRS:
            f_parts = fields.get(fut_c) or []
            s_parts = fields.get(spot_c) or []
            fut_px = _finite(f_parts[3] if len(f_parts) > 3 else None) or _finite(f_parts[8] if len(f_parts) > 8 else None)
            spot_px = _finite(s_parts[3] if len(s_parts) > 3 else None) or _finite(s_parts[2] if len(s_parts) > 2 else None)
            if fut_px is None or fut_px <= 0 or spot_px is None or spot_px <= 0:
                continue
            basis = round(fut_px - spot_px, 2)
            basis_pct = round((fut_px - spot_px) / spot_px * 100, 3)
            items.append({
                "code": code,
                "spot_name": spot_name,
                "futures_price": round(fut_px, 2),
                "spot_price": round(spot_px, 2),
                "basis": basis,
                "basis_pct": basis_pct,
                "state": "升水" if basis > 0.01 else "贴水" if basis < -0.01 else "平水",
            })
        payload = {
            "items": items,
            "fetched_at": now.isoformat(timespec="seconds"),
            "error": None if items else "股指期货基差行情返回为空",
            "historical": False,
        }
    except Exception as exc:  # noqa: BLE001 — 期指基差采集失败安全降级, 不阻断主复盘
        logger.warning("获取股指期货基差失败(已降级): %s", exc)
        return {
            "items": [],
            "fetched_at": now.isoformat(timespec="seconds"),
            "error": f"基差行情暂不可用: {exc}",
            "historical": False,
        }

    with _BASIS_LOCK:
        _BASIS_CACHE_TS = time.monotonic()
        _BASIS_CACHE_DATA = {
            **payload,
            "items": [dict(x) for x in payload["items"]],
        }
    return payload


# ================================================================
# 3. 盘中量能折算 (防 AI 误判盘中缩量)
# ================================================================

def _elapsed_trading_minutes(clock: dt_time) -> int:
    hm = clock.hour * 60 + clock.minute
    open_am = 9 * 60 + 30
    close_am = 11 * 60 + 30
    open_pm = 13 * 60
    close_pm = 15 * 60
    if hm <= open_am:
        return 0
    if hm <= close_am:
        return hm - open_am
    if hm < open_pm:
        return 120
    if hm <= close_pm:
        return 120 + (hm - open_pm)
    return 240


def _cumulative_amount_weight(elapsed_minutes: int) -> float:
    if elapsed_minutes <= 0:
        return 0.0
    if elapsed_minutes >= 240:
        return 1.0
    pts = _INTRADAY_AMOUNT_CURVE
    for idx in range(1, len(pts)):
        x0, y0 = pts[idx - 1]
        x1, y1 = pts[idx]
        if elapsed_minutes <= x1:
            span = max(1, x1 - x0)
            return y0 + (y1 - y0) * ((elapsed_minutes - x0) / span)
    return 1.0


def compute_intraday_volume_context(
    total_amount_yuan: float | None,
    slot: str,
    as_of: date | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """计算盘中时段的累计成交额与按日内 U 型曲线折算的全天预估成交额。"""
    cur = (now or cn_now()).astimezone(CN_TZ)
    slot_id = normalize_slot(slot)
    amt_yi = round((_finite(total_amount_yuan) or 0.0) / 1e8, 1)

    is_today = as_of is None or as_of == cur.date()
    if not is_today or cur.weekday() >= 5:
        return {
            "is_intraday": False,
            "elapsed_minutes": 240 if slot_id != "pre_open" else 0,
            "cumulative_yi": amt_yi,
            "projected_yi": None,
            "progress_pct": None,
            "session_note": "全天已收盘或历史交易日口径",
        }

    clock = cur.time()
    if slot_id == "pre_open" or clock < dt_time(9, 30):
        return {
            "is_intraday": True,
            "elapsed_minutes": 0,
            "cumulative_yi": amt_yi,
            "projected_yi": None,
            "progress_pct": 0.0,
            "session_note": "盘前/集合竞价阶段 (09:30 正式开盘，当前两市总览额若为前日数据请勿当成今日缩量)",
        }

    if slot_id == "post_close" or clock >= dt_time(15, 0):
        return {
            "is_intraday": False,
            "elapsed_minutes": 240,
            "cumulative_yi": amt_yi,
            "projected_yi": amt_yi if amt_yi > 0 else None,
            "progress_pct": 100.0,
            "session_note": "今日已收盘，两市成交额为全天口径",
        }

    elapsed = _elapsed_trading_minutes(clock)
    weight = _cumulative_amount_weight(elapsed)
    projected_yi = round(amt_yi / weight, 1) if elapsed >= 5 and weight > 0 and amt_yi > 0 else None
    progress_pct = round(weight * 100, 1)
    return {
        "is_intraday": True,
        "elapsed_minutes": elapsed,
        "cumulative_yi": amt_yi,
        "projected_yi": projected_yi,
        "progress_pct": progress_pct,
        "session_note": (
            f"当前为盘中第 {elapsed}/240 分钟 (经验成交进度约 {progress_pct:.0f}%)"
            + (f"，按当前速率线性+U型曲线推算全天成交约 {projected_yi:.0f} 亿元" if projected_yi else "")
        ),
    }


# ================================================================
# 4. 自选股联动
# ================================================================

def build_watchlist_context(
    repo,
    quote_service=None,
    *,
    as_of: date | None = None,
    watchlist_group_id: str | None = None,
    news_items: list[dict[str, Any]] | None = None,
    max_symbols: int = 30,
) -> dict[str, Any]:
    """读取用户自选分组行情并标注快讯命中状态。

    注意口径 (CONTRIBUTING.md §3.1):
      read_symbol_quotes 与 enriched parquet 中的 change_pct 均为小数制 (0.0366 = 3.66%)，
      本模块显式 * 100 转换为 change_pct_points 供页面展示与 Prompt 拼接。
    """
    try:
        groups, selected_group_id, symbols = watchlist.read_quote_selection(watchlist_group_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取自选分组失败: %s", exc)
        return {
            "groups": [],
            "group_id": watchlist_group_id,
            "group_name": "全部自选",
            "total": 0,
            "up": 0,
            "down": 0,
            "flat": 0,
            "avg_change_pct": None,
            "items": [],
            "news_hits": 0,
        }

    group_name = "全部自选"
    if selected_group_id == "ungrouped":
        group_name = "未分组"
    elif selected_group_id:
        match = next((g for g in groups if g.get("id") == selected_group_id), None)
        if match:
            group_name = str(match.get("name") or "自选分组")

    sliced = symbols[:max_symbols]
    if not sliced or repo is None or not hasattr(repo, "get_index_symbol_set"):
        return {
            "groups": groups,
            "group_id": selected_group_id,
            "group_name": group_name,
            "total": len(symbols),
            "up": 0,
            "down": 0,
            "flat": 0,
            "avg_change_pct": None,
            "items": [],
            "news_hits": 0,
        }

    # 快讯 6 位股票代码索引
    news_hit_codes: dict[str, str] = {}
    for n in news_items or []:
        title = str(n.get("title") or "").strip()
        summary = str(n.get("summary") or "")
        for c in n.get("stocks") or []:
            news_hit_codes.setdefault(c, title)
        for sym in sliced:
            m = _CODE6_RE.search(sym)
            if m and m.group(1) in f"{title} {summary}":
                news_hit_codes.setdefault(m.group(1), title)

    svc = ScreenerService(repo)
    latest_d = svc.latest_date() if as_of is not None and hasattr(repo, "enriched_latest_date") else None
    use_historical = as_of is not None and latest_d is not None and as_of < latest_d

    raw_rows: list[dict[str, Any]] = []
    if use_historical:
        try:
            names = repo.get_name_map(sliced)
            df = svc._load_enriched_for_date(as_of)
            by_sym: dict[str, dict[str, Any]] = {}
            if not df.is_empty() and "symbol" in df.columns:
                cols = [c for c in ("symbol", "name", "raw_close", "close", "change_pct", "turnover_rate", "amount") if c in df.columns]
                sub = df.filter(pl.col("symbol").is_in(sliced)).select(cols)
                for r in sub.to_dicts():
                    by_sym[r["symbol"]] = r
            for sym in sliced:
                r = by_sym.get(sym, {})
                price = _finite(r.get("raw_close") or r.get("close"))
                ratio = _finite(r.get("change_pct"))
                raw_rows.append({
                    "symbol": sym,
                    "name": r.get("name") or names.get(sym),
                    "price": price,
                    "change_pct": ratio,
                    "turnover_rate": _finite(r.get("turnover_rate")),
                    "amount": _finite(r.get("amount")),
                    "quote_freshness": {"state": "historical", "data_date": as_of.isoformat()},
                })
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取历史日期 %s 自选快照失败: %s", as_of, exc)
    else:
        now = cn_now()
        freshness = QuoteFreshness(
            now=now,
            trading=trading_day.cached_verdict(now),
            enabled=bool(quote_service and getattr(quote_service, "_enabled", False)),
            paused=bool(quote_service and getattr(quote_service, "_paused", False)),
            interval=getattr(quote_service, "_interval", 6) if quote_service else 6,
        )
        try:
            qrows = read_symbol_quotes(repo, quote_service, sliced, freshness)
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取自选最新行情失败: %s", exc)
            qrows = []

        # 单次批量补充换手率/成交额
        extra_map: dict[str, dict[str, Any]] = {}
        try:
            stock_syms = [r["symbol"] for r in qrows if r.get("asset_type") == "stock"]
            if stock_syms:
                ef, _ = repo.get_enriched_latest(symbols=stock_syms, refresh=False)
                if not ef.is_empty():
                    cols = [c for c in ("symbol", "turnover_rate", "amount") if c in ef.columns]
                    for er in ef.select(cols).to_dicts():
                        extra_map[er["symbol"]] = er
        except Exception:  # noqa: BLE001 — 换手率仅作增强展示, 失败不阻断
            extra_map = {}

        for r in qrows:
            ex = extra_map.get(r["symbol"], {})
            raw_rows.append({
                **r,
                "turnover_rate": _finite(ex.get("turnover_rate")),
                "amount": _finite(ex.get("amount")),
            })

    items: list[dict[str, Any]] = []
    pct_points_list: list[float] = []
    up = down = flat = news_hits = 0

    for r in raw_rows:
        sym = str(r.get("symbol") or "")
        ratio = _finite(r.get("change_pct"))
        pct_pts = round(ratio * 100, 2) if ratio is not None else None
        if pct_pts is not None:
            pct_points_list.append(pct_pts)
            if pct_pts > 0.005:
                up += 1
            elif pct_pts < -0.005:
                down += 1
            else:
                flat += 1
        m = _CODE6_RE.search(sym)
        news_title = news_hit_codes.get(m.group(1)) if m else None
        if news_title:
            news_hits += 1
        items.append({
            "symbol": sym,
            "name": r.get("name") or sym,
            "asset_type": r.get("asset_type") or "stock",
            "price": _finite(r.get("price")),
            "change_pct": pct_pts,  # 已明确转为百分比点
            "turnover_rate": _finite(r.get("turnover_rate")),
            "amount": _finite(r.get("amount")),
            "news_title": news_title,
        })

    # 优先将有快讯提及与涨跌幅幅度最大的标的排在前面
    items.sort(
        key=lambda it: (
            1 if it.get("news_title") else 0,
            abs(it["change_pct"]) if it.get("change_pct") is not None else -1.0,
        ),
        reverse=True,
    )
    avg_chg = round(sum(pct_points_list) / len(pct_points_list), 2) if pct_points_list else None
    return {
        "groups": groups,
        "group_id": selected_group_id,
        "group_name": group_name,
        "total": len(symbols),
        "up": up,
        "down": down,
        "flat": flat,
        "avg_change_pct": avg_chg,
        "items": items,
        "news_hits": news_hits,
    }


# ================================================================
# 5. 前序复盘脉络串联 (日内前段 + 前一交易日盘后)
# ================================================================

def _excerpt_content(content: str, max_len: int = 220) -> str:
    if not content:
        return ""
    # 提取首段定调与末尾观察要点，压紧上下文 token
    lines = [ln.strip() for ln in content.splitlines() if ln.strip() and not ln.strip().startswith(">")]
    joined = " ".join(lines[:6])
    joined = re.sub(r"[#*`]+", "", joined)
    joined = re.sub(r"\s+", " ", joined).strip()
    if len(joined) > max_len:
        return joined[: max_len - 1].rstrip() + "…"
    return joined


def build_prior_chain(
    as_of: str | None,
    slot: str,
    reports: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """收集当前时段之前的预期脉络: 当日更早时段 + 上一交易日盘后总复盘。"""
    slot_id = normalize_slot(slot)
    target_order = SLOT_ORDER[slot_id]
    all_reports = reports if reports is not None else market_recap_reports.list_reports()
    if not all_reports:
        return []

    target_date = as_of or cn_today().isoformat()
    same_day: list[tuple[int, dict[str, Any]]] = []
    prev_post: dict[str, Any] | None = None

    for rep in all_reports:
        r_date = str(rep.get("as_of") or "")
        if not r_date:
            continue
        r_slot = normalize_slot(rep.get("slot"), default="post_close")
        r_order = SLOT_ORDER[r_slot]
        if r_date == target_date and r_order < target_order:
            same_day.append((r_order, rep))
        elif r_date < target_date:
            if prev_post is None:
                if r_slot == "post_close":
                    prev_post = rep
            else:
                prev_date = str(prev_post.get("as_of") or "")
                if r_date > prev_date and r_slot == "post_close":
                    prev_post = rep

    # 同一时段保留最新一条
    dedup_same_day: dict[int, dict[str, Any]] = {}
    for order, rep in same_day:
        if order not in dedup_same_day or str(rep.get("created_at") or "") > str(dedup_same_day[order].get("created_at") or ""):
            dedup_same_day[order] = rep

    chain: list[dict[str, Any]] = []
    if prev_post and (slot_id == "pre_open" or not dedup_same_day):
        r_slot = normalize_slot(prev_post.get("slot"), default="post_close")
        chain.append({
            "as_of": prev_post.get("as_of"),
            "slot": r_slot,
            "slot_label": get_slot_meta(r_slot)["label"],
            "summary": prev_post.get("summary") or "",
            "excerpt": _excerpt_content(prev_post.get("content") or ""),
        })

    for order in sorted(dedup_same_day):
        rep = dedup_same_day[order]
        r_slot = normalize_slot(rep.get("slot"), default="post_close")
        chain.append({
            "as_of": rep.get("as_of"),
            "slot": r_slot,
            "slot_label": get_slot_meta(r_slot)["label"],
            "summary": rep.get("summary") or "",
            "excerpt": _excerpt_content(rep.get("content") or ""),
        })

    return chain[-3:]


# ================================================================
# 6. 统一入口与 Prompt Markdown 格式化
# ================================================================

def build_recap_context_bundle(
    repo,
    quote_service=None,
    *,
    as_of: date | None = None,
    slot: str = "post_close",
    watchlist_group_id: str | None = None,
    include_watchlist: bool = True,
    refresh: bool = False,
    total_amount_yuan: float | None = None,
    resolved_as_of_str: str | None = None,
) -> dict[str, Any]:
    """一次并行装配外围行情、实时财经快讯、自选联动、量能折算与前序复盘脉络。"""
    slot_id = normalize_slot(slot)
    slot_meta = get_slot_meta(slot_id)
    global _GLOBAL_CACHE_TS, _GLOBAL_CACHE_DATA
    now = cn_now()
    rec_slot = recommend_slot(now)

    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="recap-ctx") as pool:
        f_global = pool.submit(fetch_global_markets, as_of=as_of, refresh=refresh)
        f_news = pool.submit(market_news.fetch_latest_news, refresh=refresh)
        f_basis = pool.submit(fetch_futures_basis, as_of=as_of, refresh=refresh)
        global_payload = f_global.result()
        news_payload = f_news.result()
        basis_payload = f_basis.result()

    # 先读自选名单用于快讯相关性加分
    wl_symbols_for_news: set[str] = set()
    if include_watchlist:
        try:
            _, _, syms = watchlist.read_quote_selection(watchlist_group_id)
            wl_symbols_for_news = set(syms[:30])
        except Exception:  # noqa: BLE001
            wl_symbols_for_news = set()

    selected_news = market_news.select_news_for_slot(
        news_payload.get("items") or [],
        slot=slot_id,
        as_of=as_of,
        watchlist_symbols=wl_symbols_for_news,
        limit=12,
    )

    wl_context = (
        build_watchlist_context(
            repo,
            quote_service,
            as_of=as_of,
            watchlist_group_id=watchlist_group_id,
            news_items=selected_news,
        )
        if include_watchlist
        else {
            "groups": [],
            "group_id": watchlist_group_id,
            "group_name": "已关闭联动",
            "total": 0,
            "up": 0,
            "down": 0,
            "flat": 0,
            "avg_change_pct": None,
            "items": [],
            "news_hits": 0,
        }
    )

    as_of_iso = resolved_as_of_str or (as_of.isoformat() if as_of else now.date().isoformat())
    volume_ctx = compute_intraday_volume_context(total_amount_yuan, slot_id, as_of, now=now)
    prior_chain = build_prior_chain(as_of_iso, slot_id)

    return {
        "as_of": as_of_iso,
        "slot": slot_id,
        "slot_meta": slot_meta,
        "recommended_slot": rec_slot,
        "slots": list(REVIEW_SLOTS),
        "global": global_payload,
        "news": {
            "items": selected_news,
            "total_fetched": len(news_payload.get("items") or []),
            "source": news_payload.get("source"),
            "fetched_at": news_payload.get("fetched_at"),
            "error": news_payload.get("error"),
        },
        "watchlist": wl_context,
        "futures_basis": basis_payload,
        "intraday_volume": volume_ctx,
        "prior_chain": prior_chain,
        "generated_at": now.isoformat(timespec="seconds"),
    }


def format_global_block(global_payload: dict[str, Any] | None) -> str:
    if not global_payload:
        return "(暂无外围市场数据)"
    items = global_payload.get("items") or []
    if not items:
        err = global_payload.get("error")
        return f"({err})" if err else "(暂无外围市场数据)"
    lines: list[str] = []
    for it in items:
        name = it.get("name") or it.get("code")
        market = it.get("market") or ""
        val = it.get("value")
        chg = it.get("change")
        tm = it.get("time") or ""
        val_s = f"{val:.2f}" if isinstance(val, (int, float)) else "—"
        chg_s = f"{chg:+.2f}%" if isinstance(chg, (int, float)) else "—"
        prefix = f"[{market}] " if market else ""
        suffix = f" ({tm})" if tm else ""
        lines.append(f"- {prefix}{name}: {val_s} {chg_s}{suffix}")
    return "\n".join(lines)


def format_news_block(news_items: list[dict[str, Any]] | None) -> str:
    if not news_items:
        return "(当前窗口暂无可用实时财经快讯。消息催化部分请谨慎基于量价表现客观分析，不要编造未提供的新闻或传闻。)"
    lines: list[str] = []
    for idx, n in enumerate(news_items[:12], 1):
        title = str(n.get("title") or "").strip()
        summary = str(n.get("summary") or n.get("snippet") or "").strip()
        source = str(n.get("source") or "").strip()
        pub = str(n.get("published_at") or n.get("published_date") or "").strip()
        tags: list[str] = []
        if n.get("important"):
            tags.append("重点")
        if n.get("watchlist_hit"):
            tags.append("关联自选")
        tag_str = f"[{'·'.join(tags)}] " if tags else ""
        meta = " / ".join(p for p in (source, pub) if p)
        head = f"{idx}. {tag_str}{title}" + (f" ({meta})" if meta else "")
        if summary and summary != title:
            lines.append(f"{head}\n   {summary}")
        else:
            lines.append(head)
    return "\n".join(lines)


def format_watchlist_block(wl_ctx: dict[str, Any] | None) -> str:
    if not wl_ctx:
        return "(未联动自选股)"
    items = wl_ctx.get("items") or []
    total = wl_ctx.get("total") or 0
    if total == 0 or not items:
        return f"(分组「{wl_ctx.get('group_name', '全部自选')}」暂无可用行情标的)"
    avg = wl_ctx.get("avg_change_pct")
    avg_s = f"{avg:+.2f}%" if isinstance(avg, (int, float)) else "—"
    header = (
        f"- 分组: {wl_ctx.get('group_name', '全部自选')} (共 {total} 只，统计 {len(items)} 只 | "
        f"涨 {wl_ctx.get('up', 0)} / 跌 {wl_ctx.get('down', 0)} / 平 {wl_ctx.get('flat', 0)} | "
        f"均涨跌 {avg_s}"
        + (f" | 快讯提及 {wl_ctx['news_hits']} 只" if wl_ctx.get("news_hits") else "")
        + ")"
    )
    lines = [header]
    for it in items[:20]:
        name = it.get("name") or it.get("symbol")
        sym = it.get("symbol") or ""
        price = it.get("price")
        chg = it.get("change_pct")
        tr = it.get("turnover_rate")
        price_s = f"{price:.2f}" if isinstance(price, (int, float)) else "—"
        chg_s = f"{chg:+.2f}%" if isinstance(chg, (int, float)) else "—"
        tr_s = f" 换手{tr:.1f}%" if isinstance(tr, (int, float)) else ""
        news_tag = f" [快讯提及: {str(it['news_title'])[:28]}]" if it.get("news_title") else ""
        lines.append(f"- {name}({sym}): 现价 {price_s}  涨跌 {chg_s}{tr_s}{news_tag}")
    return "\n".join(lines)


def format_intraday_volume_block(vol_ctx: dict[str, Any] | None) -> str:
    if not vol_ctx:
        return ""
    note = str(vol_ctx.get("session_note") or "").strip()
    if not note:
        return ""
    parts = [f"- 量能口径说明: {note}"]
    if vol_ctx.get("is_intraday") and vol_ctx.get("projected_yi") is not None:
        parts.append(
            f"- 盘中已成交 {vol_ctx.get('cumulative_yi', 0):.0f} 亿元 "
            f"→ 折算全天预估成交额约 {vol_ctx['projected_yi']:.0f} 亿元 (请以此预估量能判断放缩，不要直接拿半日累计额与前日全天对比)"
        )
    return "\n".join(parts)


def format_prior_chain_block(chain: list[dict[str, Any]] | None) -> str:
    if not chain:
        return ""
    lines: list[str] = []
    for item in chain:
        head = f"- [{item.get('as_of')} · {item.get('slot_label')}]"
        if item.get("summary"):
            head += f" {item['summary']}"
        lines.append(head)
        if item.get("excerpt"):
            lines.append(f"  前序要点: {item['excerpt']}")
    return "\n".join(lines)


def format_futures_basis_block(basis_payload: dict[str, Any] | None) -> str:
    items = (basis_payload or {}).get("items") or []
    if not items:
        return "(当日/历史日股指期货基差切片暂缺，请在分析中如实注明基差数据暂缺，严禁编造基差数值)"
    lines: list[str] = []
    for it in items:
        lines.append(
            f"- {it.get('code')} ({it.get('spot_name')}主连): "
            f"期指 {it.get('futures_price'):.2f} / 现货 {it.get('spot_price'):.2f} | "
            f"基差 {it.get('basis'):+.2f} 点 ({it.get('basis_pct'):+.3f}%, {it.get('state')})"
        )
    return "\n".join(lines)
