"""实时财经快讯获取与分时段筛选服务 (东方财富 7x24 主源 + 新浪 7x24 兜底)。

定位:
  为 AI 多时段大盘复盘 (09:26 盘前 / 10:00 早盘 / 12:55 午盘 / 14:30 尾盘 / 16:00 盘后)
  与前端「实时快讯」上下文卡片提供结构化财经快讯。

设计约束 (CONTRIBUTING.md §3.3 / §6.2 / §8):
  - 所有时间戳统一按北京时间 (Asia/Shanghai) 解析和展示。
  - 历史日期 (as_of < cn_today()) 严格禁止未来函数: 仅保留发布日期 <= as_of 的快讯;
    因免费 7x24 流通常仅含近期数据, 若无命中则返回空列表, 不得把今日快讯塞进历史复盘。
  - 60 秒 TTL 内存缓存, 锁内只做缓存读写与替换, 绝不持锁发起网络 IO。
  - 外部数据源失败时静默降级返回空列表与 error 说明, 绝不阻断主复盘流程。
"""
from __future__ import annotations

import html
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any

import httpx

from app.market_time import CN_TZ, cn_now, cn_today

logger = logging.getLogger(__name__)

_EM_FAST_NEWS_URL = "https://np-listapi.eastmoney.com/comm/web/getFastNewsList"
_SINA_LIVE_URL = "https://zhibo.sina.com.cn/api/zhibo/feed"
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
_TIMEOUT_S = 4.5
_CACHE_TTL_S = 60.0

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_LEADING_BRACKET_RE = re.compile(r"^【([^】]{2,80})】\s*(.*)$", re.DOTALL)
_CODE6_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")

_CACHE_LOCK = threading.Lock()
_CACHE_TS = 0.0
_CACHE_PAYLOAD: dict[str, Any] | None = None


def reset_cache() -> None:
    """清空快讯缓存 (主要供单元测试隔离使用)。"""
    global _CACHE_TS, _CACHE_PAYLOAD
    with _CACHE_LOCK:
        _CACHE_TS = 0.0
        _CACHE_PAYLOAD = None


def _clean_text(value: Any, max_len: int | None = None) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = _TAG_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text).strip()
    if max_len and len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def _normalize_code6_list(raw: Any) -> list[str]:
    """从 Eastmoney stockList 等结构中提取 6 位股票代码。"""
    if not raw or not isinstance(raw, list):
        return []
    codes: list[str] = []
    seen: set[str] = set()
    for entry in raw:
        cand = ""
        if isinstance(entry, str):
            cand = entry
        elif isinstance(entry, dict):
            for k in ("code", "stockCode", "symbol", "secuCode", "Code"):
                if entry.get(k):
                    cand = str(entry[k])
                    break
        if not cand:
            continue
        m = _CODE6_RE.search(cand)
        if m:
            c6 = m.group(1)
            if c6 not in seen:
                seen.add(c6)
                codes.append(c6)
    return codes


def _parse_cn_datetime(raw: Any) -> datetime | None:
    if not raw:
        return None
    s = str(raw).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s[:19], fmt)
            return dt.replace(tzinfo=CN_TZ)
        except ValueError:
            continue
    return None


def _fetch_eastmoney_column(client: httpx.Client, fast_column: str, page_size: int) -> list[dict[str, Any]]:
    resp = client.get(
        _EM_FAST_NEWS_URL,
        params={
            "client": "web",
            "biz": "web_724",
            "fastColumn": fast_column,
            "sortEnd": "",
            "pageSize": str(page_size),
            "req_trace": str(int(time.time() * 1000)),
        },
        headers={"Referer": "https://kuaixun.eastmoney.com/", "User-Agent": _UA},
    )
    resp.raise_for_status()
    payload = resp.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    rows = data.get("fastNewsList") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError(f"东方财富快讯栏目 {fast_column} 返回格式异常")

    items: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get("code") or "").strip()
        show_time = str(row.get("showTime") or "").strip()
        raw_title = _clean_text(row.get("title"), max_len=120)
        raw_summary = _clean_text(row.get("summary"), max_len=200)
        if not raw_title and raw_summary:
            m = _LEADING_BRACKET_RE.match(raw_summary)
            raw_title = _clean_text(m.group(1), max_len=100) if m else _clean_text(raw_summary, max_len=48)
        if not raw_title and not raw_summary:
            continue
        # 若 summary 以 【title】 开头，去掉重复标题前缀以节省 LLM token
        if raw_title and raw_summary.startswith(f"【{raw_title}】"):
            trimmed = raw_summary[len(raw_title) + 2 :].strip()
            raw_summary = trimmed or raw_summary
        title_color = row.get("titleColor")
        important = bool(title_color is not None and str(title_color).strip() not in ("", "0", "None"))
        items.append({
            "id": code or f"em:{show_time}:{raw_title[:24]}",
            "title": raw_title,
            "summary": raw_summary,
            "published_at": show_time,
            "published_date": show_time[:10] if len(show_time) >= 10 else "",
            "source": "东方财富快讯",
            "important": important,
            "stocks": _normalize_code6_list(row.get("stockList")),
        })
    return items


def _fetch_eastmoney_flash() -> list[dict[str, Any]]:
    """拉取东方财富 7x24 重点(102)+上市公司(103)快讯并按 code/title 去重排序。"""
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    with httpx.Client(timeout=_TIMEOUT_S) as client:
        for col, size in (("102", 30), ("103", 15)):
            for it in _fetch_eastmoney_column(client, col, size):
                dedup_key = it["id"] if not it["id"].startswith("em:") else it["title"]
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)
                merged.append(it)
    merged.sort(key=lambda x: x.get("published_at") or "", reverse=True)
    return merged


def _fetch_sina_flash() -> list[dict[str, Any]]:
    """兜底源: 新浪财经 7x24 直播流 (zhibo_id=152)。"""
    with httpx.Client(timeout=_TIMEOUT_S) as client:
        resp = client.get(
            _SINA_LIVE_URL,
            params={
                "page": "1",
                "page_size": "25",
                "zhibo_id": "152",
                "tag_id": "0",
                "dire": "f",
                "dpc": "1",
                "pagesize": "25",
            },
            headers={"User-Agent": _UA, "Referer": "https://finance.sina.com.cn/7x24/"},
        )
        resp.raise_for_status()
        payload = resp.json()
    feed = (((payload.get("result") or {}).get("data") or {}).get("feed") or {}).get("list")
    if not isinstance(feed, list):
        raise ValueError("新浪财经 7x24 快讯返回格式异常")

    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in feed:
        if not isinstance(row, dict):
            continue
        rich = _clean_text(row.get("rich_text"))
        if not rich:
            continue
        m = _LEADING_BRACKET_RE.match(rich)
        if m:
            title = _clean_text(m.group(1), max_len=100)
            summary = _clean_text(m.group(2), max_len=180) or title
        else:
            title = _clean_text(rich, max_len=48)
            summary = _clean_text(rich, max_len=180)
        created = str(row.get("create_time") or "").strip()
        item_id = str(row.get("id") or f"sina:{created}:{title[:24]}")
        if item_id in seen:
            continue
        seen.add(item_id)
        tags = row.get("tag") or []
        important = any(
            isinstance(t, dict) and str(t.get("name") or "") in ("焦点", "重磅", "要闻")
            for t in tags
        )
        items.append({
            "id": item_id,
            "title": title,
            "summary": summary,
            "published_at": created,
            "published_date": created[:10] if len(created) >= 10 else "",
            "source": "新浪财经快讯",
            "important": important,
            "stocks": _normalize_code6_list(row.get("stocks") or row.get("stock_list")),
        })
    items.sort(key=lambda x: x.get("published_at") or "", reverse=True)
    return items


def fetch_latest_news(*, refresh: bool = False) -> dict[str, Any]:
    """获取最新 7x24 财经快讯 (60s TTL 缓存; 东方财富主源, 失败自动切新浪)。

    永不抛异常给上层调用方; 返回结构:
      {"items": [...], "source": str | None, "fetched_at": str, "error": str | None}
    """
    now_mono = time.monotonic()
    global _CACHE_TS, _CACHE_PAYLOAD
    if not refresh:
        with _CACHE_LOCK:
            if _CACHE_PAYLOAD is not None and (now_mono - _CACHE_TS) < _CACHE_TTL_S:
                return {
                    **_CACHE_PAYLOAD,
                    "items": [dict(x) for x in _CACHE_PAYLOAD.get("items", [])],
                }

    errors: list[str] = []
    items: list[dict[str, Any]] = []
    source: str | None = None

    try:
        items = _fetch_eastmoney_flash()
        if items:
            source = "东方财富快讯"
    except Exception as exc:  # noqa: BLE001 — 外部接口故障自动切兜底源
        logger.warning("东方财富快讯拉取失败, 尝试切换新浪 7x24: %s", exc)
        errors.append(f"东方财富快讯: {exc}")

    if not items:
        try:
            items = _fetch_sina_flash()
            if items:
                source = "新浪财经快讯"
        except Exception as exc:  # noqa: BLE001 — 双源均失败降级为空列表
            logger.warning("新浪财经快讯兜底拉取失败: %s", exc)
            errors.append(f"新浪财经快讯: {exc}")

    result: dict[str, Any] = {
        "items": items,
        "source": source,
        "fetched_at": cn_now().isoformat(timespec="seconds"),
        "error": "; ".join(errors) if errors and not items else None,
    }
    with _CACHE_LOCK:
        # 若刷新失败且此前有缓存, 非强刷时保留缓存逻辑已在上方处理; 成功或空结果均更新节流时间戳, 避免雪崩
        _CACHE_TS = time.monotonic()
        _CACHE_PAYLOAD = {
            **result,
            "items": [dict(x) for x in items],
        }
    return result


def _watchlist_code6_set(watchlist_symbols: set[str] | list[str] | None) -> set[str]:
    out: set[str] = set()
    if not watchlist_symbols:
        return out
    for sym in watchlist_symbols:
        m = _CODE6_RE.search(str(sym))
        if m:
            out.add(m.group(1))
    return out


def _matches_watchlist(item: dict[str, Any], wl_codes: set[str]) -> bool:
    if not wl_codes:
        return False
    for c in item.get("stocks") or []:
        if c in wl_codes:
            return True
    hay = f"{item.get('title') or ''} {item.get('summary') or ''}"
    return any(code in hay for code in wl_codes)


def _slot_window_score(dt: datetime, target_day: date, slot: str) -> tuple[bool, int]:
    """返回 (是否命中该时段核心时间窗, 时段相关性加分)。"""
    prev_day = target_day - timedelta(days=1)
    d = dt.date()
    hm = dt.hour * 60 + dt.minute

    if slot == "pre_open":
        in_win = (d == prev_day and hm >= 15 * 60) or (d == target_day and hm <= 9 * 60 + 30)
        return in_win, (4 if d == target_day and hm >= 7 * 60 else 3 if in_win else 0)
    if slot == "morning":
        in_win = d == target_day and (9 * 60 <= hm <= 10 * 60 + 15)
        return in_win, (4 if in_win else 1 if d == target_day and hm < 9 * 60 else 0)
    if slot == "midday":
        in_lunch = d == target_day and (11 * 60 + 30 <= hm <= 13 * 60)
        in_morning = d == target_day and (10 * 60 <= hm < 11 * 60 + 30)
        return (in_lunch or in_morning), (5 if in_lunch else 3 if in_morning else 0)
    if slot == "late_session":
        in_win = d == target_day and (12 * 60 + 55 <= hm <= 14 * 60 + 45)
        return in_win, (4 if in_win else 1 if d == target_day else 0)
    # post_close 或其他: 当日全天均相关, 盘后/午后要点略有加权
    in_win = d == target_day
    return in_win, (3 if d == target_day and hm >= 14 * 60 + 30 else 2 if in_win else 0)


def select_news_for_slot(
    items: list[dict[str, Any]],
    *,
    slot: str = "post_close",
    as_of: date | None = None,
    watchlist_symbols: set[str] | list[str] | None = None,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """按复盘时段、时间截止口径与自选股相关性筛选快讯列表。

    - 历史日期 (as_of < cn_today()): 严格过滤 item_date <= as_of, 杜绝未来消息泄露;
      若无匹配则返回 []。
    - 今日 / 最新: 优先返回命中目标时段窗口 + 标红要闻 + 自选相关条目;
      若窗口内不足 6 条 (例如周末或休市时段手动调试), 用最新有效条目补齐。
    """
    if not items or limit <= 0:
        return []

    today = cn_today()
    target_day = as_of or today
    is_historical = as_of is not None and as_of < today
    wl_codes = _watchlist_code6_set(watchlist_symbols)

    candidates: list[tuple[int, int, str, dict[str, Any]]] = []
    in_window_count = 0

    for item in items:
        dt = _parse_cn_datetime(item.get("published_at") or item.get("published_date"))
        if is_historical:
            # 历史复盘严格要求可解析日期且不晚于 as_of
            if dt is None or dt.date() > target_day:
                continue
        else:
            # 非历史模式也不吸收超过 target_day 的异常未来时间戳
            if dt is not None and dt.date() > target_day:
                continue

        wl_hit = _matches_watchlist(item, wl_codes)
        imp_hit = bool(item.get("important"))
        in_win = False
        win_score = 0
        if dt is not None:
            in_win, win_score = _slot_window_score(dt, target_day, slot)
        if in_win:
            in_window_count += 1

        total_score = win_score + (3 if wl_hit else 0) + (2 if imp_hit else 0)
        enriched = {**item, "watchlist_hit": wl_hit, "slot_match": in_win}
        pub_key = item.get("published_at") or ""
        candidates.append((1 if in_win else 0, total_score, pub_key, enriched))

    if not candidates:
        return []

    if is_historical:
        # 历史回看: 只返回在目标日 (或目标日前一日) 且真正落盘匹配到的新闻, 优先窗口命中与最新
        candidates.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        return [c[3] for c in candidates[:limit]]

    if in_window_count >= 6:
        # 窗口内消息充足: 窗口内按分数+时间优先, 其余做次级候选补足上限
        in_win_list = [c for c in candidates if c[0] == 1]
        out_win_list = [c for c in candidates if c[0] == 0]
        in_win_list.sort(key=lambda x: (x[1], x[2]), reverse=True)
        out_win_list.sort(key=lambda x: (x[1], x[2]), reverse=True)
        picked = [c[3] for c in in_win_list[:limit]]
        if len(picked) < min(6, limit):
            picked.extend(c[3] for c in out_win_list[: limit - len(picked)])
        return picked

    # 周末 / 盘前早期等窗口消息较少时: 先保留命中的, 再按重要度与时间顺延补足
    candidates.sort(key=lambda x: (x[1], x[2]), reverse=True)
    return [c[3] for c in candidates[:limit]]
