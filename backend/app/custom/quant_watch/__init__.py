"""量化盯盘 L2 后端扩展路由。"""
from __future__ import annotations

import time
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from app.extensions.contracts import BACKEND_EXTENSION_API_VERSION
from app.extensions.registry import BackendExtensionRegistrar
from app.services.quote_freshness import QuoteFreshness

from .engine import QuantWatchScope, build_snapshot

EXTENSION_ID = "quant-watch"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION
router = APIRouter(prefix="/api/custom/quant-watch", tags=["quant-watch"])


def setup(registrar: BackendExtensionRegistrar) -> None:
    registrar.include_router(router)


@router.get("/snapshot")
def get_snapshot(
    request: Request,
    scope: Annotated[QuantWatchScope, Query()] = "personal",
    strategies: Annotated[str | None, Query(max_length=600)] = None,
    notify_pet: Annotated[bool, Query()] = False,
):
    strategy_ids = (
        [part.strip() for part in strategies.split(",") if part.strip()]
        if strategies
        else None
    )
    return build_snapshot(
        request.app.state,
        scope=scope,
        strategies=strategy_ids,
        notify_pet=notify_pet,
        freshness=QuoteFreshness.for_request(request),
    )


class TestPetRequest(BaseModel):
    symbol: str = "600519.SH"
    name: str | None = "贵州茅台"
    action: Literal["buy", "sell", "watch", "risk_warn"] = "buy"
    strength: int = Field(86, ge=0, le=100)
    title: str = "量化平台放量突破"
    reason: str = "测试播报：10日箱体收敛后放量突破前高，多维共振 86 分"
    held: bool = False


@router.post("/test-pet")
def test_pet_signal(request: Request, body: TestPetRequest):
    """推送一条测试量化信号给 SSE（不污染 alert_store 历史）。"""
    qs = getattr(request.app.state, "quote_service", None)
    event = {
        "ts": int(time.time() * 1000),
        "source": "quant",
        "type": body.action,
        "symbol": body.symbol,
        "name": body.name or body.symbol,
        "title": body.title,
        "message": body.reason,
        "strength": body.strength,
        "held": body.held,
        "severity": "critical" if body.action == "risk_warn" else ("warn" if body.action == "sell" else "info"),
        "signals": ["signal_qw_box_breakout"] if body.action == "buy" else ["signal_qw_ma20_break"],
    }
    if qs is not None:
        qs.push_alerts([event])
    return {"ok": True, "delivered": qs is not None, "event": event}
