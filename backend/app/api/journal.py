"""每日复盘总结 API (/api/journal)。

薄路由层: 参数校验 + 调用 app.services.journal + NDJSON 流式封装。
"""
from __future__ import annotations

from datetime import date as date_cls
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.services import journal as journal_svc
from app.services.ndjson_heartbeat import with_heartbeat

router = APIRouter(prefix="/api/journal", tags=["journal"])


class JournalUpsertRequest(BaseModel):
    title: str = ""
    market_cycle: str = "混沌震荡"
    market_difficulty: str = "结构机会"
    mindset: str = "冷静客观"
    discipline_score: int = Field(default=3, ge=1, le=5)
    behavior_tags: list[str] = Field(default_factory=list)
    sections: dict[str, str] = Field(default_factory=dict)
    tomorrow_plans: list[dict[str, Any]] = Field(default_factory=list)
    prev_plan_date: str | None = None
    prev_plan_verdicts: list[dict[str, Any]] = Field(default_factory=list)
    trade_notes: list[dict[str, Any]] = Field(default_factory=list)
    knowledge_links: list[dict[str, str]] = Field(default_factory=list)
    market_snapshot: dict[str, Any] | None = None


class JournalDraftRequest(BaseModel):
    trade_date: str | None = None
    raw_notes: str = ""
    mindset: str = "冷静客观"
    discipline_score: int = Field(default=3, ge=1, le=5)
    behavior_tags: list[str] = Field(default_factory=list)
    prev_plan_verdicts: list[dict[str, Any]] = Field(default_factory=list)


class PeriodSummaryRequest(BaseModel):
    days: int = Field(default=20, ge=5, le=90)


def _parse_optional_date(raw: str | None, field_name: str = "date") -> date_cls | None:
    if not raw:
        return None
    try:
        return date_cls.fromisoformat(raw)
    except ValueError as err:
        raise HTTPException(400, f"{field_name} 格式应为 YYYY-MM-DD, 收到: {raw}") from err


@router.get("/meta")
def get_meta():
    return journal_svc.get_journal_meta()


@router.get("/snapshot")
def get_snapshot(
    request: Request,
    date: str | None = Query(default=None, description="目标交易日 YYYY-MM-DD, 缺省取最新数据日"),
):
    target_date = _parse_optional_date(date, "date")
    repo = getattr(request.app.state, "repo", None)
    quote_service = getattr(request.app.state, "quote_service", None)
    depth_service = getattr(request.app.state, "depth_service", None)
    return journal_svc.build_journal_snapshot(
        repo, quote_service, depth_service, target_date=target_date,
    )


@router.get("/entries")
def list_entries(
    limit: int = Query(default=90, ge=1, le=500),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
):
    try:
        entries = journal_svc.list_entries(limit=limit, start=start, end=end)
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    return {"entries": entries}


@router.get("/entries/{trade_date}")
def get_entry(trade_date: str):
    try:
        entry = journal_svc.get_entry(trade_date)
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    if entry is None:
        raise HTTPException(404, f"未找到 {trade_date} 的复盘总结")
    return {"entry": entry}


@router.put("/entries/{trade_date}")
def upsert_entry(trade_date: str, req: JournalUpsertRequest):
    try:
        saved = journal_svc.upsert_entry(trade_date, req.model_dump())
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    return {"ok": True, "entry": saved}


@router.delete("/entries/{trade_date}")
def delete_entry(trade_date: str):
    try:
        ok = journal_svc.delete_entry(trade_date)
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    if not ok:
        raise HTTPException(404, f"未找到 {trade_date} 的复盘总结")
    return {"ok": True}


@router.post("/entries/{trade_date}/plans/{plan_id}/to-monitor")
def plan_to_monitor(trade_date: str, plan_id: str, request: Request):
    from app.api.monitor_rules import _sync_engine
    from app.services import preferences

    repo = getattr(request.app.state, "repo", None)
    data_dir = repo.store.data_dir
    try:
        res = journal_svc.plan_to_monitor_rule(
            trade_date,
            plan_id,
            data_dir,
            repo,
            default_channels=preferences.get_webhook_default_channels(),
        )
    except KeyError as err:
        raise HTTPException(404, str(err)) from err
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    _sync_engine(request)
    return {"ok": True, **res}


@router.post("/entries/{trade_date}/verify-plans")
def verify_plans(trade_date: str, request: Request):
    repo = getattr(request.app.state, "repo", None)
    try:
        return journal_svc.verify_prev_plans(trade_date, repo)
    except ValueError as err:
        raise HTTPException(400, str(err)) from err


@router.get("/stats")
def get_stats(days: int = Query(default=30, ge=5, le=365)):
    return journal_svc.build_journal_stats(days=days)


@router.get("/export")
def export_markdown(
    date: str | None = Query(default=None, description="指定单日 YYYY-MM-DD; 为空则导出周期汇总"),
    days: int = Query(default=5, ge=1, le=90),
):
    if date:
        try:
            entry = journal_svc.get_entry(date)
        except ValueError as err:
            raise HTTPException(400, str(err)) from err
        if entry is None:
            raise HTTPException(404, f"未找到 {date} 的复盘总结")
        return {
            "filename": f"复盘总结_{entry['trade_date']}.md",
            "markdown": journal_svc.export_entry_markdown(entry),
        }
    return {
        "filename": f"周期复盘汇总_近{days}日.md",
        "markdown": journal_svc.export_period_markdown(days=days),
    }


@router.post("/draft")
async def stream_draft(request: Request, req: JournalDraftRequest):
    target_date = _parse_optional_date(req.trade_date, "trade_date")
    repo = getattr(request.app.state, "repo", None)
    quote_service = getattr(request.app.state, "quote_service", None)
    depth_service = getattr(request.app.state, "depth_service", None)

    async def stream_gen():
        async for chunk in with_heartbeat(
            journal_svc.draft_journal_stream(
                repo,
                quote_service,
                depth_service,
                trade_date=target_date,
                raw_notes=req.raw_notes,
                mindset=req.mindset,
                discipline_score=req.discipline_score,
                behavior_tags=req.behavior_tags,
                prev_plan_verdicts=req.prev_plan_verdicts,
            ),
        ):
            yield chunk + "\n"

    return StreamingResponse(
        stream_gen(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/period-summary")
async def stream_period_summary(req: PeriodSummaryRequest):
    async def stream_gen():
        async for chunk in with_heartbeat(
            journal_svc.period_summary_stream(days=req.days),
        ):
            yield chunk + "\n"

    return StreamingResponse(
        stream_gen(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class WeeklyCoachRequest(BaseModel):
    days: int = Field(7, ge=5, le=90)
    use_ai: bool = True


@router.post("/weekly-coach")
async def weekly_coach(request: Request, req: WeeklyCoachRequest):
    """T10 周度个人交易体检教练（无 AI Key 时自动输出纯统计结构化周报）."""
    from app.services.weekly_coach import generate_weekly_coach_report

    repo = getattr(request.app.state, "repo", None)
    data_dir = repo.store.data_dir
    strategy_engine = getattr(request.app.state, "strategy_engine", None)
    return await generate_weekly_coach_report(
        data_dir,
        strategy_engine=strategy_engine,
        days=req.days,
        use_ai=req.use_ai,
    )
