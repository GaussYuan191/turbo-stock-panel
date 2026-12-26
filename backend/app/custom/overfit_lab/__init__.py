"""防过拟合验证实验室 L2 后端扩展路由。"""
from __future__ import annotations

import asyncio
import json
import threading
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.backtest import research_ledger
from app.config import settings
from app.extensions.contracts import BACKEND_EXTENSION_API_VERSION
from app.extensions.registry import BackendExtensionRegistrar
from app.market_time import cn_today
from app.services.heavy_job_limiter import HeavyJobCancelledError, shared_heavy_job_limiter

from .engine import (
    OverfitLabConfig,
    list_report_summaries,
    load_latest_report,
    run_overfit_validation,
)

EXTENSION_ID = "overfit-lab"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION
router = APIRouter(prefix="/api/custom/overfit-lab", tags=["overfit-lab"])

_cancel_lock = threading.Lock()
_cancel_events: dict[str, threading.Event] = {}


def setup(registrar: BackendExtensionRegistrar) -> None:
    registrar.include_router(router)


class OverfitLabRunRequest(BaseModel):
    strategy_id: str
    start: date | None = None
    end: date | None = None
    asset_type: str = "stock"
    max_positions: int = Field(default=5, ge=1, le=50)
    initial_capital: float = Field(default=1_000_000.0, ge=10_000.0)
    commission_pct: float = Field(default=0.0002, ge=0.0, le=0.01)
    stamp_tax_pct: float = Field(default=0.001, ge=0.0, le=0.01)
    slippage_bps: float = Field(default=5.0, ge=0.0, le=100.0)
    price_basis: Literal["qfq", "hfq"] = "qfq"
    n_random_windows: int = Field(default=40, ge=5, le=200)
    n_random_universes: int = Field(default=40, ge=5, le=200)
    universe_subsample_ratio: float = Field(default=0.5, ge=0.2, le=0.85)
    n_placebo_trials: int = Field(default=60, ge=10, le=300)
    n_synthetic_markets: int = Field(default=20, ge=0, le=100)
    synthetic_stocks: int = Field(default=80, ge=30, le=200)
    synthetic_bars: int = Field(default=240, ge=120, le=500)
    holdout_mode: Literal["respect_vault", "evaluate_holdout"] = "respect_vault"
    enable_param_perturbation: bool = True
    max_param_neighbors: int = Field(default=10, ge=0, le=20)
    purge_bars: int = Field(default=5, ge=0, le=30)
    seed: int = 42


def _build_config(req: OverfitLabRunRequest) -> OverfitLabConfig:
    end_d = req.end or cn_today()
    start_d = req.start or (end_d - timedelta(days=365 * 3))
    if start_d >= end_d:
        raise HTTPException(status_code=400, detail="开始日期必须早于结束日期")
    return OverfitLabConfig(
        strategy_id=req.strategy_id,
        start=start_d,
        end=end_d,
        asset_type=req.asset_type,
        max_positions=req.max_positions,
        initial_capital=req.initial_capital,
        commission_pct=req.commission_pct,
        stamp_tax_pct=req.stamp_tax_pct,
        slippage_bps=req.slippage_bps,
        price_basis=req.price_basis,
        n_random_windows=req.n_random_windows,
        n_random_universes=req.n_random_universes,
        universe_subsample_ratio=req.universe_subsample_ratio,
        n_placebo_trials=req.n_placebo_trials,
        n_synthetic_markets=req.n_synthetic_markets,
        synthetic_stocks=req.synthetic_stocks,
        synthetic_bars=req.synthetic_bars,
        holdout_mode=req.holdout_mode,
        enable_param_perturbation=req.enable_param_perturbation,
        max_param_neighbors=req.max_param_neighbors,
        purge_bars=req.purge_bars,
        seed=req.seed,
    )


def _get_backtest_engine(request: Request):
    from app.backtest.engine import BacktestEngine

    repo = getattr(request.app.state, "repo", None)
    if repo is None:
        raise HTTPException(status_code=503, detail="行情仓库未初始化")
    return BacktestEngine(repo)


@router.get("/strategies")
def list_strategies_for_lab(request: Request):
    """列出可验证的日线策略，附带实验账本统计与最近一次验证评分。"""
    from app.services import strategy_pool

    se = getattr(request.app.state, "strategy_engine", None)
    if se is None:
        raise HTTPException(status_code=503, detail="策略引擎未初始化")
    data_dir = settings.data_dir
    ledger_map = {r["strategy_id"]: r for r in research_ledger.list_ledger_summaries(data_dir, limit=500)}
    reports_map = list_report_summaries(data_dir)
    library = strategy_pool.library_metadata(data_dir)

    items = []
    for entry in se.list_strategies():
        sid = str(entry.get("id") or "")
        if not sid:
            continue
        backend = str(entry.get("execution_backend") or "")
        timeframes = entry.get("timeframes") or ["1d"]
        if backend == "minute_filter" or "1d" not in timeframes:
            continue
        items.append({
            "id": sid,
            "name": str(entry.get("name") or sid),
            "description": str(entry.get("description") or ""),
            "source": str(entry.get("source") or "builtin"),
            "execution_backend": backend,
            "asset_types": entry.get("asset_types") or ["stock"],
            "tags": entry.get("tags") or [],
            "regime_label": entry.get("regime_label"),
            "archived": bool((library.get(sid) or {}).get("archived")),
            "ledger": ledger_map.get(sid),
            "last_report": reports_map.get(sid),
        })
    # 自定义/AI 策略排前面，方便用户验证新增策略；未归档排在已归档前
    source_rank = {"custom": 0, "ai": 1, "composite": 2, "builtin": 3}
    items.sort(key=lambda x: (1 if x["archived"] else 0, source_rank.get(x["source"], 4), x["name"]))
    return {"items": items}


@router.get("/reports/{strategy_id}")
def get_latest_report(strategy_id: str):
    report = load_latest_report(settings.data_dir, strategy_id)
    if report is None:
        raise HTTPException(status_code=404, detail="该策略暂无防过拟合验证报告")
    return report


@router.get("/ledger")
def get_ledger(strategy_id: Annotated[str | None, Query()] = None):
    if strategy_id:
        return research_ledger.summarize_strategy_ledger(settings.data_dir, strategy_id)
    return {"items": research_ledger.list_ledger_summaries(settings.data_dir, limit=200)}


@router.delete("/ledger/{strategy_id}")
def clear_ledger(strategy_id: str):
    deleted = research_ledger.clear_strategy_ledger(settings.data_dir, strategy_id)
    return {"ok": True, "strategy_id": strategy_id, "deleted": deleted}


@router.post("/run")
def run_validation_sync(req: OverfitLabRunRequest, request: Request):
    se = getattr(request.app.state, "strategy_engine", None)
    if se is None:
        raise HTTPException(status_code=503, detail="策略引擎未初始化")
    bt_engine = _get_backtest_engine(request)
    cfg = _build_config(req)
    try:
        with shared_heavy_job_limiter.slot("normal"):
            return run_overfit_validation(
                cfg,
                data_dir=settings.data_dir,
                backtest_engine=bt_engine,
                strategy_engine=se,
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HeavyJobCancelledError as exc:
        raise HTTPException(status_code=499, detail="验证已取消") from exc


@router.get("/stream")
async def run_validation_stream(
    request: Request,
    strategy_id: str,
    start: str | None = None,
    end: str | None = None,
    asset_type: str = "stock",
    max_positions: int = 5,
    initial_capital: float = 1_000_000.0,
    commission_pct: float = 0.0002,
    stamp_tax_pct: float = 0.001,
    slippage_bps: float = 5.0,
    price_basis: Literal["qfq", "hfq"] = "qfq",
    n_random_windows: int = 40,
    n_random_universes: int = 40,
    universe_subsample_ratio: float = 0.5,
    n_placebo_trials: int = 60,
    n_synthetic_markets: int = 20,
    synthetic_stocks: int = 80,
    synthetic_bars: int = 240,
    holdout_mode: Literal["respect_vault", "evaluate_holdout"] = "respect_vault",
    enable_param_perturbation: bool = True,
    max_param_neighbors: int = 10,
    purge_bars: int = 5,
    seed: int = 42,
    request_id: Annotated[str | None, Query(pattern=r"^[a-zA-Z0-9_-]{1,80}$")] = None,
):
    se = getattr(request.app.state, "strategy_engine", None)
    if se is None:
        raise HTTPException(status_code=503, detail="策略引擎未初始化")
    bt_engine = _get_backtest_engine(request)
    try:
        req = OverfitLabRunRequest(
            strategy_id=strategy_id,
            start=date.fromisoformat(start) if start else None,
            end=date.fromisoformat(end) if end else None,
            asset_type=asset_type,
            max_positions=max_positions,
            initial_capital=initial_capital,
            commission_pct=commission_pct,
            stamp_tax_pct=stamp_tax_pct,
            slippage_bps=slippage_bps,
            price_basis=price_basis,
            n_random_windows=n_random_windows,
            n_random_universes=n_random_universes,
            universe_subsample_ratio=universe_subsample_ratio,
            n_placebo_trials=n_placebo_trials,
            n_synthetic_markets=n_synthetic_markets,
            synthetic_stocks=synthetic_stocks,
            synthetic_bars=synthetic_bars,
            holdout_mode=holdout_mode,
            enable_param_perturbation=enable_param_perturbation,
            max_param_neighbors=max_param_neighbors,
            purge_bars=purge_bars,
            seed=seed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"参数错误: {exc}") from exc

    cfg = _build_config(req)
    cancel_ev = threading.Event()
    if request_id:
        with _cancel_lock:
            _cancel_events[request_id] = cancel_ev

    progress_list: list[dict] = []
    done_box: dict = {"done": False, "result": None, "error": None}

    def _worker():
        try:
            with shared_heavy_job_limiter.slot("normal", cancel_event=cancel_ev):
                res = run_overfit_validation(
                    cfg,
                    data_dir=settings.data_dir,
                    backtest_engine=bt_engine,
                    strategy_engine=se,
                    progress_cb=progress_list.append,
                    cancel_event=cancel_ev,
                )
            done_box["result"] = res
        except (HeavyJobCancelledError, RuntimeError) as exc:
            if str(exc) == "cancelled" or isinstance(exc, HeavyJobCancelledError):
                done_box["error"] = "验证已取消"
            else:
                done_box["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001
            done_box["error"] = str(exc)
        finally:
            done_box["done"] = True
            if request_id:
                with _cancel_lock:
                    _cancel_events.pop(request_id, None)

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()

    async def event_generator():
        cursor = 0
        try:
            while True:
                while cursor < len(progress_list):
                    msg = progress_list[cursor]
                    cursor += 1
                    yield f"event: progress\ndata: {json.dumps(msg, ensure_ascii=False)}\n\n"
                if done_box["done"]:
                    if done_box["error"]:
                        yield f"event: error\ndata: {json.dumps({'message': done_box['error']}, ensure_ascii=False)}\n\n"
                    else:
                        yield f"event: done\ndata: {json.dumps(done_box['result'], ensure_ascii=False, default=str)}\n\n"
                    return
                if await request.is_disconnected():
                    cancel_ev.set()
                    return
                await asyncio.sleep(0.25)
        except asyncio.CancelledError:
            cancel_ev.set()
            raise

    # 预热一次 run_in_threadpool 无副作用，保持异步响应
    _ = run_in_threadpool
    return StreamingResponse(event_generator(), media_type="text/event-stream")


class CancelRequest(BaseModel):
    request_id: str


@router.post("/cancel")
def cancel_validation(body: CancelRequest):
    with _cancel_lock:
        ev = _cancel_events.get(body.request_id)
    if ev is None:
        return {"ok": False, "message": "任务不存在或已完成"}
    ev.set()
    return {"ok": True}
