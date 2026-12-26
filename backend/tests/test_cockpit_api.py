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
