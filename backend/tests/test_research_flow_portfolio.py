from datetime import date, datetime
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom import research_flow
from app.custom.research_flow.portfolio_history import build_portfolio_pnl_history
from app.market_time import CN_TZ
from app.strategy import lots as lots_domain


def _save_lot(tmp_path, **overrides):
    lot = lots_domain.normalize_lot({
        "id": overrides.pop("id", "lot_a1"),
        "symbol": overrides.pop("symbol", "600519.SH"),
        "account": overrides.pop("account", lots_domain.DEFAULT_ACCOUNT),
        "qty": overrides.pop("qty", 100),
        "cost_price": overrides.pop("cost_price", 10.0),
        "buy_date": overrides.pop("buy_date", None),
        "target_pct": 10,
        "stop_pct": 5,
        "remind_date": None,
        "lead_days": 1,
        **overrides,
    })
    lots_domain.save_one(tmp_path, lot)
    return lot


def test_portfolio_accounts_crud_and_reassign_on_delete(tmp_path):
    _save_lot(tmp_path, id="lot_s1", symbol="600519.SH", account="华泰主账户", qty=200, cost_price=15.0)

    app = FastAPI()
    app.include_router(research_flow.router)
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    client = TestClient(app)

    # Create / update custom account
    res_put = client.put(
        "/api/custom/research-flow/portfolio-accounts",
        json={"name": "华泰主账户", "note": "中线趋势仓", "color": "emerald"},
    )
    assert res_put.status_code == 200
    accounts = res_put.json()["accounts"]
    ht = next(a for a in accounts if a["name"] == "华泰主账户")
    assert ht["note"] == "中线趋势仓"
    assert ht["color"] == "emerald"
    assert ht["lot_count"] == 1

    # Default account cannot be deleted
    res_del_default = client.delete(f"/api/custom/research-flow/portfolio-accounts/{lots_domain.DEFAULT_ACCOUNT}")
    assert res_del_default.status_code == 422

    # Deleting custom account migrates its lots to 默认账户
    res_del = client.delete("/api/custom/research-flow/portfolio-accounts/华泰主账户")
    assert res_del.status_code == 200
    migrated = lots_domain.load_all(tmp_path)
    assert len(migrated) == 1
    assert migrated[0]["account"] == lots_domain.DEFAULT_ACCOUNT


def test_portfolio_pnl_history_multi_account_raw_close_buy_date_and_suspension(monkeypatch, tmp_path):
    d1, d2, d3, d4 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4)

    # Account 1: 默认账户 holds 000001.SZ (100 shares @ cost 10.0) before window; suspended on d3 (repeats d2 price)
    _save_lot(tmp_path, id="lot_d1", symbol="000001.SZ", account=lots_domain.DEFAULT_ACCOUNT, qty=100, cost_price=10.0)
    # Account 2: 短线仓 holds same 000001.SZ (200 shares @ cost 11.5) bought on d3, plus 510300.SH ETF (1000 @ cost 4.0) via close fallback
    _save_lot(tmp_path, id="lot_s1", symbol="000001.SZ", account="短线仓", qty=200, cost_price=11.5, buy_date="2026-12-03")
    _save_lot(tmp_path, id="lot_s2", symbol="510300.SH", account="短线仓", qty=1000, cost_price=4.0)

    stock_bars = pl.DataFrame([
        {"symbol": "000001.SZ", "date": d1, "raw_close": 11.0, "close": 5.5},
        {"symbol": "000001.SZ", "date": d2, "raw_close": 12.0, "close": 6.0},
        # d3 missing (suspended) -> carries forward d2 raw_close=12.0
        {"symbol": "000001.SZ", "date": d4, "raw_close": 13.0, "close": 6.5},
    ])
    etf_bars = pl.DataFrame([
        {"date": d1, "raw_close": None, "close": 4.1},
        {"date": d2, "raw_close": None, "close": 4.2},
        {"date": d3, "raw_close": None, "close": 4.25},
        {"date": d4, "raw_close": None, "close": 4.3},
    ])

    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_etf_symbol_set=lambda: {"510300.SH"},
        get_daily_batch=lambda *args, **kwargs: stock_bars,
        get_etf_daily=lambda sym, *args, **kwargs: etf_bars if sym == "510300.SH" else pl.DataFrame(),
    )
    monkeypatch.setattr("app.custom.research_flow.portfolio_history.read_symbol_quotes", lambda *args: [])

    history = build_portfolio_pnl_history(
        repo,
        None,
        None,
        days=10,
        now=datetime(2026, 12, 4, 16, 0, tzinfo=CN_TZ),
    )

    assert history["dates"] == ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
    assert history["price_basis"] == "close_fallback"

    acc_default = next(a for a in history["accounts"] if a["account"] == lots_domain.DEFAULT_ACCOUNT)
    acc_short = next(a for a in history["accounts"] if a["account"] == "短线仓")

    # 默认账户: raw_close = 11, 12, 12(carry), 13 -> pnl = 100, 200, 200, 300; daily change = None, +100, 0, +100
    assert [p["floating_pnl"] for p in acc_default["series"]] == [100.0, 200.0, 200.0, 300.0]
    assert [p["daily_pnl_change"] for p in acc_default["series"]] == [None, 100.0, 0.0, 100.0]

    # 短线仓:
    # d1: only ETF @4.1 -> pnl +100
    # d2: only ETF @4.2 -> pnl +200, change +100
    # d3: ETF @4.25 (+50) AND lot_s1 bought on d3 @cost 11.5 vs carried price 12.0 (+100) -> pnl = +250 +100 = +350, change = +50 +100 = +150
    # d4: ETF @4.3 (+50) AND lot_s1 @13.0 vs prev 12.0 (+200) -> pnl = +300 +300 = +600, change = +50 +200 = +250
    assert [p["floating_pnl"] for p in acc_short["series"]] == [100.0, 200.0, 350.0, 600.0]
    assert [p["daily_pnl_change"] for p in acc_short["series"]] == [None, 100.0, 150.0, 250.0]

    # Total equals sum of both accounts every day
    for idx in range(4):
        assert history["total"][idx]["floating_pnl"] == pytest.approx(
            acc_default["series"][idx]["floating_pnl"] + acc_short["series"][idx]["floating_pnl"],
        )
        if history["total"][idx]["daily_pnl_change"] is not None:
            assert history["total"][idx]["daily_pnl_change"] == pytest.approx(
                acc_default["series"][idx]["daily_pnl_change"] + acc_short["series"][idx]["daily_pnl_change"],
            )
