"""K-line strategy blind-box training extension routes."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from app.extensions.contracts import BACKEND_EXTENSION_API_VERSION
from app.extensions.registry import BackendExtensionRegistrar

from .scenarios import (
    MIN_BARS_REQUIRED,
    SIMULATED_SCENARIO_CONFIGS,
    NoRealDataError,
    count_real_candidates,
    draw_real_blind_box,
    draw_simulated_blind_box,
)
from .store import (
    BlindBoxPayload,
    BlindBoxRequest,
    CreateRoundRequest,
    CreateSessionRequest,
    KlineTrainingStore,
    TrainingSessionRecord,
    TrainingStatusResponse,
)

EXTENSION_ID = "kline-training"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION
router = APIRouter(prefix="/api/custom/kline-training", tags=["kline-training"])


def setup(registrar: BackendExtensionRegistrar) -> None:
    registrar.include_router(router)


def _get_repo(request: Request):
    return getattr(request.app.state, "repo", None)


def _get_store(request: Request) -> KlineTrainingStore:
    data_dir = getattr(request.app.state, "data_dir", None)
    if data_dir is None:
        repo = _get_repo(request)
        store = getattr(repo, "store", None)
        data_dir = getattr(store, "data_dir", None)
    if data_dir is None:
        raise HTTPException(503, "数据目录尚未初始化")
    return KlineTrainingStore(Path(data_dir))


@router.get("/status", response_model=TrainingStatusResponse)
def status(request: Request) -> TrainingStatusResponse:
    repo = _get_repo(request)
    return TrainingStatusResponse(
        real_stock_count=count_real_candidates(repo, min_bars=MIN_BARS_REQUIRED),
        min_bars_required=MIN_BARS_REQUIRED,
        simulated_count=len(SIMULATED_SCENARIO_CONFIGS),
    )


@router.get("/sessions", response_model=list[TrainingSessionRecord])
def list_sessions(request: Request) -> list[TrainingSessionRecord]:
    return _get_store(request).list_sessions()


@router.post("/sessions", response_model=TrainingSessionRecord)
def create_session(
    request: Request,
    payload: CreateSessionRequest,
) -> TrainingSessionRecord:
    return _get_store(request).create_session(payload)


@router.delete("/sessions/{session_id}")
def delete_session(request: Request, session_id: str) -> dict[str, bool]:
    deleted = _get_store(request).delete_session(session_id)
    if not deleted:
        raise HTTPException(404, "未找到对应的策略训练档案")
    return {"ok": True}


@router.post("/sessions/{session_id}/rounds", response_model=TrainingSessionRecord)
def append_round(
    request: Request,
    session_id: str,
    payload: CreateRoundRequest,
) -> TrainingSessionRecord:
    updated = _get_store(request).append_round(session_id, payload)
    if updated is None:
        raise HTTPException(404, "未找到对应的策略训练档案")
    return updated


@router.post("/blind-box", response_model=BlindBoxPayload)
def draw_blind_box(
    request: Request,
    payload: BlindBoxRequest,
) -> BlindBoxPayload:
    exclude = set(payload.exclude_keys)
    if payload.data_source == "simulated":
        return draw_simulated_blind_box(
            exclude,
            scenario_idx=payload.scenario_idx,
        )
    repo = _get_repo(request)
    try:
        return draw_real_blind_box(repo, exclude)
    except NoRealDataError as exc:
        raise HTTPException(422, str(exc)) from exc
