"""AI 大盘复盘 API — 多时段流式复盘 + 上下文装配 + 报告持久化 + 龙虎榜 + 盘前风向标。

路由前缀: /api/market-recap

端点:
  GET  /context                多时段上下文(外围市场 / 实时快讯 / 自选股联动 / 推荐时段)
  POST /analyze                AI 流式大盘复盘(NDJSON)
  GET  /reports                历史复盘列表
  POST /reports                保存一条复盘报告
  DELETE /reports/{report_id}  删除一条复盘报告
  GET  /dragon-tiger           龙虎榜三榜 (fuyao 专有, 历史按日缓存)
  GET  /auction-benchmark      盘前风向标 (fuyao 专有, 含当日/次日真实收益)
"""
from __future__ import annotations

import logging
from datetime import date as date_cls
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.services import auction_benchmark, dragon_tiger, market_recap_reports, preferences
from app.services.market_recap import recap_market_stream
from app.services.market_recap_context import (
    VALID_REVIEW_SLOTS,
    build_recap_context_bundle,
    recommend_slot,
)
from app.services.ndjson_heartbeat import with_heartbeat

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/market-recap", tags=["market-recap"])


class AnalyzeRequest(BaseModel):
    """AI 大盘复盘请求。"""
    as_of: str | None = None              # 可选:复盘日期(YYYY-MM-DD),缺省取最新有数据日
    focus: str = ""                       # 可选:用户追加的复盘关注点
    slot: str = "post_close"              # 复盘时段: pre_open/morning/midday/late_session/post_close
    watchlist_group_id: str | None = None # 可选:自选分组 id
    include_watchlist: bool = True        # 是否注入自选股联动上下文


@router.get("/context")
def get_review_context(
    request: Request,
    as_of: str | None = Query(default=None, description="复盘目标日 YYYY-MM-DD, 缺省取最新"),
    slot: str | None = Query(default=None, description="复盘时段, 缺省按当前北京时间自动推荐"),
    watchlist_group_id: str | None = Query(default=None, description="自选分组 id"),
    refresh: bool = Query(default=False, description="是否跳过 60s 缓存强制刷新外围与快讯"),
):
    """获取复盘上下文(外围市场走势 + 实时财经快讯 + 自选股联动 + 推荐时段)。"""
    target_date: date_cls | None = None
    if as_of:
        try:
            target_date = date_cls.fromisoformat(as_of)
        except ValueError as err:
            raise HTTPException(400, f"as_of 格式应为 YYYY-MM-DD, 收到: {as_of}") from err

    if slot is not None:
        if slot not in VALID_REVIEW_SLOTS:
            raise HTTPException(400, f"slot 无效: {slot}")
        active_slot = slot
    else:
        active_slot = recommend_slot()

    repo = request.app.state.repo
    quote_service = getattr(request.app.state, "quote_service", None)
    return build_recap_context_bundle(
        repo,
        quote_service,
        as_of=target_date,
        slot=active_slot,
        watchlist_group_id=watchlist_group_id,
        include_watchlist=True,
        refresh=refresh,
    )


@router.get("/dragon-tiger")
def get_dragon_tiger(
    request: Request,
    date: str | None = Query(default=None, description="复盘目标日 YYYY-MM-DD, 缺省取最近已发布交易日"),
):
    """龙虎榜三榜 (全部/机构/游资)。fuyao 专有, 未配置时 state=source_unavailable。

    非交易日/当日未发布由服务层自动回退到上一交易日 (state=fallback_prev)。
    """
    target = None
    if date:
        try:
            target = date_cls.fromisoformat(date)
        except ValueError:
            raise HTTPException(400, f"date 格式应为 YYYY-MM-DD, 收到: {date}")
    return dragon_tiger.get_dragon_tiger(
        request.app.state.repo.store.data_dir, target
    )


@router.get("/auction-benchmark")
def get_auction_benchmark(
    request: Request,
    date: str | None = Query(default=None, description="复盘目标日 YYYY-MM-DD, 缺省取最近交易日"),
):
    """盘前风向标 (同花顺竞价筛选名单 + 当日/次日真实收益)。

    fuyao 专有, 未配置时 state=source_unavailable; 非交易日由服务层自动回退。
    """
    target = None
    if date:
        try:
            target = date_cls.fromisoformat(date)
        except ValueError:
            raise HTTPException(400, f"date 格式应为 YYYY-MM-DD, 收到: {date}")
    return auction_benchmark.get_auction_benchmark(
        request.app.state.repo.store.data_dir, target
    )


@router.post("/analyze")
async def analyze_market(request: Request, req: AnalyzeRequest):
    """AI 大盘复盘 — 按时段流式返回(NDJSON)。

    装配市场总览(指数/涨跌/连板/封板/板块/情绪雷达) + 外围 + 实时快讯 + 自选联动 →
    分时段复盘提示词 → 流式调用 LLM → 逐 chunk 以 NDJSON 推给前端。
    """
    repo = request.app.state.repo
    quote_service = getattr(request.app.state, "quote_service", None)
    depth_service = getattr(request.app.state, "depth_service", None)

    if req.slot not in VALID_REVIEW_SLOTS:
        raise HTTPException(400, f"slot 无效: {req.slot}")

    as_of = None
    if req.as_of:
        try:
            as_of = date_cls.fromisoformat(req.as_of)
        except ValueError:
            raise HTTPException(400, f"as_of 格式应为 YYYY-MM-DD,收到: {req.as_of}")

    async def stream_gen():
        async for chunk in with_heartbeat(
            recap_market_stream(
                repo,
                quote_service,
                depth_service,
                as_of,
                req.focus,
                slot=req.slot,
                watchlist_group_id=req.watchlist_group_id,
                include_watchlist=req.include_watchlist,
            ),
        ):
            yield chunk + "\n"

    return StreamingResponse(
        stream_gen(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ================================================================
# 报告 CRUD(历史复盘持久化)
# ================================================================

class SaveReportRequest(BaseModel):
    """保存一条 AI 大盘复盘报告。"""
    as_of: str
    slot: str | None = None
    focus: str = ""
    content: str
    summary: str = ""
    benchmark_at: int | None = None
    seal_quality: Literal["corrected", "uncorrected", "missing", "unknown"] | None = None
    emotion_score: int | None = None
    emotion_label: str = ""
    push: bool = False  # 是否显式外发推送(manual 模式下需显式传 true)


@router.get("/reports")
def list_reports(request: Request):
    """获取全部历史复盘(按时间降序,后端已裁剪到上限)。"""
    return {"reports": market_recap_reports.list_reports()}


@router.post("/verify")
def verify_reports(request: Request):
    return market_recap_reports.verify_reports(request.app.state.repo)


@router.post("/reports")
def save_report(request: Request, req: SaveReportRequest):
    """保存一条复盘报告。req.push=True 或 review_push_mode=auto 时才推送到外部渠道。"""
    slot_val = req.slot if req.slot in VALID_REVIEW_SLOTS else "post_close"
    report = market_recap_reports.save_report({
        "as_of": req.as_of,
        "slot": slot_val,
        "focus": req.focus,
        "content": req.content,
        "summary": req.summary,
        "seal_quality": req.seal_quality,
        "benchmark_at": req.benchmark_at,
        "emotion_score": req.emotion_score,
        "emotion_label": req.emotion_label,
    })
    # 推送门控: manual 模式需显式 push=True; auto 模式保持归档即推。
    # 内部 try/except 静默降级, 不影响归档返回值。
    if req.push or preferences.get_review_push_mode() == "auto":
        from app.jobs.daily_pipeline import _maybe_push_review
        push_meta = {
            "as_of": req.as_of,
            "emotion_label": req.emotion_label,
        }
        if req.slot in VALID_REVIEW_SLOTS:
            push_meta["slot"] = req.slot
        _maybe_push_review(req.content, push_meta)
    return {"ok": True, "report": report}


@router.delete("/reports/{report_id}")
def delete_report(request: Request, report_id: str):
    """删除一条复盘报告。"""
    ok = market_recap_reports.delete_report(report_id)
    return {"ok": ok}
