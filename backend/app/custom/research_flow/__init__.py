"""Routes for the migrated research workbenches."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.data_providers.base import ProviderRequestError
from app.extensions import BACKEND_EXTENSION_API_VERSION, BackendExtensionRegistrar
from app.market_time import cn_now
from app.services import watchlist
from app.services.quote_freshness import QuoteFreshness
from app.services.shared_work import WorkBusyError
from app.services.watchlist_quotes import read_symbol_quotes
from app.strategy import lots as lots_domain
from app.strategy.lots import DEFAULT_ACCOUNT, load_all

from .closing import closing_session
from .constituent_resonance import SCOPE as CONSTITUENTS
from .constituent_resonance import acquire_samples, read_samples
from .first_yin import first_yin_snapshot
from .industry_resonance import acquire_industries, begin_industry_acquisition, read_industries
from .market import industry_members, market_session
from .portfolio_history import build_portfolio_pnl_history
from .resonance import BENCHMARKS, acquire_benchmark, read_benchmark
from .short_term import board_context, closed_day, dip_buy, sector_direction
from .storage import (
    archive_events,
    delete_portfolio_account,
    read_archive,
    read_labels,
    read_portfolio_accounts,
    save_label,
    save_portfolio_account,
)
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
    from .limits import summaries
    lots = load_all(repo.store.data_dir)
    symbols = list(dict.fromkeys(lot["symbol"] for lot in lots))
    quote_service = getattr(request.app.state, "quote_service", None)
    quotes = read_symbol_quotes(repo, quote_service, symbols, QuoteFreshness.for_request(request))
    return {"quotes": quotes, "weights": summaries(repo, lots, quotes)}


class PortfolioLimit(BaseModel):
    account: str = Field(min_length=1, max_length=100)
    limit: float | None = Field(gt=0, le=100)


@router.get("/portfolio-limits")
def portfolio_limits(request: Request):
    from .limits import snapshot
    return snapshot(request.app.state.repo.store.data_dir)


@router.put("/portfolio-limits")
def set_portfolio_limit(request: Request, body: PortfolioLimit):
    from .limits import configure
    return configure(request.app.state.repo.store.data_dir, body.account, body.limit)


class PortfolioAccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    note: str = Field(default="", max_length=120)
    color: str = Field(default="blue", max_length=24)


def _list_merged_accounts(data_dir) -> list[dict]:
    lots = load_all(data_dir)
    configured = read_portfolio_accounts(data_dir)
    by_name = {item["name"]: dict(item) for item in configured}
    lot_counts: dict[str, int] = {}
    lot_symbols: dict[str, set[str]] = {}
    for lot in lots:
        acc = (lot.get("account") or "").strip() or DEFAULT_ACCOUNT
        lot_counts[acc] = lot_counts.get(acc, 0) + 1
        lot_symbols.setdefault(acc, set()).add(lot["symbol"])
    names = list(dict.fromkeys([DEFAULT_ACCOUNT, *by_name.keys(), *lot_counts.keys()]))
    palette = ("blue", "emerald", "amber", "violet", "rose", "cyan")
    result = []
    for idx, acc in enumerate(names):
        meta = by_name.get(acc) or {}
        result.append({
            "name": acc,
            "note": meta.get("note", ""),
            "color": meta.get("color") or palette[idx % len(palette)],
            "lot_count": lot_counts.get(acc, 0),
            "symbol_count": len(lot_symbols.get(acc, set())),
            "is_default": acc == DEFAULT_ACCOUNT,
        })
    result.sort(key=lambda item: (not item["is_default"], item["name"]))
    return result


@router.get("/portfolio-accounts")
def portfolio_accounts(request: Request):
    return {"accounts": _list_merged_accounts(request.app.state.repo.store.data_dir)}


@router.put("/portfolio-accounts")
def save_research_portfolio_account(body: PortfolioAccountIn, request: Request):
    data_dir = request.app.state.repo.store.data_dir
    try:
        save_portfolio_account(data_dir, body.name, body.note, body.color)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"accounts": _list_merged_accounts(data_dir)}


@router.delete("/portfolio-accounts/{name}")
def remove_research_portfolio_account(name: str, request: Request, reassign_to: str = DEFAULT_ACCOUNT):
    clean_name = name.strip()
    target = reassign_to.strip() or DEFAULT_ACCOUNT
    if clean_name == DEFAULT_ACCOUNT:
        raise HTTPException(422, "默认账户不可删除")
    if target == clean_name:
        raise HTTPException(422, "迁移目标账户不能与待删除账户相同")
    data_dir = request.app.state.repo.store.data_dir
    for lot in load_all(data_dir):
        acc = (lot.get("account") or "").strip() or DEFAULT_ACCOUNT
        if acc == clean_name:
            updated = lots_domain.normalize_lot({**lot, "account": target})
            lots_domain.save_one(data_dir, updated)
    try:
        delete_portfolio_account(data_dir, clean_name)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"accounts": _list_merged_accounts(data_dir)}


@router.get("/portfolio-pnl-history")
def portfolio_pnl_history(request: Request, days: int = Query(30, ge=5, le=180)):
    repo = request.app.state.repo
    quote_service = getattr(request.app.state, "quote_service", None)
    return build_portfolio_pnl_history(
        repo,
        quote_service,
        QuoteFreshness.for_request(request),
        days=days,
        now=cn_now(),
    )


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
    labels = read_labels(repo.store.data_dir)
    observed_set = set(observed)
    items = [
        {
            "symbol": symbol,
            "name": names.get(symbol),
            "held": symbol in held,
            "observed": symbol in observed_set,
            "category": labels.get(symbol, {}).get("category", ""),
            "track": labels.get(symbol, {}).get("track", ""),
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


def _validate_date(day: date | None, today: date) -> None:
    if day and day > today:
        raise HTTPException(422, "交易日不能晚于今天")


@router.get("/market-session")
def research_market_session(request: Request, trade_date: date | None = None, include_constituent_samples: bool = False):
    today = cn_now().date()
    _validate_date(trade_date, today)
    try:
        repo = request.app.state.repo
        result = market_session(repo, trade_date, today)
        if include_constituent_samples:
            result = {**result, "samples": read_samples(repo.store.data_dir, date.fromisoformat(result["date"]))}
        return result
    except WorkBusyError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/resonance-benchmark")
def research_benchmark(request: Request, trade_date: date, symbol: str):
    _validate_date(trade_date, cn_now().date())
    if symbol not in BENCHMARKS:
        raise HTTPException(422, "请选择市场共振支持的基准")
    return read_benchmark(request.app.state.repo.store.data_dir, symbol, trade_date)


@router.post("/resonance-benchmark")
def fetch_research_benchmark(request: Request, trade_date: date, symbol: str):
    _validate_date(trade_date, cn_now().date())
    if symbol not in BENCHMARKS:
        raise HTTPException(422, "请选择市场共振支持的基准")
    try:
        return acquire_benchmark(request.app.state.repo.store.data_dir, symbol, trade_date, request.app.state.capabilities)
    except ProviderRequestError as exc:
        raise HTTPException(502, "分钟数据源暂时无法获取所选基准") from exc
    except WorkBusyError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/resonance-industries")
def research_resonance_industries(request: Request, trade_date: date | None = None):
    repo = request.app.state.repo
    today = cn_now().date()
    _validate_date(trade_date, today)
    day = trade_date or repo.latest_daily_date() or today
    return read_industries(repo.store.data_dir, day)


@router.post("/resonance-industries")
def fetch_research_resonance_industries(request: Request, background: BackgroundTasks, trade_date: date):
    _validate_date(trade_date, cn_now().date())
    data_dir = request.app.state.repo.store.data_dir
    progress, start = begin_industry_acquisition(data_dir, trade_date)
    if start:
        background.add_task(acquire_industries, data_dir, trade_date)
    return progress


@router.post("/resonance-constituents")
def fetch_research_resonance_constituents(request: Request, background: BackgroundTasks, trade_date: date):
    _validate_date(trade_date, cn_now().date())
    repo = request.app.state.repo
    progress, start = begin_industry_acquisition(repo.store.data_dir, trade_date, CONSTITUENTS)
    if start:
        background.add_task(acquire_samples, repo, trade_date)
    return progress


@router.get("/industry-members")
def research_industry_members(request: Request, trade_date: date, industry: str = Query(min_length=1, max_length=150)):
    _validate_date(trade_date, cn_now().date())
    return {"items": industry_members(request.app.state.repo, industry, trade_date)}


@router.get("/closing-session")
def research_closing_session(request: Request, trade_date: date | None = None):
    now = cn_now()
    _validate_date(trade_date, now.date())
    try:
        return closing_session(request.app.state.repo, trade_date, now)
    except WorkBusyError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/first-yin")
def research_first_yin(request: Request, trade_date: date | None = None):
    now = cn_now()
    _validate_date(trade_date, now.date())
    try:
        return first_yin_snapshot(request.app.state.repo, trade_date, now)
    except WorkBusyError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/sector-direction")
def research_sector_direction(request: Request, scope: Literal["industry", "concept"] = "industry", trade_date: date | None = None):
    now = cn_now()
    _validate_date(trade_date, now.date())
    repo = request.app.state.repo
    latest = closed_day(repo, now)
    if trade_date is not None and trade_date > latest:
        return {"date": trade_date.isoformat(), "scope": scope, "items": []}
    try:
        return sector_direction(repo, scope, trade_date or latest)
    except WorkBusyError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/board-context")
def research_board_context(request: Request, trade_date: date):
    now = cn_now()
    _validate_date(trade_date, now.date())
    repo = request.app.state.repo
    if trade_date > closed_day(repo, now):
        return {"date": trade_date.isoformat(), "items": {}}
    try:
        return board_context(repo, trade_date)
    except WorkBusyError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/dip-buy")
def research_dip_buy(
    request: Request,
    trade_date: date | None = None,
    min_boards: int = Query(2, ge=1, le=10),
    tolerance: float = Query(0.02, ge=0.005, le=0.08),
):
    now = cn_now()
    _validate_date(trade_date, now.date())
    repo = request.app.state.repo
    latest = closed_day(repo, now)
    if trade_date is not None and trade_date > latest:
        return {"date": trade_date.isoformat(), "trading_dates": [], "items": [], "status": "missing"}
    try:
        return dip_buy(repo, trade_date or latest, min_boards=min_boards, tolerance=tolerance)
    except WorkBusyError as exc:
        raise HTTPException(503, str(exc)) from exc
