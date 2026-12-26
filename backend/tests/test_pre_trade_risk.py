"""Tests for T03 pre-trade 1R risk sizing and 5-item traffic-light checks."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from app.services.risk_check import evaluate_pre_trade_risk


class _FakeRepo:
    def __init__(self, bars: pl.DataFrame, *, asset_type: str = "stock", name: str = "贵州茅台"):
        self._bars = bars
        self._asset_type = asset_type
        self._name = name

    def resolve_asset_type(self, symbol: str) -> str:
        return self._asset_type

    def load_instruments(self) -> pl.DataFrame:
        return pl.DataFrame({"symbol": ["600519.SH", "688001.SH"], "name": [self._name, "华兴源创"]})

    def get_daily(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        return self._bars


def _make_bars(days: int = 35, close_price: float = 100.0, amount: float = 1e9) -> pl.DataFrame:
    today = date.today()
    dates = [today - timedelta(days=(days - i)) for i in range(days)]
    return pl.DataFrame(
        {
            "trade_date": dates,
            "open": [close_price] * days,
            "high": [close_price * 1.01] * days,
            "low": [close_price * 0.99] * days,
            "close": [close_price] * days,
            "amount": [amount] * days,
        }
    )


def test_pre_trade_risk_default_5pct_stop_and_lot_rounding(tmp_path: Path):
    repo = _FakeRepo(_make_bars(35, close_price=20.0))
    res = evaluate_pre_trade_risk(
        repo,
        tmp_path,
        symbol="600519.SH",
        total_capital=100_000,
        risk_pct=1.0,  # 1R = 1,000 RMB
        stop_pct=5.0,  # 1.0 RMB/share -> 1,000 shares -> 20,000 RMB (20%)
        target_price=23.0,
    )
    assert res["calculable"] is True
    assert res["price_basis"] == "raw"
    assert res["inputs"]["entry_price"] == 20.0
    assert res["inputs"]["stop_price"] == 19.0
    assert res["sizing"]["lot_step"] == 100
    assert res["sizing"]["suggested_shares"] == 1000
    assert res["sizing"]["estimated_amount"] == 20_000.0
    assert res["sizing"]["position_pct"] == 20.0
    assert res["sizing"]["actual_risk_amount"] == 1_000.0
    assert res["sizing"]["breakeven_price"] > 20.0
    assert res["sizing"]["reward_risk_ratio"] is not None
    assert len(res["checks"]) == 5
    # Empty regime & event cache must report "unknown" rather than fake "pass"
    by_key = {c["key"]: c for c in res["checks"]}
    assert by_key["market_regime"]["status"] == "unknown"
    assert by_key["event_calendar"]["status"] == "unknown"
    assert by_key["liquidity"]["status"] == "pass"


def test_pre_trade_risk_star_market_200_share_step(tmp_path: Path):
    repo = _FakeRepo(_make_bars(35, close_price=50.0))
    res = evaluate_pre_trade_risk(
        repo,
        tmp_path,
        symbol="688001.SH",
        total_capital=100_000,
        risk_pct=1.0,  # 1R = 1,000 RMB
        stop_pct=5.0,  # 2.5 RMB/share -> 400 shares (multiple of 200)
    )
    assert res["sizing"]["lot_step"] == 200
    assert res["sizing"]["suggested_shares"] == 400


def test_pre_trade_risk_rejects_stop_above_entry(tmp_path: Path):
    repo = _FakeRepo(_make_bars(10, close_price=20.0))
    with pytest.raises(ValueError, match="止损价"):
        evaluate_pre_trade_risk(
            repo,
            tmp_path,
            symbol="600519.SH",
            entry_price=20.0,
            stop_price=20.0,
        )


def test_pre_trade_risk_no_bars_fail_closed(tmp_path: Path):
    repo = _FakeRepo(pl.DataFrame())
    res = evaluate_pre_trade_risk(repo, tmp_path, symbol="600519.SH")
    assert res["calculable"] is False
    assert "原始日K" in res["reason"]


def test_account_cash_and_portfolio_correlation(tmp_path: Path):
    from app.services.risk_check import (
        compute_portfolio_correlation,
        load_account_cash,
        save_account_cash,
    )
    from app.strategy import lots as lots_domain

    save_account_cash(tmp_path, "默认账户", 50000.0)
    assert load_account_cash(tmp_path)["默认账户"] == 50000.0

    lots_domain.save_one(
        tmp_path,
        lots_domain.normalize_lot({"id": "lot_corr1", "symbol": "600519.SH", "qty": 100, "cost_price": 100.0}),
    )
    lots_domain.save_one(
        tmp_path,
        lots_domain.normalize_lot({"id": "lot_corr2", "symbol": "000858.SZ", "qty": 100, "cost_price": 100.0}),
    )
    today = date.today()
    dates = [today - timedelta(days=(25 - i)) for i in range(25)]
    prices = [100.0 + (i * 1.5) + ((-1) ** i) * 2.0 for i in range(25)]
    bars = pl.DataFrame({"trade_date": dates, "close": prices})
    repo = _FakeRepo(bars)
    res = compute_portfolio_correlation(repo, tmp_path, days=20)
    assert len(res["symbols"]) == 2
    assert res["matrix"][0][1] == 1.0
    assert len(res["high_corr_pairs"]) == 1
