"""National-team holdings and daily ETF observation endpoints."""

from datetime import date

from fastapi import APIRouter, HTTPException

from app.extensions import BACKEND_EXTENSION_API_VERSION, BackendExtensionRegistrar
from app.market_time import cn_today

from . import service
from .sources import ArchiveUnavailableError

EXTENSION_ID = "national-team"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION

router = APIRouter(prefix="/api/custom/national-team", tags=["national-team"])


def setup(registrar: BackendExtensionRegistrar) -> None:
    registrar.include_router(router)


def _validate(start: date, end: date) -> None:
    if start > end or end > cn_today() or start < date(2016, 1, 1) or (end - start).days > 2000:
        raise HTTPException(422, "请选择 2016 年起、截至今天且跨度不超过 2000 天的有效日期范围")


@router.get("/daily")
def daily(start: date, end: date):
    _validate(start, end)
    try:
        return service.daily(start, end)
    except ArchiveUnavailableError as exc:
        raise HTTPException(503, "ETF 日频档案暂不可用，请稍后重试") from exc


@router.get("/holdings")
def holdings(start: date, end: date):
    _validate(start, end)
    try:
        return service.holdings(start, end)
    except ArchiveUnavailableError as exc:
        raise HTTPException(503, "定期报告档案暂不可用，请稍后重试") from exc
