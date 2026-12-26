"""事前仓位计算与 5 项风控体检 API (/api/risk)。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.services.risk_check import (
    DEFAULT_COMMISSION_RATE,
    DEFAULT_MAX_INDUSTRY_PCT,
    DEFAULT_MAX_SINGLE_PCT,
    DEFAULT_RISK_PCT,
    DEFAULT_STAMP_TAX_RATE,
    DEFAULT_STOP_PCT,
    compute_portfolio_correlation,
    evaluate_pre_trade_risk,
    load_account_cash,
    save_account_cash,
)

router = APIRouter(prefix="/api/risk", tags=["risk"])


class AccountCashUpdateRequest(BaseModel):
    account: str = "默认账户"
    cash: float = Field(..., ge=0)


class PreTradeRiskRequest(BaseModel):
    symbol: str
    account: str = "默认账户"
    entry_price: float | None = Field(default=None, gt=0)
    stop_price: float | None = Field(default=None, gt=0)
    stop_pct: float = Field(default=DEFAULT_STOP_PCT, gt=0, lt=100)
    target_price: float | None = Field(default=None, gt=0)
    total_capital: float = Field(default=100_000.0, gt=0)
    risk_pct: float = Field(default=DEFAULT_RISK_PCT, gt=0, le=100)
    commission_rate: float = Field(default=DEFAULT_COMMISSION_RATE, ge=0, le=0.05)
    stamp_tax_rate: float = Field(default=DEFAULT_STAMP_TAX_RATE, ge=0, le=0.05)
    max_single_pct: float = Field(default=DEFAULT_MAX_SINGLE_PCT, gt=0, le=100)
    max_industry_pct: float = Field(default=DEFAULT_MAX_INDUSTRY_PCT, gt=0, le=100)


@router.post("/pre-trade-check")
def pre_trade_check(req: PreTradeRiskRequest, request: Request):
    repo = getattr(request.app.state, "repo", None)
    data_dir = repo.store.data_dir
    try:
        return evaluate_pre_trade_risk(
            repo,
            data_dir,
            symbol=req.symbol,
            account=req.account,
            entry_price=req.entry_price,
            stop_price=req.stop_price,
            stop_pct=req.stop_pct,
            target_price=req.target_price,
            total_capital=req.total_capital,
            risk_pct=req.risk_pct,
            commission_rate=req.commission_rate,
            stamp_tax_rate=req.stamp_tax_rate,
            max_single_pct=req.max_single_pct,
            max_industry_pct=req.max_industry_pct,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.get("/account-cash")
def get_account_cash(request: Request):
    repo = getattr(request.app.state, "repo", None)
    return {"accounts": load_account_cash(repo.store.data_dir)}


@router.put("/account-cash")
def put_account_cash(req: AccountCashUpdateRequest, request: Request):
    repo = getattr(request.app.state, "repo", None)
    try:
        updated = save_account_cash(repo.store.data_dir, req.account, req.cash)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    return {"ok": True, "accounts": updated}


@router.get("/portfolio-correlation")
def portfolio_correlation(
    request: Request,
    account: str | None = Query(default=None),
    days: int = Query(default=20, ge=10, le=120),
):
    repo = getattr(request.app.state, "repo", None)
    return compute_portfolio_correlation(
        repo,
        repo.store.data_dir,
        account=account,
        days=days,
    )
