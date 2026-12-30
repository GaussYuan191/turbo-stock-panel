"""AI Trade Analysis backend extension (/api/custom/trade-ai-analysis)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.api.auth import require_management
from app.extensions.contracts import BACKEND_EXTENSION_API_VERSION
from app.extensions.registry import BackendExtensionRegistrar
from app.services.ndjson_heartbeat import with_heartbeat
from app.strategy import lots as lots_domain

from . import ab_backtest, analyzer, parser, service, store
from .schemas import (
    ABBacktestRequest,
    AIAnalyzeRequest,
    AICritiqueABRequest,
    DiagnoseRequest,
    GenerateStrategyRequest,
    ParseTradesRequest,
    RefineStrategyRequest,
    SaveSessionRequest,
    SaveStrategyRequest,
    TradingProfile,
)

EXTENSION_ID = "trade-ai-analysis"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION
router = APIRouter(prefix="/api/custom/trade-ai-analysis", tags=["trade-ai-analysis"])
_MANAGE = [Depends(require_management)]


def setup(registrar: BackendExtensionRegistrar) -> None:
    registrar.include_router(router)


def _data_dir(request: Request) -> Path:
    return request.app.state.repo.store.data_dir


def _known_symbols(request: Request) -> set[str]:
    repo = getattr(request.app.state, "repo", None)
    if repo is None:
        return set()
    try:
        df = repo.get_instruments()
        if df is not None and not df.is_empty() and "symbol" in df.columns:
            return set(df["symbol"].to_list())
    except Exception:  # noqa: BLE001
        pass
    return set()


def _ndjson_response(async_gen):
    async def _wrapped():
        async for item in with_heartbeat(async_gen):
            if isinstance(item, dict):
                yield json.dumps(item, ensure_ascii=False) + "\n"
            else:
                yield str(item)

    return StreamingResponse(_wrapped(), media_type="application/x-ndjson")


@router.get("/status")
def get_status(request: Request) -> dict[str, Any]:
    repo = getattr(request.app.state, "repo", None)
    data_dir = repo.store.data_dir if repo is not None else None
    closed_count = 0
    accounts: list[str] = []
    if data_dir is not None:
        closed = lots_domain.load_closed_trades(data_dir)
        closed_count = len(closed)
        acc_set = {
            str(t.get("account") or lots_domain.DEFAULT_ACCOUNT).strip()
            for t in closed
            if isinstance(t, dict)
        }
        accounts = sorted(acc_set)

    latest_date = None
    if repo is not None:
        try:
            ld = repo.enriched_latest_date()
            latest_date = ld.isoformat() if ld is not None else None
        except Exception:  # noqa: BLE001
            latest_date = None

    return {
        **service.task_ai_status("trade_ai.diagnose"),
        "closed_trades_count": closed_count,
        "accounts": accounts,
        "enriched_latest_date": latest_date,
    }


@router.post("/parse-trades")
def parse_trades(req: ParseTradesRequest, request: Request):
    try:
        return parser.parse_trades_sandbox(
            req,
            _data_dir(request),
            known_symbols=_known_symbols(request),
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.post("/diagnose")
def diagnose(req: DiagnoseRequest, request: Request):
    repo = getattr(request.app.state, "repo", None)
    if not req.paired_trades:
        raise HTTPException(status_code=400, detail="请先解析至少一笔已配对交易后再进行诊断")
    return analyzer.diagnose_trades(repo, req.paired_trades, req.open_lots)


@router.post("/ai/analyze/stream")
async def stream_analyze(req: AIAnalyzeRequest):
    if not service.task_ai_status("trade_ai.diagnose")["ai_configured"]:
        raise HTTPException(status_code=503, detail="尚未配置 AI 服务，请前往「设置 → AI 配置」完成配置")
    return _ndjson_response(service.analyze_stream(req))


@router.post("/ai/generate-strategy/stream")
async def stream_generate_strategy(req: GenerateStrategyRequest, request: Request):
    if not service.task_ai_status("trade_ai.strategy_gen")["ai_configured"]:
        raise HTTPException(status_code=503, detail="尚未配置 AI 服务，请前往「设置 → AI 配置」完成配置")
    return _ndjson_response(service.generate_strategy_stream(req, _data_dir(request)))


@router.post("/ai/refine-strategy/stream")
async def stream_refine_strategy(req: RefineStrategyRequest, request: Request):
    if not service.task_ai_status("trade_ai.strategy_gen")["ai_configured"]:
        raise HTTPException(status_code=503, detail="尚未配置 AI 服务，请前往「设置 → AI 配置」完成配置")
    return _ndjson_response(service.refine_strategy_stream(req, _data_dir(request)))


@router.post("/save-strategy", dependencies=_MANAGE)
def save_strategy(req: SaveStrategyRequest, request: Request):
    try:
        return service.save_generated_strategy(req, request)
    except Exception as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.get("/profiles")
def list_profiles(request: Request):
    return {"profiles": store.list_profiles(_data_dir(request))}


@router.put("/profiles/{profile_id}")
def upsert_profile(profile_id: str, body: TradingProfile, request: Request):
    try:
        saved = store.upsert_profile(_data_dir(request), profile_id, body.model_dump())
        return {"ok": True, "profile": saved}
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.delete("/profiles/{profile_id}")
def delete_profile(profile_id: str, request: Request):
    try:
        deleted = store.delete_profile(_data_dir(request), profile_id)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    if not deleted:
        raise HTTPException(status_code=404, detail="未找到该交易画像预设")
    return {"ok": True}


@router.get("/sessions")
def list_sessions(request: Request, limit: int = Query(default=50, ge=1, le=200)):
    sessions = store.list_sessions(_data_dir(request), limit=limit)
    # External research tokens get aggregates, not user-entered titles, local
    # identifiers, saved strategy names, raw fills or the original report.
    if request.headers.get("authorization", "").startswith("Bearer "):
        keys = ("created_at", "updated_at", "paired_count", "win_rate_pct", "payoff_ratio")
        sessions = [{k: item.get(k) for k in keys} for item in sessions]
    return {"sessions": sessions}


@router.get("/sessions/{session_id}")
def get_session(session_id: str, request: Request):
    try:
        item = store.get_session(_data_dir(request), session_id)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    if item is None:
        raise HTTPException(status_code=404, detail="未找到该分析会话")
    return {"session": item}


@router.post("/sessions")
def save_session(body: SaveSessionRequest, request: Request):
    try:
        saved = store.save_session(_data_dir(request), body.model_dump())
        return {"ok": True, "session": saved}
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str, request: Request):
    try:
        deleted = store.delete_session(_data_dir(request), session_id)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    if not deleted:
        raise HTTPException(status_code=404, detail="未找到该分析会话")
    return {"ok": True}


@router.post("/ab-backtest")
def run_ab_backtest(req: ABBacktestRequest, request: Request):
    try:
        return ab_backtest.run_ab_regime_backtest(
            _data_dir(request),
            faithful_strategy_id=req.faithful_strategy_id,
            optimized_strategy_id=req.optimized_strategy_id,
            start=req.start,
            end=req.end,
            entry_fill=req.entry_fill,
            exit_fill=req.exit_fill,
            max_positions=req.max_positions,
            initial_capital=req.initial_capital,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"A/B 回测失败: {err}") from err


@router.post("/ai/critique-ab/stream")
async def stream_critique_ab(req: AICritiqueABRequest):
    if not service.task_ai_status("trade_ai.ab_critique")["ai_configured"]:
        raise HTTPException(status_code=503, detail="尚未配置 AI 服务，请前往「设置 → AI 配置」完成配置")
    return _ndjson_response(service.critique_ab_stream(req))


@router.get("/global-profile")
def get_global_trader_profile(request: Request):
    from app.services import trader_profile

    return {"profile": trader_profile.load_global_profile(_data_dir(request))}


@router.put("/global-profile")
def set_global_trader_profile(body: TradingProfile, request: Request):
    from app.services import trader_profile

    saved = trader_profile.save_global_profile(_data_dir(request), body.model_dump())
    return {"ok": True, "profile": saved}
