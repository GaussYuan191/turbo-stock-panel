"""Tests for T04 closed trades ledger, partial/full lot close, and THS CSV import."""
from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import lots as lots_api
from app.strategy import lots as lots_domain
from app.strategy import monitor_rules


def _make_client(tmp_path: Path) -> TestClient:
    app = FastAPI()
    app.state.repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        resolve_asset_type=lambda _s: "stock",
        load_instruments=lambda: None,
    )
    app.state.monitor_engine = None
    app.include_router(lots_api.router)
    return TestClient(app)


def test_parse_ths_gbk_tab_delimited_csv():
    # Typical 同花顺 (THS) tab-delimited GBK export with formula quoting and non-trade rows
    raw_text = (
        "成交日期\t证券代码\t证券名称\t操作\t成交数量\t成交均价\t成交金额\t手续费\t印花税\t过户费\t合同编号\n"
        '20261201\t="600519"\t贵州茅台\t证券买入\t100\t1500.00\t150000.00\t37.50\t0.00\t1.50\t10001\n'
        '20261202\t="000001"\t平安银行\t银行转证券\t0\t0.00\t50000.00\t0.00\t0.00\t0.00\t10002\n'
        '20261205\t="600519"\t贵州茅台\t证券卖出\t100\t1600.00\t160000.00\t40.00\t80.00\t1.60\t10003\n'
    )
    parsed = lots_domain.parse_broker_csv(raw_text.encode("gb18030"))
    assert parsed["broker_hint"] == "同花顺 (THS)"
    assert parsed["delimiter"] == "tab"
    assert parsed["buy_count"] == 1
    assert parsed["sell_count"] == 1
    assert parsed["skipped_count"] == 1
    assert parsed["rows"][0]["symbol"] == "600519.SH"
    assert parsed["rows"][0]["date"] == "2026-12-01"
    assert parsed["rows"][0]["fees"] == 39.0
    assert parsed["rows"][1]["fees"] == 121.6


def test_import_ths_csv_fifo_and_idempotent_dedup(tmp_path: Path):
    client = _make_client(tmp_path)
    raw_text = (
        "成交日期,证券代码,证券名称,操作,成交数量,成交均价,手续费,印花税,过户费,合同编号\n"
        '20261201,="000858",五粮液,买入,200,100.00,5.00,0.00,0.20,H001\n'
        '20261203,="000858",五粮液,卖出,100,110.00,5.00,5.50,0.10,H002\n'
    )
    b64 = base64.b64encode(raw_text.encode("gbk")).decode("ascii")

    # Dry run must not mutate disk
    preview = client.post("/api/lots/import-csv", json={"content_base64": b64, "dry_run": True})
    assert preview.status_code == 200
    assert preview.json()["buy_count"] == 1
    assert preview.json()["sell_count"] == 1
    assert lots_domain.load_all(tmp_path) == []

    # Actual import executes buy + FIFO partial sell
    applied = client.post(
        "/api/lots/import-csv",
        json={"content_base64": b64, "dry_run": False, "default_stop_pct": 5.0, "attach_default_stop": True},
    )
    assert applied.status_code == 200
    data = applied.json()
    assert data["created_lots"] == 1
    assert data["closed_count"] == 1
    assert data["unmatched_sells"] == 0

    open_lots = lots_domain.load_all(tmp_path)
    assert len(open_lots) == 1
    assert open_lots[0]["symbol"] == "000858.SZ"
    assert open_lots[0]["qty"] == 100
    assert open_lots[0]["stop_pct"] == 5.0

    closed = client.get("/api/lots/closed").json()
    assert closed["summary"]["count"] == 1
    trade = closed["trades"][0]
    assert trade["realized_pnl"] == 989.4  # (110-100)*100 - 10.6
    assert trade["r_multiple"] is not None

    # Re-importing exact same file must be idempotent (0 new lots, 0 new closes)
    dup = client.post("/api/lots/import-csv", json={"content_base64": b64, "dry_run": False})
    assert dup.status_code == 200
    assert dup.json()["created_lots"] == 0
    assert dup.json()["closed_count"] == 0
    assert dup.json()["duplicate_count"] == 2


def test_partial_and_full_close_lot_lifecycle(tmp_path: Path):
    client = _make_client(tmp_path)
    created = client.post(
        "/api/lots",
        json={
            "id": "lot_test_close",
            "symbol": "600519.SH",
            "qty": 200,
            "cost_price": 100.0,
            "buy_date": "2026-12-01",
            "stop_pct": 5.0,
            "target_pct": 10.0,
        },
    )
    assert created.status_code == 200
    assert monitor_rules.load_one(tmp_path, "lot_test_close_p") is not None

    # Partial close: 100 shares at 105
    p_res = client.post(
        "/api/lots/lot_test_close/close",
        json={"sell_qty": 100, "sell_price": 105.0, "sell_date": "2026-12-05", "fees": 10.0},
    )
    assert p_res.status_code == 200
    assert p_res.json()["remaining_lot"]["qty"] == 100
    assert p_res.json()["closed_trade"]["realized_pnl"] == 490.0
    assert monitor_rules.load_one(tmp_path, "lot_test_close_p") is not None

    # Full close remaining 100 shares at 95
    f_res = client.post(
        "/api/lots/lot_test_close/close",
        json={"sell_qty": 100, "sell_price": 95.0, "sell_date": "2026-12-08", "fees": 10.0},
    )
    assert f_res.status_code == 200
    assert f_res.json()["remaining_lot"] is None
    assert monitor_rules.load_one(tmp_path, "lot_test_close_p") is None
    assert lots_domain.load_all(tmp_path) == []

    summary = client.get("/api/lots/closed").json()["summary"]
    assert summary["count"] == 2
    assert summary["win_count"] == 1
    assert summary["loss_count"] == 1
    assert summary["win_rate_pct"] == 50.0
    assert summary["total_realized_pnl"] == -20.0


def test_dynamic_trailing_and_breakeven_stop_rules():
    lot = lots_domain.normalize_lot(
        {
            "id": "lot_dyn",
            "symbol": "600519.SH",
            "qty": 100,
            "cost_price": 100.0,
            "stop_pct": 5.0,               # 95.0
            "breakeven_trigger_pct": 8.0,  # triggered since peak=120 >= 108 -> 100.15
            "trailing_stop_pct": 6.0,      # 120 * 0.94 = 112.8 (tightest!)
            "peak_price": 120.0,
        }
    )
    lots_domain.validate_lot(lot)
    price_rule, _ = lots_domain.lot_to_rules(lot)
    assert price_rule is not None
    stop_cond = next(c for c in price_rule["conditions"] if c["op"] == "<=")
    assert stop_cond["value"] == 112.8
    assert "移动止损" in price_rule["message"]
