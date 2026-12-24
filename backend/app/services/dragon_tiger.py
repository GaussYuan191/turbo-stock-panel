"""龙虎榜数据服务 (fuyao 专有) — 复盘页卡片 + AI 复盘上下文。

非路由数据集: tickflow 无对应能力, 直接经 custom_sources 调 fuyao provider;
fuyao 未配置时返回 source_unavailable 状态, 前端降级提示。

数据契约 (实测 2026-08, 文档的 limit_reason/amount 实际不返回):
- 三榜一次取齐: all/org 为股票表 (org 额外带机构 4 字段), hot_money 为席位表
- 历史榜单不可变 → 按日落 JSON 缓存 (data/dragon_tiger/date=YYYY-MM-DD.json)
- 当日榜单盘中未发布 → 自动回退上一交易日并标记 state=fallback_prev

日期解析: 接口对显式非交易日报 code=1002, 本层用本地 kline_daily 分区日期
把目标日回退到「≤目标日的最近交易日」, 规避报错。
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import threading
import time
from collections import OrderedDict
from datetime import date as date_cls
from pathlib import Path
from typing import ClassVar

from app.market_time import cn_today

logger = logging.getLogger(__name__)

_BOARDS = ("all", "org", "hot_money")
_DATE_DIR_RE = re.compile(r"^date=(\d{4}-\d{2}-\d{2})$")
_MEM_CACHE_LOCK = threading.Lock()
_HIST_MEM_CACHE: OrderedDict[tuple[str, str], dict] = OrderedDict()
_HIST_MEM_MAX = 64
_TODAY_SWR_CACHE: dict[tuple[str, str], tuple[float, dict]] = {}
_TODAY_FRESH_S = 120.0
_TODAY_STALE_S = 600.0
_TODAY_REFRESHING: set[tuple[str, str]] = set()


def _local_trading_days(data_dir: Path) -> list[date_cls]:
    """本地日K分区日期 = 已知交易日集合 (升序)。扫描失败返回空。"""
    root = data_dir / "kline_daily"
    out: list[date_cls] = []
    try:
        for d in root.iterdir():
            m = _DATE_DIR_RE.match(d.name)
            if d.is_dir() and m:
                try:
                    out.append(date_cls.fromisoformat(m.group(1)))
                except ValueError:
                    continue
    except OSError:
        return []
    return sorted(out)


def resolve_trade_date(data_dir: Path, target: date_cls | None) -> date_cls | None:
    """目标日 → ≤目标日的最近本地交易日。None 或本地无更早分区 → None (由 fuyao 默认)。

    目标日早于全部本地分区 (极老的历史复盘) → 原样返回, 由调用方试显式日期,
    失败如实报 no_data, 不静默给错日期的数据。
    """
    if target is None:
        return None
    days = _local_trading_days(data_dir)
    if not days:
        return target
    candidates = [d for d in days if d <= target]
    return max(candidates) if candidates else target


def _prev_trading_day(data_dir: Path, d: date_cls) -> date_cls | None:
    days = _local_trading_days(data_dir)
    earlier = [x for x in days if x < d]
    return max(earlier) if earlier else None


class DragonTigerError(RuntimeError):
    """龙虎榜免费源不可用/当日未发布。"""


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def _pct(value) -> float | None:
    """东财百分比 (4.08) → 小数制 (0.0408)。"""
    number = _num(value)
    return number / 100 if number is not None else None


def _range_days(explanation) -> int:
    text = str(explanation or "")
    return 3 if "连续三个交易日" in text or "三个交易日" in text else 1


class _EmDragonTiger:
    """免费源: 东方财富数据中心龙虎榜三张报表 (无需 Key)。

    - 全部: RPT_DAILYBILLBOARD_DETAILSNEW
    - 机构: RPT_ORGANIZATION_TRADE_DETAILS
    - 游资: RPT_OPERATEDEPT_TRADE_DETAILS (席位 × 个股)
    """

    _URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    _REPORTS: ClassVar[dict[str, str]] = {
        "all": "RPT_DAILYBILLBOARD_DETAILSNEW",
        "org": "RPT_ORGANIZATION_TRADE_DETAILS",
        "hot_money": "RPT_OPERATEDEPT_TRADE_DETAILS",
    }

    def _rows(self, report: str, iso: str) -> list[dict]:
        import httpx

        params = {
            "reportName": report,
            "columns": "ALL",
            "filter": f"(TRADE_DATE='{iso}')",
            "pageNumber": 1,
            "pageSize": 500,
            "sortColumns": "SECURITY_CODE",
            "sortTypes": "1",
            "source": "WEB",
            "client": "WEB",
        }
        rows: list[dict] = []
        try:
            with httpx.Client(
                timeout=12,
                headers={"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"},
            ) as client:
                page = 1
                while True:
                    params["pageNumber"] = page
                    payload = client.get(self._URL, params=params).json()
                    if payload.get("code") != 0:
                        raise DragonTigerError(
                            f"龙虎榜接口返回异常: {payload.get('message') or payload.get('code')}"
                        )
                    result = payload.get("result") or {}
                    rows.extend(result.get("data") or [])
                    if page >= int(result.get("pages") or 0):
                        break
                    page += 1
        except DragonTigerError:
            raise
        except Exception as exc:  # 网络/解析失败统一按源不可用
            raise DragonTigerError(f"龙虎榜请求失败: {exc}") from exc
        return rows

    def dragon_tiger(self, board_type: str, iso: str | None) -> dict:
        if iso is None:
            raise DragonTigerError("缺少交易日")
        rows = self._rows(self._REPORTS[board_type], iso)
        if not rows:
            raise DragonTigerError(f"{iso} 暂无龙虎榜数据")
        if board_type == "hot_money":
            return self._hot_money(rows, iso)
        return self._stocks(rows, iso, org=board_type == "org")

    def _stocks(self, rows: list[dict], iso: str, *, org: bool) -> dict:
        items: dict[str, dict] = {}
        for row in rows:
            code = str(row.get("SECUCODE") or "").strip()
            if not code:
                continue
            net = _num(row.get("BILLBOARD_NET_AMT" if not org else "NET_BUY_AMT")) or 0.0
            item = items.get(code)
            if item is None:
                item = {
                    "thscode": code,
                    "ticker": str(row.get("SECURITY_CODE") or code[:6]),
                    "name": row.get("SECURITY_NAME_ABBR"),
                    "change": _pct(row.get("CHANGE_RATE")),
                    "net_value": 0.0,
                    "buy_value": 0.0,
                    "sell_value": 0.0,
                    "net_rate": _pct(row.get("DEAL_NET_RATIO") if not org else "RATIO"),
                    "range_days": _range_days(row.get("EXPLANATION")),
                    "hot_rank": None,
                }
                items[code] = item
            item["net_value"] += net
            if org:
                item["buy_value"] += _num(row.get("BUY_AMT")) or 0.0
                item["sell_value"] += _num(row.get("SELL_AMT")) or 0.0
                item["org_net_value"] = item.get("org_net_value", 0.0) + net
                item["org_buy_num"] = (item.get("org_buy_num") or 0) + int(row.get("BUY_COUNT") or 0)
                item["org_sell_num"] = (item.get("org_sell_num") or 0) + int(row.get("SELL_COUNT") or 0)
                item["org_net_rate"] = _pct(row.get("RATIO"))
            else:
                item["buy_value"] += _num(row.get("BILLBOARD_BUY_AMT")) or 0.0
                item["sell_value"] += _num(row.get("BILLBOARD_SELL_AMT")) or 0.0
            if _range_days(row.get("EXPLANATION")) == 3:
                item["range_days"] = 3
        ordered = sorted(items.values(), key=lambda i: i.get("net_value") or 0.0, reverse=True)
        return {
            "trade_date": iso,
            "stock_count": len(ordered),
            "count": len(rows),
            "stock_items": ordered,
            "hot_money_items": [],
        }

    def _hot_money(self, rows: list[dict], iso: str) -> dict:
        seats: dict[str, dict] = {}
        for row in rows:
            name = str(row.get("OPERATEDEPT_NAME") or "").strip()
            code = str(row.get("SECUCODE") or "").strip()
            if not name or not code:
                continue
            net = _num(row.get("NET_AMT")) or 0.0
            seat = seats.setdefault(name, {"name": name, "buying": 0.0, "rows": []})
            seat["buying"] += net
            seat["rows"].append(
                {
                    "thscode": code,
                    "ticker": str(row.get("SECURITY_CODE") or code[:6]),
                    "name": row.get("SECURITY_NAME_ABBR"),
                    "change": _pct(row.get("CHANGE_RATE")),
                    "net_value": net,
                    "hot_money_item_net_value": net,
                    "buy_value": _num(row.get("ACT_BUY")),
                    "sell_value": _num(row.get("ACT_SELL")),
                    "range_days": _range_days(row.get("EXPLANATION")),
                }
            )
        for seat in seats.values():
            seat["rows"].sort(key=lambda r: r.get("net_value") or 0.0, reverse=True)
        ordered = sorted(seats.values(), key=lambda s: s["buying"], reverse=True)
        return {
            "trade_date": iso,
            "count": len(ordered),
            "stock_items": [],
            "hot_money_items": ordered,
        }


def _provider():
    """龙虎榜数据源: 免费东财数据中心 (fuyao 已下线, 不再依赖插件)。"""
    return _EmDragonTiger()


def _fetch_boards(provider, d: date_cls) -> dict:
    """三榜取齐。任一榜失败抛 FuyaoError (整日失败, 不留半套缓存)。"""
    return {
        bt: _boards_of(provider, bt, d.isoformat()) for bt in _BOARDS
    }


def _boards_of(provider, board_type: str, iso: str | None) -> dict:
    data = provider.dragon_tiger(board_type, iso)
    return {
        "trade_date": data.get("trade_date"),
        "stock_count": data.get("stock_count"),
        "count": data.get("count"),
        "stock_items": normalize_stock_items(data.get("stock_items") or []),
        "hot_money_items": normalize_hot_money_items(data.get("hot_money_items") or []),
    }


_TICKER_RE = re.compile(r"^(\d{6})(?:\.[A-Za-z]{2})?$")


def derive_thscode(ticker: object) -> str | None:
    """由 ticker 推导带市场后缀的 thscode (如 002731 → 002731.SZ)。

    fuyao 对退市整理期股 / B 股返回的 thscode 可能为 null (ticker 有值),
    不能把 null 透传给前端 (各消费方按 string 契约使用)。规则:
      6xxxxx / 900xxx (沪B)         → .SH
      0xxxxx / 3xxxxx / 200xxx(深B)  → .SZ
      4xxxxx / 8xxxxx (北交所)       → .BJ
    """
    if not isinstance(ticker, str):
        return None
    raw = ticker.strip()
    m = _TICKER_RE.match(raw)
    if not m:
        return None
    if "." in raw:
        return raw
    code = m.group(1)
    if code.startswith("900") or code[0] == "6":
        return f"{code}.SH"
    if code.startswith("200") or code[0] in ("0", "3"):
        return f"{code}.SZ"
    if code[0] in ("4", "8"):
        return f"{code}.BJ"
    return None


def normalize_stock_items(items: object) -> list[dict]:
    """榜单个股行规范化: thscode 缺失时由 ticker 推导, 两者都不可用则丢弃并告警。"""
    if not isinstance(items, list):
        return []
    out: list[dict] = []
    dropped: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        code = item.get("thscode")
        if not isinstance(code, str) or not code.strip():
            derived = derive_thscode(item.get("ticker"))
            if derived is None:
                dropped.append(str(item.get("name") or item.get("ticker") or "?"))
                continue
            item = {**item, "thscode": derived}
        out.append(item)
    if dropped:
        logger.warning(
            "龙虎榜 %d 条标的缺少可识别代码 (thscode/ticker 均不可用), 已跳过: %s",
            len(dropped), dropped[:5])
    return out


def normalize_hot_money_items(items: object) -> list[dict]:
    """游资席位行: 席位本身无代码, 但关联股票 rows 必须带可用 thscode。"""
    if not isinstance(items, list):
        return []
    out: list[dict] = []
    for seat in items:
        if not isinstance(seat, dict):
            continue
        rows = seat.get("rows")
        if isinstance(rows, list):
            seat = {**seat, "rows": normalize_stock_items(rows)}
        out.append(seat)
    return out


def normalize_payload(payload: dict) -> dict:
    """规范化整个龙虎榜容器 (新拉取与历史缓存读回共用)。"""
    for board in ("all", "org"):
        b = payload.get(board)
        if isinstance(b, dict):
            payload[board] = {
                **b,
                "stock_items": normalize_stock_items(b.get("stock_items") or []),
            }
    hot = payload.get("hot_money")
    if isinstance(hot, dict):
        payload["hot_money"] = {
            **hot,
            "hot_money_items": normalize_hot_money_items(hot.get("hot_money_items") or []),
        }
    return payload


def _cache_path(data_dir: Path, d: date_cls) -> Path:
    return data_dir / "dragon_tiger" / f"date={d.isoformat()}.json"


def _load_cache(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    # 旧版本写入的缓存可能已含 thscode=null (fuyao 退市/B股数据), 读回时同样规范化
    return normalize_payload(data) if isinstance(data, dict) else None


def _store_cache(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def get_dragon_tiger(data_dir: Path, target: date_cls | None = None) -> dict:
    """取龙虎榜 (三榜)。返回给前端的统一容器。

    state: ok (正常) | fallback_prev (当日未发布, 已回退上一期并带上一期数据)
          | source_unavailable (未配置 fuyao) | no_data (拉取失败)
    """
    # 无目标日 → 最近本地交易日 (走缓存判定; 本地无任何分区才让 fuyao 自取默认)
    if target is None:
        days = _local_trading_days(data_dir)
        target = max(days) if days else None
    trade_date = resolve_trade_date(data_dir, target)
    today = cn_today()

    # 历史日缓存优先 (内存 LRU + 纯本地文件, 不触发插件注册表加载)
    if trade_date is not None and trade_date < today:
        hkey = (str(data_dir), trade_date.isoformat())
        with _MEM_CACHE_LOCK:
            mem_hit = _HIST_MEM_CACHE.get(hkey)
            if mem_hit is not None:
                _HIST_MEM_CACHE.move_to_end(hkey)
                return mem_hit
        cached = _load_cache(_cache_path(data_dir, trade_date))
        if cached is not None:
            with _MEM_CACHE_LOCK:
                _HIST_MEM_CACHE[hkey] = cached
                _HIST_MEM_CACHE.move_to_end(hkey)
                while len(_HIST_MEM_CACHE) > _HIST_MEM_MAX:
                    _HIST_MEM_CACHE.popitem(last=False)
            return cached
    else:
        tkey = (str(data_dir), trade_date.isoformat() if trade_date is not None else "latest")
        now_mono = time.monotonic()
        with _MEM_CACHE_LOCK:
            entry = _TODAY_SWR_CACHE.get(tkey)
            if entry is not None:
                age = now_mono - entry[0]
                if age < _TODAY_FRESH_S:
                    return entry[1]
                if age < _TODAY_STALE_S:
                    if tkey not in _TODAY_REFRESHING:
                        _TODAY_REFRESHING.add(tkey)

                        def _bg_refresh() -> None:
                            try:
                                fresh = _fetch_dragon_tiger_uncached(data_dir, trade_date, today)
                                with _MEM_CACHE_LOCK:
                                    _TODAY_SWR_CACHE[tkey] = (time.monotonic(), fresh)
                            finally:
                                with _MEM_CACHE_LOCK:
                                    _TODAY_REFRESHING.discard(tkey)

                        threading.Thread(target=_bg_refresh, name="dragon-tiger-swr", daemon=True).start()
                    return entry[1]

    result = _fetch_dragon_tiger_uncached(data_dir, trade_date, today)
    if trade_date is not None and trade_date < today and result.get("state") == "ok":
        hkey = (str(data_dir), trade_date.isoformat())
        with _MEM_CACHE_LOCK:
            _HIST_MEM_CACHE[hkey] = result
            _HIST_MEM_CACHE.move_to_end(hkey)
            while len(_HIST_MEM_CACHE) > _HIST_MEM_MAX:
                _HIST_MEM_CACHE.popitem(last=False)
    elif trade_date is None or trade_date >= today:
        tkey = (str(data_dir), trade_date.isoformat() if trade_date is not None else "latest")
        if result.get("state") in {"ok", "fallback_prev", "source_unavailable"}:
            with _MEM_CACHE_LOCK:
                _TODAY_SWR_CACHE[tkey] = (time.monotonic(), result)
    return result


def _fetch_dragon_tiger_uncached(data_dir: Path, trade_date: date_cls | None, today: date_cls) -> dict:

    provider = _provider()
    if provider is None:
        return {"state": "source_unavailable"}

    from app.plugins.fuyao.client import FuyaoError

    # 日期未知 (target=None / 本地无分区) → 省略 date 让 fuyao 取最近已发布交易日
    explicit = trade_date.isoformat() if trade_date is not None else None
    try:
        raw = {bt: _boards_of(provider, bt, explicit) for bt in _BOARDS}
        try:
            actual = date_cls.fromisoformat(str(raw["all"].get("trade_date")))
        except ValueError:
            actual = None
        payload = {
            "state": "ok",
            "requested_date": explicit,
            "trade_date": raw["all"].get("trade_date"),
            **raw,
        }
        # 历史日不可变 → 落缓存; 当日不缓存 (盘中 fallback / 盘后补充都以现拉为准)
        if actual is not None and actual < today:
            with contextlib.suppress(OSError):
                _store_cache(_cache_path(data_dir, actual), payload)
        return payload
    except (FuyaoError, DragonTigerError) as e:
        # 显式日期失败 (当日未发布 / 边界日) → 回退上一交易日一次
        if trade_date is not None:
            prev = _prev_trading_day(data_dir, trade_date)
            if prev is not None:
                try:
                    cached_prev = _load_cache(_cache_path(data_dir, prev))
                    if cached_prev is not None:
                        base = dict(cached_prev)
                        base.pop("state", None)
                        return {**base, "state": "fallback_prev",
                                "requested_date": explicit}
                    raw_prev = _fetch_boards(provider, prev)
                    base = {
                        "requested_date": prev.isoformat(),
                        "trade_date": prev.isoformat(),
                        **raw_prev,
                    }
                    with contextlib.suppress(OSError):
                        _store_cache(_cache_path(data_dir, prev), {**base, "state": "ok"})
                    return {**base, "state": "fallback_prev",
                            "requested_date": explicit}
                except (FuyaoError, DragonTigerError):
                    pass
        logger.warning("龙虎榜拉取失败: %s", e)
        return {"state": "no_data", "message": str(e)}


def build_recap_context(data_dir: Path) -> str:
    """AI 复盘的龙虎榜摘要段 (纯文本, 失败返回空串不影响复盘)。"""
    try:
        payload = get_dragon_tiger(data_dir, None)
        if payload.get("state") not in ("ok", "fallback_prev"):
            return ""
        items = payload.get("all", {}).get("stock_items") or []
        org_items = payload.get("org", {}).get("stock_items") or []
        hm_items = payload.get("hot_money", {}).get("hot_money_items") or []
        trade_date = payload.get("trade_date") or ""
        lines = [f"(数据日期: {trade_date})"]

        top_buy = sorted(
            [i for i in items if (i.get("net_value") or 0) > 0],
            key=lambda x: x.get("net_value") or 0, reverse=True,
        )[:5]
        if top_buy:
            lines.append("净买入居前: " + "; ".join(
                f"{i.get('name')}({i.get('thscode')}) 净买{float(i.get('net_value') or 0)/1e8:.2f}亿"
                f" 涨跌{(i.get('change') or 0)*100:.1f}%"
                + (" [3日榜]" if i.get("range_days") == 3 else "")
                for i in top_buy))
        top_sell = sorted(
            [i for i in items if (i.get("net_value") or 0) < 0],
            key=lambda x: x.get("net_value") or 0,
        )[:5]
        if top_sell:
            lines.append("净卖出居前: " + "; ".join(
                f"{i.get('name')} 净卖{abs(float(i.get('net_value') or 0))/1e8:.2f}亿"
                for i in top_sell))
        if org_items:
            lines.append("机构净买居前: " + "; ".join(
                f"{i.get('name')} 机构净买{float(i.get('org_net_value') or 0)/1e8:.2f}亿"
                for i in sorted(org_items, key=lambda x: x.get("org_net_value") or 0, reverse=True)[:5]))
        if hm_items:
            lines.append("活跃游资: " + "; ".join(
                f"{h.get('name')} 净买{float(h.get('buying') or 0)/1e8:.2f}亿"
                for h in sorted(hm_items, key=lambda x: x.get('buying') or 0, reverse=True)[:5]))
        return "\n".join(lines)
    except Exception as e:  # noqa: BLE001 — 摘要失败不影响复盘主流程
        logger.debug("龙虎榜复盘摘要构建失败: %s", e)
        return ""
