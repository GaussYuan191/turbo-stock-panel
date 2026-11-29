"""Stock research boards and persistent journal."""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel, Field, model_validator

from app.extensions.contracts import BACKEND_EXTENSION_API_VERSION
from app.extensions.registry import BackendExtensionRegistrar
from app.services.shared_work import WorkBusyError

from . import service, sources
from .store import EntryNotFoundError, JournalConflictError, ResearchStore

EXTENSION_ID = "stock-research"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION
router = APIRouter(prefix="/api/custom/stock-research", tags=["stock-research"])

Symbol = Annotated[str, Path(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$")]
EventKind = Literal["earnings_forecast", "holder_increase", "holder_decrease", "buyback", "survey", "dragon_tiger", "lockup"]


def setup(registrar: BackendExtensionRegistrar) -> None:
    registrar.include_router(router)


def _repo(request: Request, symbol: str):
    repo = request.app.state.repo
    if repo.resolve_asset_type(symbol) != "stock":
        raise HTTPException(422, "研究板块目前支持 A 股个股")
    return repo


@router.get("/{symbol}/earnings")
@router.post("/{symbol}/earnings")
def earnings(request: Request, symbol: Symbol):
    repo = _repo(request, symbol)
    try:
        return service.earnings(repo, request.app.state.capabilities, symbol, refresh=request.method == "POST")
    except (sources.SourceError, WorkBusyError) as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/{symbol}/events/{kind}")
def saved_events(request: Request, symbol: Symbol, kind: EventKind):
    return ResearchStore(_repo(request, symbol).store.data_dir).snapshot(symbol, f"events.{kind}")


@router.post("/{symbol}/events/{kind}")
def refresh_events(request: Request, symbol: Symbol, kind: EventKind):
    repo = _repo(request, symbol)
    try:
        return service.events(repo, request.app.state.capabilities, symbol, kind)
    except (sources.SourceError, WorkBusyError) as exc:
        raise HTTPException(503, str(exc)) from exc


class Thesis(BaseModel):
    kind: Literal["thesis"]
    title: str = Field(max_length=120)
    statement: str = Field(default="", max_length=4000)
    review_by: date | None = None
    status: Literal["active", "paused", "closed"] = "active"
    note: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def validate_title(self):
        self.title = self.title.strip()
        if not self.title:
            raise ValueError("请填写论点标题")
        return self


class Criterion(BaseModel):
    kind: Literal["criterion"]
    type: Literal["decision_point", "falsifier"]
    statement: str = Field(max_length=1000)
    due: date | None = None
    status: Literal["pending", "met", "broken", "dropped"] = "pending"
    thesis_id: str | None = Field(default=None, max_length=80)
    judged_at: date | None = None
    verdict_note: str = Field(default="", max_length=1000)
    note: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def validate_statement(self):
        self.statement = self.statement.strip()
        if not self.statement:
            raise ValueError("请填写判据内容")
        if self.status == "pending":
            self.judged_at, self.verdict_note = None, ""
        elif self.judged_at is None:
            from app.market_time import cn_today

            self.judged_at = cn_today()
        return self


Entry = Annotated[Thesis | Criterion, Field(discriminator="kind")]


class EntryUpdate(BaseModel):
    expected_updated_at: str = Field(min_length=1, max_length=64)
    entry: Entry


@router.get("/{symbol}/journal")
def journal(request: Request, symbol: Symbol):
    return ResearchStore(_repo(request, symbol).store.data_dir).journal(symbol)


def _save(request: Request, symbol: str, entry: Thesis | Criterion, entry_id=None, expected=None):
    store = ResearchStore(_repo(request, symbol).store.data_dir)
    try:
        return store.save_entry(symbol, entry.kind, entry.model_dump(mode="json", exclude={"kind"}),
                                entry_id=entry_id, expected=expected)
    except JournalConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except EntryNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/{symbol}/journal", status_code=201)
def create_entry(request: Request, symbol: Symbol, entry: Entry):
    return _save(request, symbol, entry)


@router.put("/{symbol}/journal/{entry_id}")
def edit_entry(request: Request, symbol: Symbol, entry_id: Annotated[str, Path(max_length=80)], body: EntryUpdate):
    return _save(request, symbol, body.entry, entry_id, body.expected_updated_at)
