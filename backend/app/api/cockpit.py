"""今日作战室 (Cockpit) 轻量聚合 API (/api/cockpit)."""
from __future__ import annotations

from fastapi import APIRouter, Query, Request

from app.services.cockpit import build_cockpit_snapshot

router = APIRouter(prefix="/api/cockpit", tags=["cockpit"])


@router.get("/snapshot")
def get_cockpit_snapshot(
    request: Request,
    session: str | None = Query(
        default=None,
        description="可选手动覆盖时段: pre_open | auction | intraday | tail | post_close",
    ),
):
    repo = getattr(request.app.state, "repo", None)
    quote_service = getattr(request.app.state, "quote_service", None)
    strategy_engine = getattr(request.app.state, "strategy_engine", None)
    data_dir = repo.store.data_dir
    return build_cockpit_snapshot(
        repo,
        quote_service,
        data_dir,
        session_override=session,
        strategy_engine=strategy_engine,
    )
