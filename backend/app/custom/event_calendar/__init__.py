"""Event calendar extension routes."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request

from app.extensions.contracts import BACKEND_EXTENSION_API_VERSION
from app.extensions.registry import BackendExtensionRegistrar

from . import service

EXTENSION_ID = "event-calendar"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION
router = APIRouter(prefix="/api/custom/event-calendar", tags=["event-calendar"])


def setup(registrar: BackendExtensionRegistrar) -> None:
    registrar.include_router(router)


@router.get("")
@router.post("")
def calendar(request: Request, days: Annotated[int, Query(ge=7, le=90)] = 7):
    if days not in (7, 30, 90):
        raise HTTPException(422, "事件日历支持 7、30 或 90 天")
    return service.build(request.app.state.repo, days, refresh=request.method == "POST")


@router.get("/facts/{symbol}")
def facts(request: Request, symbol: Annotated[str, Path(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$")], since: date):
    repo = request.app.state.repo
    if repo.resolve_asset_type(symbol) != "stock":
        raise HTTPException(422, "判据公告目前支持 A 股个股")
    return service.facts(repo, symbol, since)
