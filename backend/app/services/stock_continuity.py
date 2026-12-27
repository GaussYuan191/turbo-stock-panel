"""个股跨次分析连续性引擎与确定性 K 线几何事实计算。

职责(纯逻辑, 无 HTTP/前端依赖):
  1. 从日 K 行计算确定性单棒几何特征(方向/实体占比/上下影线/收盘位置/MA20 关系),
     为 LLM 提供唯一可信的客观事实基准, 防止模型误读 OHLCV 产生形态幻觉。
  2. 从历史 AI 个股分析报告提取状态标签、关键支撑/压力位与精简结论摘要。
  3. 严格按交易日(非自然日)计算距上次报告的 K 线跨度、价位突破/回踩状态、
     MA20 位置切换, 并按需读取 ResearchStore 的个人研究论点/待核验判据。
  4. 决定本轮采用 incremental(增量连续分析) 还是 full(完整分析, 仍可承接上次脉络)。
"""
from __future__ import annotations

import datetime
import logging
import math
import re
from pathlib import Path
from typing import Any

import polars as pl

logger = logging.getLogger(__name__)

_STATE_TAG_RE = re.compile(r"【当前状态[:：]\s*([^】]{1,20})】")
_LEVEL_GROUP_PRIORITY: tuple[str, ...] = ("sr", "pivot", "extreme")
_AUTO_INCREMENTAL_MAX_BARS = 10
_EXPLICIT_INCREMENTAL_MAX_BARS = 30
_MIN_INCREMENTAL_WINDOW = 12
_MAX_INCREMENTAL_WINDOW = 35
_CLOSED_CRITERION_STATUSES = frozenset({"met", "invalidated", "closed"})


def _finite_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _iso_date(val: Any) -> str:
    if isinstance(val, datetime.datetime):
        return val.date().isoformat()
    if isinstance(val, datetime.date):
        return val.isoformat()
    s = str(val or "").strip()
    return s[:10] if len(s) >= 10 else s


# ================================================================
# 1. 确定性 K 线几何特征
# ================================================================

def compute_bar_geometry(row: dict[str, Any]) -> dict[str, Any]:
    """从单根 OHLCV 行计算确定性几何事实。"""
    o = _finite_float(row.get("open"))
    h = _finite_float(row.get("high"))
    l_ = _finite_float(row.get("low"))
    c = _finite_float(row.get("close"))
    vol = _finite_float(row.get("volume"))
    change_pct = _finite_float(row.get("change_pct"))
    ma20 = _finite_float(row.get("ma20"))
    atr14 = _finite_float(row.get("atr_14"))
    dt = _iso_date(row.get("date"))

    if o is None or h is None or l_ is None or c is None:
        return {
            "date": dt,
            "open": round(o, 4) if o is not None else None,
            "high": round(h, 4) if h is not None else None,
            "low": round(l_, 4) if l_ is not None else None,
            "close": round(c, 4) if c is not None else None,
            "volume": round(vol, 2) if vol is not None else None,
            "change_pct": round(change_pct, 6) if change_pct is not None else None,
            "candle_dir": "未知",
            "body": None,
            "full_range": None,
            "body_ratio": None,
            "upper_wick_ratio": None,
            "lower_wick_ratio": None,
            "close_position": None,
            "bar_pattern": "数据缺失",
            "vs_ma20": "",
            "range_atr_ratio": None,
        }

    hi = max(h, l_)
    lo = min(h, l_)
    full_range = hi - lo
    body = abs(c - o)

    if c > o:
        candle_dir = "阳线"
    elif c < o:
        candle_dir = "阴线"
    else:
        candle_dir = "平盘"

    if full_range > 0:
        body_ratio = body / full_range
        upper_wick_ratio = (hi - max(o, c)) / full_range
        lower_wick_ratio = (min(o, c) - lo) / full_range
        close_position = max(0.0, min(1.0, (c - lo) / full_range))
    else:
        body_ratio = None
        upper_wick_ratio = None
        lower_wick_ratio = None
        close_position = None

    if full_range <= 0:
        bar_pattern = "一字/平盘"
    elif body_ratio is not None and body_ratio <= 0.2:
        bar_pattern = "十字星/极小实体"
    elif upper_wick_ratio is not None and upper_wick_ratio >= 0.45:
        bar_pattern = f"长上影{candle_dir}"
    elif lower_wick_ratio is not None and lower_wick_ratio >= 0.45:
        bar_pattern = f"长下影{candle_dir}"
    elif c > o and body_ratio is not None and close_position is not None and body_ratio >= 0.65 and close_position >= 0.75:
        bar_pattern = "强实体阳线"
    elif c < o and body_ratio is not None and close_position is not None and body_ratio >= 0.65 and close_position <= 0.25:
        bar_pattern = "强实体阴线"
    else:
        bar_pattern = candle_dir

    vs_ma20 = ""
    if ma20 is not None and ma20 > 0:
        rel = (c - ma20) / ma20
        if rel > 0.003:
            vs_ma20 = "站上MA20"
        elif rel < -0.003:
            vs_ma20 = "跌破MA20"
        else:
            vs_ma20 = "贴近MA20"

    range_atr_ratio = None
    if full_range > 0 and atr14 is not None and atr14 > 0:
        range_atr_ratio = round(full_range / atr14, 2)

    return {
        "date": dt,
        "open": round(o, 4),
        "high": round(hi, 4),
        "low": round(lo, 4),
        "close": round(c, 4),
        "volume": round(vol, 2) if vol is not None else None,
        "change_pct": round(change_pct, 6) if change_pct is not None else None,
        "candle_dir": candle_dir,
        "body": round(body, 4),
        "full_range": round(full_range, 4),
        "body_ratio": round(body_ratio, 4) if body_ratio is not None else None,
        "upper_wick_ratio": round(upper_wick_ratio, 4) if upper_wick_ratio is not None else None,
        "lower_wick_ratio": round(lower_wick_ratio, 4) if lower_wick_ratio is not None else None,
        "close_position": round(close_position, 4) if close_position is not None else None,
        "bar_pattern": bar_pattern,
        "vs_ma20": vs_ma20,
        "range_atr_ratio": range_atr_ratio,
    }


def format_bar_geometry_line(geom: dict[str, Any]) -> str:
    """将单根确定性几何事实渲染为简洁单行文本。"""
    if not geom:
        return ""
    dt = geom.get("date") or "—"
    cdir = geom.get("candle_dir") or "未知"
    pattern = geom.get("bar_pattern") or cdir
    o, h, l_, c = geom.get("open"), geom.get("high"), geom.get("low"), geom.get("close")

    def _px(v: Any) -> str:
        fv = _finite_float(v)
        return f"{fv:.2f}" if fv is not None else "—"

    parts = [f"{dt}: {cdir}({pattern}), 开={_px(o)} 高={_px(h)} 低={_px(l_)} 收={_px(c)}"]
    chg = _finite_float(geom.get("change_pct"))
    if chg is not None:
        # enriched 口径 change_pct 为小数比例 (0.0366 == 3.66%)
        parts.append(f"涨跌{chg * 100:+.2f}%")

    br = _finite_float(geom.get("body_ratio"))
    ur = _finite_float(geom.get("upper_wick_ratio"))
    lr = _finite_float(geom.get("lower_wick_ratio"))
    cp = _finite_float(geom.get("close_position"))
    if br is not None and ur is not None and lr is not None and cp is not None:
        parts.append(f"实体占比{br * 100:.0f}%/上影{ur * 100:.0f}%/下影{lr * 100:.0f}%/收位{cp * 100:.0f}%")

    if geom.get("vs_ma20"):
        parts.append(str(geom["vs_ma20"]))
    ra = _finite_float(geom.get("range_atr_ratio"))
    if ra is not None:
        parts.append(f"振幅={ra:.2f}ATR")
    return ", ".join(parts)


def format_recent_bar_facts_block(df: pl.DataFrame, count: int = 5) -> str:
    """渲染最近 N 根日 K 的程序计算几何事实区块。"""
    if df.is_empty() or count <= 0:
        return ""
    sub = df.tail(count)
    lines = [
        "## 近期K线几何事实（程序计算，唯一可信基准）",
        "描述最近 K 线阴阳、实体大小、上下影线及与 MA20 的相对位置时，必须严格以下列数值为准，不得与程序计算矛盾：",
    ]
    for rec in sub.to_dicts():
        lines.append(f"- {format_bar_geometry_line(compute_bar_geometry(rec))}")
    return "\n".join(lines)


# ================================================================
# 2. 报告状态标签、关键价位提取与触及核验
# ================================================================

def extract_report_state(content: str) -> str:
    """从报告正文提取【当前状态: ...】标签。"""
    if not content:
        return ""
    m = _STATE_TAG_RE.search(content)
    return m.group(1).strip() if m else ""


def extract_report_digest(content: str, max_chars: int = 450) -> str:
    """提取报告第 1 节(定调)与第 6 节(综合研判)的精简摘录。"""
    text = (content or "").strip()
    if not text:
        return ""
    sections: list[str] = []
    # 按 ### 标题切分, 只保留最具信息密度的定调与综合研判节
    parts = re.split(r"(?m)^(?=###\s+)", text)
    for part in parts:
        first_line = part.splitlines()[0] if part else ""
        if any(k in first_line for k in ("一句话定调", "综合研判", "连续性核验")):
            cleaned = re.sub(r"\s+", " ", part.strip())
            sections.append(cleaned)
    joined = " | ".join(sections) if sections else re.sub(r"\s+", " ", text)
    joined = re.sub(r">\s*⚠️.*$", "", joined).strip()
    if len(joined) > max_chars:
        return joined[:max_chars].rstrip() + "…"
    return joined


def _dedupe_levels(items: list[dict[str, Any]], max_count: int) -> list[dict[str, Any]]:
    chosen: list[dict[str, Any]] = []
    for item in items:
        v = item["value"]
        if any(abs(v - c["value"]) / max(abs(c["value"]), 1e-6) <= 0.003 for c in chosen):
            continue
        chosen.append(item)
        if len(chosen) >= max_count:
            break
    return chosen


def extract_key_levels(
    levels: dict[str, Any] | None,
    ref_close: float | None,
    *,
    max_each: int = 2,
) -> dict[str, list[dict[str, Any]]]:
    """从 levels 字典提取距 ref_close 最近的压力/支撑位(去重)。"""
    ref = _finite_float(ref_close)
    if not levels or not isinstance(levels, dict) or ref is None or ref <= 0:
        return {"resistance": [], "support": []}

    resistances: list[dict[str, Any]] = []
    supports: list[dict[str, Any]] = []
    for prio, group in enumerate(_LEVEL_GROUP_PRIORITY):
        raw_list = levels.get(group)
        if not isinstance(raw_list, list):
            continue
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            val = _finite_float(item.get("value"))
            if val is None or val <= 0:
                continue
            label = str(item.get("label") or group).strip()
            entry = {"value": round(val, 4), "label": label, "group": group, "_prio": prio}
            if val > ref:
                resistances.append(entry)
            elif val < ref:
                supports.append(entry)

    # 优先距离近, 其次按组别优先级 (sr -> pivot -> extreme)
    resistances.sort(key=lambda x: (x["value"] - ref, x["_prio"]))
    supports.sort(key=lambda x: (ref - x["value"], x["_prio"]))

    clean_r = [{k: v for k, v in x.items() if k != "_prio"} for x in _dedupe_levels(resistances, max_each)]
    clean_s = [{k: v for k, v in x.items() if k != "_prio"} for x in _dedupe_levels(supports, max_each)]
    return {"resistance": clean_r, "support": clean_s}


def evaluate_levels_since(
    levels: dict[str, Any] | None,
    ref_close: float | None,
    bars_df: pl.DataFrame,
) -> list[dict[str, Any]]:
    """核验上次报告提取的压力/支撑位在后续交易日 K 线中的真实触及状态。"""
    key = extract_key_levels(levels, ref_close, max_each=2)
    if not key["resistance"] and not key["support"]:
        return []
    if bars_df.is_empty():
        out: list[dict[str, Any]] = []
        for side, items in (("resistance", key["resistance"]), ("support", key["support"])):
            for item in items:
                out.append({
                    "side": side,
                    "label": item["label"],
                    "value": item["value"],
                    "status": "intact",
                    "verdict": "尚未触及",
                })
        return out

    closes = [v for v in (_finite_float(x) for x in bars_df["close"].to_list()) if v is not None] if "close" in bars_df.columns else []
    highs = [v for v in (_finite_float(x) for x in bars_df["high"].to_list()) if v is not None] if "high" in bars_df.columns else []
    lows = [v for v in (_finite_float(x) for x in bars_df["low"].to_list()) if v is not None] if "low" in bars_df.columns else []
    if not closes:
        return []

    curr_close = closes[-1]
    period_high = max(highs) if highs else max(closes)
    period_low = min(lows) if lows else min(closes)

    checks: list[dict[str, Any]] = []
    for item in key["resistance"]:
        val = item["value"]
        if curr_close > val:
            status, verdict = "broken_up", "收盘有效突破"
        elif period_high >= val:
            status, verdict = "tested_rejected", "盘中触及未站稳"
        else:
            status, verdict = "intact", "尚未触及"
        checks.append({
            "side": "resistance",
            "label": item["label"],
            "value": val,
            "status": status,
            "verdict": verdict,
        })

    for item in key["support"]:
        val = item["value"]
        if curr_close < val:
            status, verdict = "broken_down", "收盘跌破失效"
        elif period_low <= val:
            status, verdict = "tested_held", "盘中回踩收回"
        else:
            status, verdict = "intact", "尚未触及"
        checks.append({
            "side": "support",
            "label": item["label"],
            "value": val,
            "status": status,
            "verdict": verdict,
        })
    return checks


# ================================================================
# 3. 历史报告查找与连续性上下文构建
# ================================================================

def find_previous_report(
    symbol: str,
    *,
    exclude_report_id: str | None = None,
    reports: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """查找同标的最近一条历史报告(可选排除指定报告 id)。"""
    from app.services import stock_reports

    all_reports = reports if reports is not None else stock_reports.list_reports()
    for rep in all_reports:
        if rep.get("symbol") != symbol:
            continue
        if exclude_report_id and rep.get("id") == exclude_report_id:
            continue
        return rep
    return None


def _ma20_side(row: dict[str, Any] | None) -> str:
    if not row:
        return ""
    c = _finite_float(row.get("close"))
    ma20 = _finite_float(row.get("ma20"))
    if c is None or ma20 is None or ma20 <= 0:
        return ""
    rel = (c - ma20) / ma20
    if rel > 0.003:
        return "上方"
    if rel < -0.003:
        return "下方"
    return "附近"


def _load_research_notes(data_dir: Path | None, symbol: str, asset_type: str) -> dict[str, Any]:
    if not data_dir or asset_type != "stock" or not symbol:
        return {"theses": [], "open_criteria": [], "thesis_count": 0, "criteria_count": 0}
    try:
        from app.custom.stock_research.store import ResearchStore

        entries = ResearchStore(data_dir).journal(symbol)
    except Exception as exc:  # noqa: BLE001
        logger.debug("读取个股研究笔记失败(跳过连续性注入): %s", exc)
        return {"theses": [], "open_criteria": [], "thesis_count": 0, "criteria_count": 0}

    theses = [
        {
            "title": str(e.get("title") or "").strip(),
            "statement": str(e.get("statement") or "").strip()[:120],
            "review_by": str(e.get("review_by") or ""),
        }
        for e in entries
        if e.get("kind") == "thesis"
    ][:3]
    open_criteria = [
        {
            "type": str(e.get("type") or ""),
            "statement": str(e.get("statement") or "").strip()[:120],
            "due": str(e.get("due") or ""),
            "status": str(e.get("status") or "open"),
        }
        for e in entries
        if e.get("kind") == "criterion" and str(e.get("status") or "open") not in _CLOSED_CRITERION_STATUSES
    ][:5]
    return {
        "theses": theses,
        "open_criteria": open_criteria,
        "thesis_count": len(theses),
        "criteria_count": len(open_criteria),
    }


def _resolve_prev_as_of(prev_report: dict[str, Any], dates: list[str]) -> str:
    explicit = _iso_date(prev_report.get("as_of"))
    if explicit:
        return explicit
    # 兼容存量报告: 取 <= created_at 日期部分的最新交易日
    created = _iso_date(prev_report.get("created_at"))
    if not created:
        return ""
    eligible = [d for d in dates if d <= created]
    return eligible[-1] if eligible else ""


def incremental_kline_window(bars_elapsed: int, total_rows: int) -> int:
    """增量模式下发送给 LLM 的 K 线窗口大小。"""
    target = max(_MIN_INCREMENTAL_WINDOW, bars_elapsed + 6)
    target = min(target, _MAX_INCREMENTAL_WINDOW)
    return min(total_rows, target)


def build_continuity_context(
    df: pl.DataFrame,
    prev_report: dict[str, Any] | None,
    *,
    data_dir: Path | None = None,
    symbol: str = "",
    asset_type: str = "stock",
    mode: str = "auto",
    max_incremental_bars: int = _AUTO_INCREMENTAL_MAX_BARS,
) -> dict[str, Any]:
    """构建跨次分析连续性评估与执行模式决策(严格按交易日)。"""
    norm_mode = mode if mode in {"auto", "full", "incremental"} else "auto"
    dates = [_iso_date(d) for d in df["date"].to_list()] if (not df.is_empty() and "date" in df.columns) else []
    curr_as_of = dates[-1] if dates else ""
    curr_row = df.tail(1).to_dicts()[0] if not df.is_empty() else None
    curr_close = _finite_float(curr_row.get("close")) if curr_row else None

    research_notes = _load_research_notes(data_dir, symbol, asset_type)

    if not prev_report:
        return {
            "has_previous": False,
            "requested_mode": norm_mode,
            "effective_mode": "full",
            "eligible_incremental": False,
            "mode_reason": "尚无同标的历史分析报告，执行完整分析",
            "parent_report_id": None,
            "prev_as_of": "",
            "curr_as_of": curr_as_of,
            "bars_elapsed": None,
            "aligned": False,
            "prev_close": None,
            "curr_close": curr_close,
            "price_change_pct": None,
            "prev_state": "",
            "prev_summary": "",
            "prev_digest": "",
            "level_checks": [],
            "ma20_shift": "",
            "status": "no_previous",
            "research_notes": research_notes,
            "thesis_count": research_notes["thesis_count"],
            "criteria_count": research_notes["criteria_count"],
        }

    prev_as_of = _resolve_prev_as_of(prev_report, dates)
    aligned = bool(prev_as_of and prev_as_of in dates)
    prev_idx = dates.index(prev_as_of) if aligned else -1
    bars_elapsed = (len(dates) - 1 - prev_idx) if aligned else None

    prev_row = df.row(prev_idx, named=True) if aligned else None
    prev_close = _finite_float(prev_report.get("close"))
    if prev_close is None and prev_row is not None:
        prev_close = _finite_float(prev_row.get("close"))

    price_change_pct = None
    if prev_close is not None and prev_close > 0 and curr_close is not None:
        price_change_pct = round((curr_close - prev_close) / prev_close * 100.0, 2)

    # 只取 prev_as_of 之后的交易日 K 线做触及核验
    new_bars_df = df.slice(prev_idx + 1) if (aligned and prev_idx + 1 < df.height) else df.head(0)
    level_checks = evaluate_levels_since(prev_report.get("levels"), prev_close, new_bars_df)

    prev_ma20_side = _ma20_side(prev_row)
    curr_ma20_side = _ma20_side(curr_row)
    ma20_shift = ""
    if prev_ma20_side and curr_ma20_side and prev_ma20_side != curr_ma20_side:
        ma20_shift = f"MA20位置从{prev_ma20_side}切换至{curr_ma20_side}"

    statuses = {c["status"] for c in level_checks}
    if "broken_up" in statuses or "broken_down" in statuses or ma20_shift:
        overall_status = "structure_broken"
    elif "tested_held" in statuses or "tested_rejected" in statuses:
        overall_status = "levels_tested"
    else:
        overall_status = "unchanged"

    auto_ok = aligned and bars_elapsed is not None and 1 <= bars_elapsed <= max_incremental_bars
    explicit_ok = aligned and bars_elapsed is not None and 0 <= bars_elapsed <= _EXPLICIT_INCREMENTAL_MAX_BARS

    if norm_mode == "full":
        effective_mode = "full"
        mode_reason = "按请求执行完整分析（已注入上次报告连续性核验）"
    elif norm_mode == "auto":
        if auto_ok:
            effective_mode = "incremental"
            mode_reason = f"距上次报告仅新增 {bars_elapsed} 个交易日（≤{max_incremental_bars}），自动采用增量连续分析"
        elif aligned and bars_elapsed == 0:
            effective_mode = "full"
            mode_reason = "与上次报告处于同一交易日，无新增 K 线，执行完整分析并承接脉络"
        elif aligned and bars_elapsed is not None and bars_elapsed > max_incremental_bars:
            effective_mode = "full"
            mode_reason = f"距上次报告已过 {bars_elapsed} 个交易日（>{max_incremental_bars}），自动切换为完整分析"
        else:
            effective_mode = "full"
            mode_reason = "历史报告交易日未对齐当前行情窗口，自动切换为完整分析"
    else:  # explicit incremental
        if explicit_ok:
            effective_mode = "incremental"
            mode_reason = f"按请求执行增量连续分析（新增 {bars_elapsed} 个交易日）"
        else:
            effective_mode = "full"
            mode_reason = "无历史报告或交易日跨度过大，已自动降级为完整分析"

    prev_content = str(prev_report.get("content") or "")
    prev_state = str(prev_report.get("state_tag") or "").strip() or extract_report_state(prev_content)

    return {
        "has_previous": True,
        "requested_mode": norm_mode,
        "effective_mode": effective_mode,
        "eligible_incremental": bool(auto_ok or (norm_mode == "incremental" and explicit_ok)),
        "mode_reason": mode_reason,
        "parent_report_id": prev_report.get("id"),
        "prev_as_of": prev_as_of,
        "curr_as_of": curr_as_of,
        "bars_elapsed": bars_elapsed,
        "aligned": aligned,
        "prev_close": round(prev_close, 4) if prev_close is not None else None,
        "curr_close": round(curr_close, 4) if curr_close is not None else None,
        "price_change_pct": price_change_pct,
        "prev_state": prev_state,
        "prev_summary": str(prev_report.get("summary") or "").strip(),
        "prev_digest": extract_report_digest(prev_content),
        "level_checks": level_checks,
        "ma20_shift": ma20_shift,
        "status": overall_status,
        "research_notes": research_notes,
        "thesis_count": research_notes["thesis_count"],
        "criteria_count": research_notes["criteria_count"],
    }


def compact_continuity_meta(ctx: dict[str, Any]) -> dict[str, Any]:
    """裁剪为适合随 NDJSON meta / 报告持久化下发的轻量结构(去除长摘要文本)。"""
    return {
        "has_previous": bool(ctx.get("has_previous")),
        "requested_mode": ctx.get("requested_mode"),
        "effective_mode": ctx.get("effective_mode"),
        "eligible_incremental": bool(ctx.get("eligible_incremental")),
        "mode_reason": ctx.get("mode_reason") or "",
        "parent_report_id": ctx.get("parent_report_id"),
        "prev_as_of": ctx.get("prev_as_of") or "",
        "curr_as_of": ctx.get("curr_as_of") or "",
        "bars_elapsed": ctx.get("bars_elapsed"),
        "aligned": bool(ctx.get("aligned")),
        "prev_close": ctx.get("prev_close"),
        "curr_close": ctx.get("curr_close"),
        "price_change_pct": ctx.get("price_change_pct"),
        "prev_state": ctx.get("prev_state") or "",
        "level_checks": ctx.get("level_checks") or [],
        "ma20_shift": ctx.get("ma20_shift") or "",
        "status": ctx.get("status") or "no_previous",
        "thesis_count": int(ctx.get("thesis_count") or 0),
        "criteria_count": int(ctx.get("criteria_count") or 0),
    }


def format_continuity_prompt_block(ctx: dict[str, Any]) -> str:
    """将连续性评估结果渲染为 LLM Prompt 区块。"""
    if not ctx or not ctx.get("has_previous"):
        return ""

    status_map = {
        "structure_broken": "关键位或均线结构已发生突破/跌破切换",
        "levels_tested": "关键价位已被盘中触及测试，但收盘尚未有效突破/跌破",
        "unchanged": "核心价位结构尚未被触及",
    }
    lines = [
        "## 跨次分析连续性核验（程序计算）",
        f"- 上次报告交易日: {ctx.get('prev_as_of') or '未知'}"
        + (f"（收盘 {_finite_float(ctx['prev_close']):.2f}）" if _finite_float(ctx.get("prev_close")) is not None else ""),
        f"- 上次报告状态: {ctx.get('prev_state') or '未标注'}",
        f"- 本次交易日: {ctx.get('curr_as_of') or '未知'}"
        + (f"（收盘 {_finite_float(ctx['curr_close']):.2f}）" if _finite_float(ctx.get("curr_close")) is not None else ""),
    ]
    if ctx.get("bars_elapsed") is not None:
        chg = _finite_float(ctx.get("price_change_pct"))
        chg_text = f"，区间涨跌幅 {chg:+.2f}%" if chg is not None else ""
        lines.append(f"- 交易日跨度: 新增 {ctx['bars_elapsed']} 个交易日{chg_text}")
    lines.append(f"- 分析模式: {ctx.get('effective_mode')}（{ctx.get('mode_reason') or ''}）")
    lines.append(f"- 结构连续性结论: {status_map.get(ctx.get('status', ''), '常规追踪')}")
    if ctx.get("ma20_shift"):
        lines.append(f"- 均线位置变化: {ctx['ma20_shift']}")

    checks = ctx.get("level_checks") or []
    if checks:
        lines.append("")
        lines.append("### 上次关键价位核验")
        for item in checks:
            side_cn = "压力" if item.get("side") == "resistance" else "支撑"
            val = _finite_float(item.get("value"))
            val_txt = f"{val:.2f}" if val is not None else "—"
            lines.append(f"- {side_cn} {item.get('label')} ({val_txt}): {item.get('verdict')}")

    digest = (ctx.get("prev_digest") or "").strip()
    if digest:
        lines.append("")
        lines.append("### 上次报告核心结论摘录（仅作对比参照，须以本次数据重新核实）")
        lines.append(digest)

    notes = ctx.get("research_notes") or {}
    theses = notes.get("theses") or []
    criteria = notes.get("open_criteria") or []
    if theses or criteria:
        lines.append("")
        lines.append("### 用户个人研究笔记（客观核对，不得编造）")
        for t in theses:
            due = f" [复核:{t['review_by']}]" if t.get("review_by") else ""
            lines.append(f"- 论点「{t.get('title') or '未命名'}」{due}: {t.get('statement')}")
        for c in criteria:
            due = f" [截止:{c['due']}]" if c.get("due") else ""
            lines.append(f"- 待核验判据({c.get('type') or 'criterion'}){due}: {c.get('statement')}")

    return "\n".join(lines)
