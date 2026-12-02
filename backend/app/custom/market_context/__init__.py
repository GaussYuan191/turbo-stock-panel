"""Market research widgets for the dashboard."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException

from app.data_providers.base import ProviderRequestError
from app.extensions.contracts import BACKEND_EXTENSION_API_VERSION
from app.extensions.registry import BackendExtensionRegistrar
from app.services.shared_work import WorkBusyError

from . import service

EXTENSION_ID = "market-context"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION
router = APIRouter(prefix="/api/custom/market-context", tags=["market-context"])


def setup(registrar: BackendExtensionRegistrar) -> None:
    registrar.include_router(router)


@router.get("/indices")
def indices(as_of: date | None = None, refresh: bool = False):
    try:
        return service.indices(as_of, refresh=refresh)
    except (ProviderRequestError, WorkBusyError) as exc:
        raise HTTPException(503, "公开行情暂不可用") from exc


@router.get("/trends")
def trends(as_of: date | None = None):
    return service.trends(as_of)


@router.get("/flows")
def flows(as_of: date | None = None, include_industry: bool = True):
    return service.flows(as_of, include_industry=include_industry)


@router.get("/industry")
def industry():
    return service.industry()


@router.get("/technical")
def technical(symbol: str, period: Literal["day", "week", "month", "year"] = "day", as_of: date | None = None):
    if symbol not in service.INSTRUMENTS:
        raise HTTPException(422, "不支持该标的")
    try:
        return service.technical(symbol, period, as_of)
    except (ProviderRequestError, WorkBusyError) as exc:
        raise HTTPException(503, "公开 K 线暂不可用") from exc
