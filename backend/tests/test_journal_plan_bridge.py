"""Tests for T02 structured journal plans -> monitor rule bridge & post-close auto-verify."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from app.services import journal as journal_svc
from app.strategy import monitor_rules


class _FakeRepo:
    def __init__(self, bars_by_symbol: dict[str, pl.DataFrame]):
        self._bars = bars_by_symbol

    def resolve_asset_type(self, symbol: str) -> str:
        return "stock"

    def get_daily(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        return self._bars.get(symbol, pl.DataFrame())


def test_legacy_text_plan_backward_compatible(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(journal_svc.settings, "data_dir", tmp_path)
    saved = journal_svc.upsert_entry(
        "2026-12-24",
        {
            "title": "旧格式测试",
            "tomorrow_plans": [{"id": "p1", "target": "上证指数", "condition": "回踩3400", "action": "低吸"}],
        },
    )
    assert len(saved["tomorrow_plans"]) == 1
    p = saved["tomorrow_plans"][0]
    assert p["condition_type"] == "text"
    assert p["symbol"] == ""
    assert p["trigger_value"] is None


def test_plan_to_monitor_rule_unit_conversion_and_idempotency(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(journal_svc.settings, "data_dir", tmp_path)
    journal_svc.upsert_entry(
        "2026-12-24",
        {
            "title": "结构化预案",
            "tomorrow_plans": [
                {
                    "id": "p_pct",
                    "symbol": "600519.SH",
                    "condition_type": "pct_above",
                    "trigger_value": 3.5,
                    "action": "突破关注",
                }
            ],
        },
    )
    repo = _FakeRepo({})
    r1 = journal_svc.plan_to_monitor_rule("2026-12-24", "p_pct", tmp_path, repo)
    rule1 = r1["rule"]
    assert rule1["conditions"][0]["field"] == "change_pct"
    # monitor.py uses decimal ratios (0.035 == +3.5%)
    assert rule1["conditions"][0]["value"] == pytest.approx(0.035)
    assert r1["entry"]["tomorrow_plans"][0]["linked_rule_id"] == rule1["id"]

    # Clicking again must reuse the same deterministic rule id
    r2 = journal_svc.plan_to_monitor_rule("2026-12-24", "p_pct", tmp_path, repo)
    assert r2["rule"]["id"] == rule1["id"]
    assert len(monitor_rules.load_all(tmp_path)) == 1


def test_verify_prev_plans_raw_ohlc_and_suspended(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(journal_svc.settings, "data_dir", tmp_path)
    journal_svc.upsert_entry(
        "2026-12-24",
        {
            "tomorrow_plans": [
                {"id": "p_hit", "symbol": "600519.SH", "condition_type": "price_above", "trigger_value": 1500.0},
                {"id": "p_miss", "symbol": "000858.SZ", "condition_type": "price_above", "trigger_value": 120.0},
                {"id": "p_susp", "symbol": "300750.SZ", "condition_type": "price_below", "trigger_value": 200.0},
            ],
        },
    )
    repo = _FakeRepo(
        {
            "600519.SH": pl.DataFrame(
                {
                    "trade_date": [date(2026, 12, 24), date(2026, 12, 25)],
                    "high": [1495.0, 1520.0],
                    "low": [1480.0, 1490.0],
                    "close": [1490.0, 1510.0],
                }
            ),
            "000858.SZ": pl.DataFrame(
                {
                    "trade_date": [date(2026, 12, 24), date(2026, 12, 25)],
                    "high": [118.0, 122.0],
                    "low": [115.0, 117.0],
                    "close": [116.0, 118.0],
                }
            ),
        }
    )
    res = journal_svc.verify_prev_plans("2026-12-25", repo)
    assert res["verified_count"] == 3
    by_id = {v["plan_id"]: v for v in res["verdicts"]}
    assert by_id["p_hit"]["verdict"] == "matched"
    assert by_id["p_miss"]["verdict"] == "missed"
    assert by_id["p_susp"]["verdict"] == "untriggered"
    assert "停牌" in by_id["p_susp"]["note"]


def test_journal_stats_behavior_pnl_attribution(tmp_path: Path, monkeypatch):
    from app.strategy import lots as lots_domain

    monkeypatch.setattr(journal_svc.settings, "data_dir", tmp_path)
    journal_svc.upsert_entry(
        "2026-12-25",
        {"behavior_tags": ["追高FOMO"]},
    )
    lots_domain.append_closed_trades(
        tmp_path,
        [
            lots_domain.compute_closed_trade(
                lot_id="l1",
                symbol="600519.SH",
                account="默认账户",
                qty=100,
                buy_price=100.0,
                sell_price=95.0,
                sell_date="2026-12-25",
                fees=10.0,
                behavior_tags=["追高FOMO"],
            ),
            lots_domain.compute_closed_trade(
                lot_id="l2",
                symbol="000858.SZ",
                account="默认账户",
                qty=100,
                buy_price=50.0,
                sell_price=56.0,
                sell_date="2026-12-25",
                fees=5.0,
                behavior_tags=["严守止损"],
            ),
        ],
    )
    stats = journal_svc.build_journal_stats(days=20)
    by_tag = {item["tag"]: item for item in stats["behavior_pnl_attribution"]}
    assert by_tag["追高FOMO"]["total_pnl"] == -510.0
    assert by_tag["追高FOMO"]["is_good"] is False
    assert by_tag["严守止损"]["total_pnl"] == 595.0
    assert by_tag["严守止损"]["is_good"] is True
    assert stats["realized_summary"]["total_realized_pnl"] == 85.0
