"""Tests for T01 cockpit session detection and lightweight snapshot aggregation."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from app.services import cockpit
from app.services import journal as journal_svc
from app.strategy import lots as lots_domain


def test_detect_trading_session_boundaries():
    assert cockpit.detect_trading_session(datetime(2026, 12, 25, 8, 50)) == "pre_open"
    assert cockpit.detect_trading_session(datetime(2026, 12, 25, 9, 15)) == "auction"
    assert cockpit.detect_trading_session(datetime(2026, 12, 25, 9, 25)) == "auction"
    assert cockpit.detect_trading_session(datetime(2026, 12, 25, 9, 30)) == "intraday"
    assert cockpit.detect_trading_session(datetime(2026, 12, 25, 14, 29)) == "intraday"
    assert cockpit.detect_trading_session(datetime(2026, 12, 25, 14, 30)) == "tail"
    assert cockpit.detect_trading_session(datetime(2026, 12, 25, 15, 5)) == "post_close"


def test_cockpit_snapshot_empty_store_and_override(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(journal_svc.settings, "data_dir", tmp_path)
    snap = cockpit.build_cockpit_snapshot(
        None,
        None,
        tmp_path,
        session_override="tail",
        now=datetime(2026, 12, 25, 10, 0),
    )
    assert snap["auto_session"] == "intraday"
    assert snap["session"] == "tail"
    assert snap["market_regime"]["ready"] is False
    assert snap["holdings"]["count"] == 0
    assert snap["active_plans"]["count"] == 0
    assert snap["closed_today"]["count"] == 0
    assert snap["upcoming_events"]["cache_ready"] is False


def test_cockpit_snapshot_with_lots_plans_and_closed_trades(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(journal_svc.settings, "data_dir", tmp_path)
    lots_domain.save_one(
        tmp_path,
        lots_domain.normalize_lot(
            {"id": "lot_c1", "symbol": "600519.SH", "qty": 100, "cost_price": 1500.0, "stop_pct": 5.0}
        ),
    )
    journal_svc.upsert_entry(
        "2026-12-24",
        {
            "tomorrow_plans": [
                {"id": "p1", "symbol": "000858.SZ", "condition_type": "price_above", "trigger_value": 130.0, "action": "观察"}
            ]
        },
    )
    lots_domain.append_closed_trades(
        tmp_path,
        [
            lots_domain.compute_closed_trade(
                lot_id="lot_old",
                symbol="300750.SZ",
                account="默认账户",
                qty=100,
                buy_price=200.0,
                sell_price=210.0,
                sell_date="2026-12-25",
                fees=10.0,
            )
        ],
    )
    snap = cockpit.build_cockpit_snapshot(
        None,
        None,
        tmp_path,
        now=datetime(2026, 12, 25, 15, 30),
    )
    assert snap["session"] == "post_close"
    assert snap["holdings"]["count"] == 1
    assert snap["active_plans"]["count"] == 1
    assert snap["closed_today"]["count"] == 1
    assert snap["closed_today"]["summary"]["total_realized_pnl"] == 990.0


def test_cockpit_snapshot_resolves_etf_name_and_price(tmp_path: Path, monkeypatch):
    from datetime import date

    import polars as pl

    monkeypatch.setattr(journal_svc.settings, "data_dir", tmp_path)
    lots_domain.save_one(
        tmp_path,
        lots_domain.normalize_lot(
            {"id": "lot_etf1", "symbol": "518880.SH", "qty": 1000, "cost_price": 7.0, "stop_pct": 5.0}
        ),
    )

    class _FakeRepo:
        def resolve_asset_type(self, symbol: str) -> str:
            return "etf" if symbol == "518880.SH" else "stock"

        def get_name_map(self, symbols: list[str]) -> dict[str, str]:
            return {"518880.SH": "黄金ETF华安"}

        def get_daily_asset(self, asset_type: str, symbol: str, start, end, refresh_latest=False):
            assert asset_type == "etf"
            return pl.DataFrame({"date": [date(2026, 12, 24), date(2026, 12, 25)], "close": [7.2, 7.4]})

    snap = cockpit.build_cockpit_snapshot(
        _FakeRepo(),
        None,
        tmp_path,
        now=datetime(2026, 12, 25, 10, 30),
    )
    item = snap["holdings"]["items"][0]
    assert item["name"] == "黄金ETF华安"
    assert item["last_price"] == 7.4
    assert item["pnl_pct"] == 5.71


def test_cockpit_reads_real_event_calendar_cache_keys(tmp_path: Path, monkeypatch):
    from datetime import date, timedelta

    from app.custom.stock_research.store import ResearchStore

    monkeypatch.setattr(journal_svc.settings, "data_dir", tmp_path)
    today = date(2026, 12, 26)
    tomorrow = (today + timedelta(days=1)).isoformat()
    week = today - timedelta(days=today.weekday())

    store = ResearchStore(tmp_path)
    store.save_snapshots(
        [
            (
                "600519.SH",
                "reports",
                [
                    {
                        "APPOINT_PUBLISH_DATE": tomorrow,
                        "REPORT_DATE": "2026-09-30",
                        "REPORT_TYPE_NAME": "三季报",
                    }
                ],
            ),
            (
                "@calendar",
                f"macro.{week}",
                [
                    {
                        "date": tomorrow,
                        "name": "中国",
                        "title": "PMI 公布",
                    }
                ],
            ),
        ],
        saved_at="2026-12-26T00:00:00+00:00",
    )

    res = cockpit.load_cached_calendar_events(
        tmp_path,
        ["600519.SH"],
        {"600519.SH": "贵州茅台"},
        today,
        days=7,
    )
    assert res["cache_ready"] is True
    kinds = {it["kind"] for it in res["items"]}
    assert "财报" in kinds
    assert "宏观" in kinds


def test_cockpit_dynamic_stop_cash_t1_and_urgency_sort(tmp_path: Path, monkeypatch):
    from datetime import date

    import polars as pl

    from app.services import risk_check

    monkeypatch.setattr(journal_svc.settings, "data_dir", tmp_path)
    risk_check.save_account_cash(tmp_path, "默认账户", 200_000.0)

    # 1) 正常持仓 (买入较早, T+1 可卖, 保本止损触发)
    lots_domain.save_one(
        tmp_path,
        lots_domain.normalize_lot({
            "id": "lot_ok",
            "symbol": "600519.SH",
            "qty": 100,
            "cost_price": 100.0,
            "buy_date": "2026-12-20",
            "stop_pct": 5.0,
            "breakeven_trigger_pct": 8.0,
            "peak_price": 112.0,
        }),
    )
    # 2) 未设止损 (今日买入, T+1 锁定)
    lots_domain.save_one(
        tmp_path,
        lots_domain.normalize_lot({
            "id": "lot_nostop",
            "symbol": "000858.SZ",
            "qty": 200,
            "cost_price": 50.0,
            "buy_date": "2026-12-25",
            "stop_pct": 0.0,
            "remind_date": "2026-12-30",
        }),
    )
    # 3) 跌破静态止损 (最紧急)
    lots_domain.save_one(
        tmp_path,
        lots_domain.normalize_lot({
            "id": "lot_breach",
            "symbol": "300750.SZ",
            "qty": 100,
            "cost_price": 200.0,
            "buy_date": "2026-12-22",
            "stop_pct": 5.0,
        }),
    )

    class _FakeRepo:
        def resolve_asset_type(self, symbol: str) -> str:
            return "stock"

        def get_name_map(self, symbols: list[str]) -> dict[str, str]:
            return {"600519.SH": "茅台", "000858.SZ": "五粮液", "300750.SZ": "宁德"}

        def get_daily_asset(self, asset_type: str, symbol: str, start, end, refresh_latest=False):
            prices = {
                "600519.SH": [108.0, 110.0],
                "000858.SZ": [51.0, 50.5],
                "300750.SZ": [195.0, 185.0],
            }
            return pl.DataFrame({"date": [date(2026, 12, 24), date(2026, 12, 25)], "close": prices[symbol]})

    snap = cockpit.build_cockpit_snapshot(
        _FakeRepo(),
        None,
        tmp_path,
        now=datetime(2026, 12, 25, 10, 30),
    )
    # 现金 200k + 持仓 (11k + 10.1k + 18.5k = 39.6k) => 总权益 239.6k, 仓位 16.5%
    assert snap["holdings"]["cash_configured"] is True
    assert snap["holdings"]["weight_basis"] == "total_equity"
    assert snap["holdings"]["total_market_value"] == 39600.0
    assert snap["holdings"]["total_cash"] == 200000.0
    assert snap["holdings"]["total_equity"] == 239600.0
    assert snap["holdings"]["position_pct"] == 16.5
    # 总权益口径下无虚高 25% 集中度预警
    assert snap["holdings"]["concentration_warnings"] == []

    # 紧急度排序: 破位 > 未设止损 > 正常
    ids = [h["id"] for h in snap["holdings"]["items"]]
    assert ids == ["lot_breach", "lot_nostop", "lot_ok"]

    by_id = {h["id"]: h for h in snap["holdings"]["items"]}
    assert by_id["lot_ok"]["stop_type"] == "breakeven"
    assert by_id["lot_ok"]["stop_price"] == 100.15
    assert by_id["lot_ok"]["t1_locked"] is False
    assert by_id["lot_nostop"]["t1_locked"] is True
    assert by_id["lot_breach"]["dist_to_stop_pct"] < 0
    assert snap["holdings"]["breached_stop_count"] == 1
    assert snap["holdings"]["unprotected_count"] == 1

    action_ids = [a["id"] for a in snap["action_items"]]
    assert action_ids[0] == "stop_breached"
    assert "unprotected_lots" in action_ids


def test_cockpit_live_quotes_ratio_to_pct_and_core_indices(tmp_path: Path, monkeypatch):
    import polars as pl

    from app.services import watchlist_quotes

    monkeypatch.setattr(journal_svc.settings, "data_dir", tmp_path)
    lots_domain.save_one(
        tmp_path,
        lots_domain.normalize_lot({
            "id": "lot_live1",
            "symbol": "002436.SZ",
            "qty": 1000,
            "cost_price": 22.0,
            "stop_pct": 5.0,
        }),
    )

    class _LiveRepo:
        def get_index_symbol_set(self):
            return {"000001.SH", "399001.SZ", "399006.SZ", "000680.SH"}

        def get_etf_symbol_set(self):
            return set()

        def get_enriched_latest(self, symbols=None, refresh=False):
            return pl.DataFrame(), None

        def get_enriched_latest_asset(self, asset, refresh=False):
            return pl.DataFrame(), None

        def get_prepared_daily(self, asset, symbols):
            return pl.DataFrame()

        def get_name_map(self, symbols):
            return {"002436.SZ": "兴森科技"}

        def resolve_asset_type(self, symbol):
            return "stock"

    def _fake_read_quotes(repo, qs, symbols, freshness):
        out = []
        for s in symbols:
            if s == "002436.SZ":
                out.append({
                    "symbol": s,
                    "name": "兴森科技",
                    "asset_type": "stock",
                    "price": 25.0,
                    "change_pct": 0.0366,  # 小数制
                    "quote_freshness": {"data_date": "2026-12-25", "freshness": "live", "is_realtime": True},
                })
            elif s == "000001.SH":
                out.append({
                    "symbol": s,
                    "name": "上证指数",
                    "asset_type": "index",
                    "price": 3400.5,
                    "change_pct": -0.0052,  # 小数制
                    "quote_freshness": {"data_date": "2026-12-25", "freshness": "live", "is_realtime": True},
                })
        return out

    monkeypatch.setattr(cockpit, "read_symbol_quotes", _fake_read_quotes)
    monkeypatch.setattr(watchlist_quotes, "read_symbol_quotes", _fake_read_quotes)

    snap = cockpit.build_cockpit_snapshot(_LiveRepo(), None, tmp_path, now=datetime(2026, 12, 25, 10, 0))
    holding = snap["holdings"]["items"][0]
    assert holding["last_price"] == 25.0
    assert holding["change_pct"] == 3.66  # 显式转为百分点
    assert holding["is_live"] is True
    idx_sh = next(i for i in snap["core_indices"] if i["symbol"] == "000001.SH")
    assert idx_sh["price"] == 3400.5
    assert idx_sh["change_pct"] == -0.52


def test_cockpit_holding_events_prioritized_over_macro(tmp_path: Path, monkeypatch):
    from datetime import date, timedelta

    from app.custom.stock_research.store import ResearchStore

    monkeypatch.setattr(journal_svc.settings, "data_dir", tmp_path)
    today = date(2026, 12, 26)
    tomorrow = (today + timedelta(days=1)).isoformat()
    week = today - timedelta(days=today.weekday())

    macro_rows = [
        {"date": tomorrow, "name": "中国", "title": f"宏观事件 {i}"}
        for i in range(25)
    ]
    store = ResearchStore(tmp_path)
    store.save_snapshots(
        [
            ("@calendar", f"macro.{week}", macro_rows),
            (
                "600519.SH",
                "reports",
                [{"APPOINT_PUBLISH_DATE": tomorrow, "REPORT_DATE": "2026-12-31", "REPORT_TYPE_NAME": "年报"}],
            ),
        ],
        saved_at="2026-12-26T00:00:00+00:00",
    )

    res = cockpit.load_cached_calendar_events(
        tmp_path,
        ["600519.SH"],
        {"600519.SH": "贵州茅台"},
        today,
        days=7,
        held_symbols={"600519.SH"},
    )
    assert res["holding_event_count"] == 1
    assert res["macro_event_count"] == 25
    assert res["items"][0]["scope"] == "holding"
    assert res["items"][0]["symbol"] == "600519.SH"


def test_cockpit_quick_plan_endpoint_and_preserves_existing_journal(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.cockpit import router as cockpit_router
    from app.services import preferences

    monkeypatch.setattr(journal_svc.settings, "data_dir", tmp_path)
    monkeypatch.setattr(preferences, "get_webhook_default_channels", lambda: [])

    journal_svc.upsert_entry(
        "2026-12-27",
        {
            "sections": {"market_read": "保留已有复盘正文"},
            "tomorrow_plans": [{"id": "old_1", "symbol": "000001.SZ", "condition": "旧预案", "action": "观察"}],
        },
    )

    app = FastAPI()
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path), resolve_asset_type=lambda _s: "stock")
    app.state.quote_service = None
    app.state.strategy_engine = None
    app.state.monitor_engine = None
    app.include_router(cockpit_router)

    client = TestClient(app)

    bad = client.post("/api/cockpit/quick-plan", json={"symbol": "600519.SH", "condition_type": "price_above"})
    assert bad.status_code == 400

    res = client.post(
        "/api/cockpit/quick-plan",
        json={
            "symbol": "600519.SH",
            "condition_type": "price_above",
            "trigger_value": 1550.0,
            "action": "试仓1R",
            "trade_date": "2026-12-27",
            "create_monitor": True,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["rule"] is not None
    assert body["plan"]["linked_rule_id"] == body["rule"]["id"]

    saved = journal_svc.get_entry("2026-12-27")
    assert saved is not None
    assert saved["sections"]["market_read"] == "保留已有复盘正文"
    assert len(saved["tomorrow_plans"]) == 2
