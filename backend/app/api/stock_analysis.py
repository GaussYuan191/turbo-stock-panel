"""个股分析 API — 关键价位 + AI 四维分析 + 报告持久化。

路由前缀: /api/stock-analysis

端点:
  GET  /levels?symbol=         11 类关键价位(图表 markLine 数据源)
  POST /analyze                AI 流式四维分析(NDJSON)
  GET  /reports                历史报告列表
  POST /reports                保存一条报告
  DELETE /reports/{report_id}  删除一条报告
"""
from __future__ import annotations

import logging
import math
import re
from datetime import timedelta
from typing import Literal

import polars as pl
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.indicators.levels import compute_levels, summarize_levels
from app.market_time import cn_today
from app.services import stock_followup, stock_reports
from app.services.ndjson_heartbeat import with_heartbeat
from app.services.stock_analyzer import analyze_stock_stream
from app.services.stock_continuity import (
    build_continuity_context,
    compact_continuity_meta,
    extract_report_state,
    find_previous_report,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/stock-analysis", tags=["stock-analysis"])


@router.get("/research-score")
def research_score(request: Request, symbol: str, flow: str = Query("", max_length=160)):
    from app.services.research_score import diagnose

    if not re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", symbol):
        raise HTTPException(400, "无效的股票代码")
    repo = request.app.state.repo
    if repo.resolve_asset_type(symbol) != "stock":
        raise HTTPException(400, "研究评分仅支持 A 股股票")
    return diagnose(repo, symbol, flow)


@router.get("/messages")
def stock_messages(request: Request, symbol: str, kind: str, name: str = ""):
    from app.services.stock_messages import MessagesUnavailableError, get_stock_messages

    if not re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", symbol) or kind not in {"news", "announcements"}:
        raise HTTPException(400, "无效的股票代码或消息类型")
    if request.app.state.repo.resolve_asset_type(symbol) != "stock":
        raise HTTPException(400, "个股消息目前仅支持 A 股股票")
    try:
        return {"symbol": symbol, "kind": kind, "items": get_stock_messages(symbol, kind, name)}
    except MessagesUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc


def _to_float_list(series: pl.Series) -> list:
    """polars Series → JSON 安全的 float 列表(null/NaN → None)。"""
    out: list = []
    for v in series.to_list():
        if v is None:
            out.append(None)
            continue
        try:
            f = float(v)
            out.append(round(f, 2) if math.isfinite(f) else None)
        except (TypeError, ValueError):
            out.append(None)
    return out


def _build_series(df: pl.DataFrame) -> dict:
    """提取带状指标(布林带 / Keltner通道 / ATR止损)的每日时间序列。

    这些指标的本质是"每日一条线",随 MA/ATR/σ 漂移,画成曲线才能体现通道形态。
    其余固定价位(枢轴/前高前低等)不在此,仍用水平 markLine。

    返回结构(每个 value 都是按日期对齐的数组):
      {
        "boll":      {"upper": [...], "lower": [...]},
        "keltner_s": {"upper": [...], "lower": [...]},   # 短期 MA20±2ATR
        "keltner_m": {"upper": [...], "lower": [...]},   # 中期 MA60±2.5ATR
        "keltner_l": {"upper": [...], "lower": [...]},   # 长期 MA120±3ATR
        "atr":       {"stop_loss": [...], "take_profit": [...]},  # close∓2ATR
      }
    """
    if df.is_empty() or "close" not in df.columns:
        return {}

    out: dict[str, dict] = {}
    close = df["close"]
    has_atr = "atr_14" in df.columns

    # 布林带(上/下/中轨;中轨 = MA20,数据层已预计算)
    if "boll_upper" in df.columns and "boll_lower" in df.columns:
        out["boll"] = {
            "upper": _to_float_list(df["boll_upper"]),
            "lower": _to_float_list(df["boll_lower"]),
            "mid": _to_float_list(df["ma20"]) if "ma20" in df.columns else None,
        }

    # Keltner 通道三档(需要 ATR)
    if has_atr:
        atr = df["atr_14"]
        # MA120 现场算(不在预计算列中)
        ma120 = df.select(pl.col("close").rolling_mean(120))["close"] if df.height >= 120 else None

        def _channel(ma: pl.Series, n: float) -> dict:
            return {
                "upper": _to_float_list(ma + n * atr),
                "lower": _to_float_list(ma - n * atr),
            }

        if "ma20" in df.columns:
            out["keltner_s"] = _channel(df["ma20"], 2.0)
        if "ma60" in df.columns:
            out["keltner_m"] = _channel(df["ma60"], 2.5)
        if ma120 is not None:
            out["keltner_l"] = _channel(ma120, 3.0)

        # ATR 止损/止盈: close ± 2×ATR(跟随行情漂移的动态止损线)
        out["atr"] = {
            "stop_loss": _to_float_list(close - 2 * atr),
            "take_profit": _to_float_list(close + 2 * atr),
        }

    return out


@router.get("/levels")
def get_levels(
    request: Request,
    symbol: str = Query(..., description="标的代码,如 000001.SZ"),
    days: int = Query(120, ge=30, le=500, description="计算样本天数"),
):
    """计算 11 类关键价位(成交密集区压力支撑 / 枢轴点 / 前高前低 /
    布林带 / Keltner短中长 / ATR止损 / 缺口 / 斐波那契 / 整数关口)。

    返回 {levels: {sr, pivot, extreme, boll, keltner_s, keltner_m, keltner_l,
    atr_stop, gap, fib, round}, close, summary, dates, series}。
    前端按 levels 的 key 渲染开关按钮,逐组显隐 markLine / 曲线。
    """
    if not symbol:
        raise HTTPException(400, "symbol 不能为空")

    repo = request.app.state.repo
    end = cn_today()
    start = end - timedelta(days=days * 2)
    # 按资产类型分流: ETF/指数走独立 enriched 存储, 股票保持原路径
    df = repo.get_daily_asset(repo.resolve_asset_type(symbol), symbol, start, end)
    if df.is_empty():
        return {"levels": {"sr": [], "pivot": [], "extreme": [],
                           "boll": [], "keltner_s": [], "keltner_m": [], "keltner_l": [],
                           "atr_stop": [], "gap": [], "fib": [], "round": []},
                "close": None, "summary": "无数据", "symbol": symbol,
                "dates": [], "series": {}}

    levels = compute_levels(df)
    close = float(df.tail(1)["close"][0]) if "close" in df.columns else None
    # 日期 + 带状曲线序列(供前端画 Keltner/ATR/布林带曲线)
    dates = df["date"].to_list()
    series = _build_series(df)
    return {
        "levels": levels,
        "close": close,
        "summary": summarize_levels(levels, close),
        "symbol": symbol,
        "dates": [str(d) for d in dates],
        "series": series,
    }


class AnalyzeRequest(BaseModel):
    """AI 个股分析请求。"""
    symbol: str
    focus: str = ""  # 可选:用户追加的分析关注点
    mode: Literal["auto", "full", "incremental"] = "auto"


@router.get("/continuity")
def get_continuity(
    request: Request,
    symbol: str = Query(..., description="标的代码,如 000001.SZ"),
    mode: Literal["auto", "full", "incremental"] = Query("auto"),
):
    """预览指定标的的跨次分析连续性评估(不调用 LLM)。"""
    if not symbol:
        raise HTTPException(400, "symbol 不能为空")
    repo = request.app.state.repo
    end = cn_today()
    start = end - timedelta(days=180)
    asset_type = repo.resolve_asset_type(symbol)
    df = repo.get_daily_asset(asset_type, symbol, start, end)
    prev_report = find_previous_report(symbol)
    ctx = build_continuity_context(
        df,
        prev_report,
        data_dir=repo.store.data_dir,
        symbol=symbol,
        asset_type=asset_type,
        mode=mode,
    )
    return compact_continuity_meta(ctx)


@router.post("/analyze")
async def analyze_stock(request: Request, req: AnalyzeRequest):
    """AI 个股四维分析 — NDJSON 流式返回。

    组合 K 线(技术指标)+ 财务表 + 关键价位 + 跨次连续性核验 →
    流式调用 LLM → 逐 chunk 以 NDJSON 推给前端(每行一个 JSON)。
    """
    if not req.symbol:
        raise HTTPException(400, "symbol 不能为空")

    repo = request.app.state.repo
    data_dir = repo.store.data_dir

    async def stream_gen():
        async for chunk in with_heartbeat(
            analyze_stock_stream(repo, data_dir, req.symbol, req.focus, mode=req.mode)
        ):
            yield chunk + "\n"

    return StreamingResponse(
        stream_gen(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ================================================================
# 报告 CRUD(历史报告持久化)
# ================================================================

class SaveReportRequest(BaseModel):
    """保存一条 AI 个股分析报告。"""
    symbol: str
    name: str = ""
    focus: str = ""
    content: str
    summary: str = ""
    close: float | None = None
    levels: dict | None = None
    as_of: str = ""
    analysis_mode: str = "full"
    parent_report_id: str | None = None
    continuity: dict | None = None
    state_tag: str = ""


class FollowupRequest(BaseModel):
    """报告后自由追问请求。"""
    question: str


@router.get("/reports")
def list_reports(request: Request):
    """获取全部历史报告(按时间降序,后端已裁剪到上限)。"""
    return {"reports": stock_reports.list_reports()}


@router.post("/reports")
def save_report(request: Request, req: SaveReportRequest):
    """保存一条报告。"""
    state_tag = (req.state_tag or "").strip() or extract_report_state(req.content)
    report = stock_reports.save_report({
        "symbol": req.symbol,
        "name": req.name,
        "focus": req.focus,
        "content": req.content,
        "summary": req.summary,
        "close": req.close,
        "levels": req.levels,
        "as_of": req.as_of,
        "analysis_mode": req.analysis_mode or "full",
        "parent_report_id": req.parent_report_id,
        "continuity": req.continuity,
        "state_tag": state_tag,
    })
    return {"ok": True, "report": report}


@router.delete("/reports/{report_id}")
def delete_report(request: Request, report_id: str):
    """删除一条报告(级联清理追问线程)。"""
    ok = stock_reports.delete_report(report_id)
    return {"ok": ok}


# ================================================================
# 报告后自由追问（Free Chat + Prefix Cache + 幻觉隔离）
# ================================================================

@router.get("/reports/{report_id}/followups")
def get_followups(request: Request, report_id: str):
    """读取指定报告的历史追问线程。"""
    return stock_followup.get_thread_public(report_id)


@router.post("/reports/{report_id}/followups")
async def post_followup(request: Request, report_id: str, req: FollowupRequest):
    """对指定报告发起一轮自由追问(NDJSON 流)。"""
    q = (req.question or "").strip()
    if not q:
        raise HTTPException(400, "追问内容不能为空")
    if len(q) > stock_followup.MAX_QUESTION_LEN:
        raise HTTPException(400, f"追问内容过长(上限 {stock_followup.MAX_QUESTION_LEN} 字)")
    if not stock_reports.get_report(report_id):
        raise HTTPException(404, "未找到对应的分析报告")

    repo = request.app.state.repo
    data_dir = repo.store.data_dir

    async def stream_gen():
        async for chunk in with_heartbeat(
            stock_followup.followup_stock_stream(repo, data_dir, report_id, q)
        ):
            yield chunk + "\n"

    return StreamingResponse(
        stream_gen(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.delete("/reports/{report_id}/followups")
def clear_followups(request: Request, report_id: str):
    """清空指定报告的追问历史。"""
    stock_followup.clear_thread(report_id)
    return {"ok": True}
