"""Read models for the research observation pool and registered holdings."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.extensions import BACKEND_EXTENSION_API_VERSION, BackendExtensionRegistrar
from app.market_time import cn_now
from app.services import watchlist
from app.services.quote_freshness import QuoteFreshness
from app.services.watchlist_quotes import read_symbol_quotes
from app.strategy.lots import load_all

from .storage import archive_events, read_archive, read_labels, save_label
from .trend import read_inputs, read_trends, workbench_trend
from .trend_events import replay_events

EXTENSION_ID = "research-flow"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION
router = APIRouter(prefix="/api/custom/research-flow", tags=["research-flow"])


def setup(registrar: BackendExtensionRegistrar) -> None:
    registrar.include_router(router)


@router.get("/observation-trends")
def observation_trends(request: Request):
    _, _, symbols = watchlist.read_quote_selection(None)
    return {"items": read_trends(request.app.state.repo, symbols, cn_now())}


@router.get("/portfolio-quotes")
def portfolio_quotes(request: Request):
    repo = request.app.state.repo
    symbols = list(dict.fromkeys(lot["symbol"] for lot in load_all(repo.store.data_dir)))
    quote_service = getattr(request.app.state, "quote_service", None)
    return {"quotes": read_symbol_quotes(repo, quote_service, symbols, QuoteFreshness.for_request(request))}


@router.get("/trend-workbench")
def trend_workbench(request: Request):
    repo = request.app.state.repo
    return _build_workbench(repo)


def _build_workbench(repo) -> dict:
    _, _, observed = watchlist.read_quote_selection(None)
    held = {lot["symbol"] for lot in load_all(repo.store.data_dir)}
    subjects = list(dict.fromkeys([*observed, *sorted(held)]))
    bars, benchmark, other_assets = read_inputs(repo, subjects, cn_now())
    last_stock = [series[-1]["date"] for series in bars.values()]
    market_date = max([*benchmark, *last_stock], default=None)
    names = repo.get_name_map(subjects) if subjects else {}
    observed_set = set(observed)
    items = [
        {
            "symbol": symbol,
            "name": names.get(symbol),
            "held": symbol in held,
            "observed": symbol in observed_set,
            **workbench_trend(bars.get(symbol, []), benchmark, supported=symbol not in other_assets),
        }
        for symbol in subjects
    ]
    events = [
        {**event, "name": names.get(symbol), "held": symbol in held}
        for symbol, series in bars.items() for event in replay_events(symbol, series, market_date)
    ]
    events.sort(key=lambda event: (event["date"], event["id"]), reverse=True)
    return {"items": items, "events": events, "as_of": market_date.isoformat() if market_date else None}


class ObservationLabel(BaseModel):
    category: str = Field(max_length=60)
    track: str = Field(max_length=60)


@router.get("/observation-labels")
def observation_labels(request: Request):
    return {"items": read_labels(request.app.state.repo.store.data_dir)}


@router.put("/observation-labels/{symbol}")
def update_observation_label(symbol: str, label: ObservationLabel, request: Request):
    _, _, observed = watchlist.read_quote_selection(None)
    if symbol not in observed:
        raise HTTPException(404, "标的不在观察池中")
    items = save_label(request.app.state.repo.store.data_dir, symbol, label.category.strip(), label.track.strip())
    return {"items": items}


@router.get("/trend-event-archive")
def trend_event_archive(request: Request):
    return {"events": read_archive(request.app.state.repo.store.data_dir)}


@router.post("/trend-event-archive")
def save_trend_event_archive(request: Request):
    repo = request.app.state.repo
    snapshot = _build_workbench(repo)
    events = [{"version": 1, **event} for event in snapshot["events"]]
    return {"added": archive_events(repo.store.data_dir, events)}
