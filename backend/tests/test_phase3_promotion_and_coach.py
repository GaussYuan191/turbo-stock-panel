"""Unit tests for T10 promotion pipeline, cockpit guardian warnings, and weekly coach."""
from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import guardian as guardian_api
from app.services import cockpit as cockpit_svc
from app.services import weekly_coach
from app.services.guardian_store import GuardianStore
from app.strategy import lots as lots_domain
from app.strategy import paper, paper_auto


class _FakeStrategy:
    def __init__(self, sid: str, name: str):
        self.id = sid
        self.meta = {"name": name, "asset_types": ["stock"]}


class _FakeStrategyEngine:
    def __init__(self, strategies: dict[str, _FakeStrategy]):
        self._strategies = strategies

    def get(self, sid: str):
        if sid not in self._strategies:
            raise ValueError(f"not found: {sid}")
        return self._strategies[sid]


class _FakeRunStore:
    def list_runs(self, limit=1, statuses=None):
        return []

    def read_summary(self, run_id: str):
        return {}


class _FakeGuardianManager:
    def __init__(self):
        self.store = _FakeRunStore()
        self.started: list[dict] = []

    def start(self, req, fingerprint, force=True, source="manual"):
        run_id = f"run_{len(self.started) + 1}"
        self.started.append({"run_id": run_id, "req": req, "source": source})
        return {"run_id": run_id, "status": "queued"}


def test_promote_strategy_creates_paper_and_guardian_idempotently(tmp_path: Path, monkeypatch):
    data_dir = tmp_path
    app = FastAPI()
    manager = _FakeGuardianManager()
    app.state.repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=data_dir),
        latest_enriched_date=lambda asset_type: date(2026, 12, 25),
    )
    app.state.strategy_engine = _FakeStrategyEngine({"trend_breakout": _FakeStrategy("trend_breakout", "趋势突破")})
    app.state.guardian_manager = manager
    app.include_router(guardian_api.router)

    monkeypatch.setattr("app.services.guardian_schedule.build_guardian_fingerprint", lambda repo: {"rev": "test"})
    monkeypatch.setattr("app.strategy.paper_watch.sync_from_state", lambda state, d: None)

    client = TestClient(app)

    r1 = client.post(
        "/api/backtest/guardian/trend_breakout/promote",
        json={"objective": "sharpe", "source": "wfo", "initial_cash": 200000},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["ok"] is True
    assert d1["paper_reused"] is False
    assert d1["guardian_enrolled"] is True
    assert d1["guardian_already_enrolled"] is False
    assert d1["guardian_run_id"] == "run_1"

    # Verify paper account and auto rule persisted
    accs = paper.list_accounts(data_dir)
    assert len(accs) == 1
    rules = paper_auto.load_auto_rules(data_dir, d1["paper_account_id"])
    assert len(rules) == 1
    assert rules[0]["match_kind"] == "strategy"
    assert rules[0]["match_id"] == "trend_breakout"
    assert rules[0]["side"] == "auto"

    # Second promote call must reuse Paper account and keep Guardian enrolled
    r2 = client.post(
        "/api/backtest/guardian/trend_breakout/promote",
        json={"objective": "sharpe", "source": "optimizer"},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["paper_reused"] is True
    assert d2["paper_account_id"] == d1["paper_account_id"]
    assert d2["guardian_already_enrolled"] is True
    assert len(paper.list_accounts(data_dir)) == 1


def test_cockpit_loads_real_guardian_warnings(tmp_path: Path):
    data_dir = tmp_path
    store = GuardianStore(data_dir)
    store.create_baseline(
        "s_watch",
        kind="trailing_reference",
        data_as_of="2026-12-20",
        objective="sharpe",
        metrics={"score": 1.2},
    )
    store.set_status("s_watch", "watch", reason="连续退化")
    store.append_check("s_watch", {"checked_at": "2026-12-25T16:00:00", "verdict": "watch", "degradation_pct": 0.32})

    store.create_baseline(
        "s_ok",
        kind="trailing_reference",
        data_as_of="2026-12-20",
        objective="sharpe",
        metrics={"score": 1.5},
    )

    eng = _FakeStrategyEngine({"s_watch": _FakeStrategy("s_watch", "动量观察策略")})
    warnings = cockpit_svc._load_guardian_warnings(data_dir, strategy_engine=eng)
    assert len(warnings) == 1
    assert warnings[0]["strategy_id"] == "s_watch"
    assert warnings[0]["name"] == "动量观察策略"
    assert warnings[0]["status"] == "watch"
    assert warnings[0]["degradation_pct"] == 0.32
    assert "降权" in warnings[0]["suggested_action"]


def test_weekly_coach_works_without_ai_key(tmp_path: Path, monkeypatch):
    data_dir = tmp_path
    today = date(2026, 12, 26)
    lots_domain.append_closed_trades(
        data_dir,
        [
            {
                "id": "ct_1",
                "lot_id": "lot_1",
                "symbol": "600519.SH",
                "account": "default",
                "qty": 100,
                "buy_date": "2026-12-18",
                "buy_price": 1500.0,
                "sell_date": "2026-12-24",
                "sell_price": 1450.0,
                "fees": 50.0,
                "realized_pnl": -5050.0,
                "realized_pnl_pct": -3.37,
                "r_multiple": -1.2,
                "behavior_tags": ["追高FOMO"],
                "note": "追高",
            },
            {
                "id": "ct_2",
                "lot_id": "lot_2",
                "symbol": "000858.SZ",
                "account": "default",
                "qty": 200,
                "buy_date": "2026-12-19",
                "buy_price": 140.0,
                "sell_date": "2026-12-25",
                "sell_price": 148.0,
                "fees": 20.0,
                "realized_pnl": 1580.0,
                "realized_pnl_pct": 5.64,
                "r_multiple": 1.1,
                "behavior_tags": ["严守止损"],
                "note": "",
            },
        ],
    )

    store = GuardianStore(data_dir)
    store.create_baseline(
        "s_ret",
        kind="trailing_reference",
        data_as_of="2026-12-20",
        objective="sharpe",
        metrics={"score": 1.0},
    )
    store.set_status("s_ret", "retired", reason="回撤超限")

    monkeypatch.setattr(
        "app.services.journal.build_journal_stats",
        lambda days=30: {
            "window_entries": 3,
            "avg_discipline_score": 3.2,
            "plan_verdict_summary": {"hit_rate_pct": 66.7, "total": 3},
            "mistake_counts": [{"tag": "追高FOMO", "count": 1}],
            "good_tag_counts": [{"tag": "严守止损", "count": 1}],
            "behavior_pnl_attribution": [
                {"tag": "追高FOMO", "is_good": False, "trade_count": 1, "win_count": 0, "loss_count": 1, "total_pnl": -5050.0, "avg_pnl": -5050.0},
                {"tag": "严守止损", "is_good": True, "trade_count": 1, "win_count": 1, "loss_count": 0, "total_pnl": 1580.0, "avg_pnl": 1580.0},
            ],
        },
    )
    monkeypatch.setattr("app.services.ai_provider.ai_configured", lambda provider=None: False)

    report = asyncio.run(
        weekly_coach.generate_weekly_coach_report(
            data_dir,
            days=7,
            use_ai=True,
            today=today,
        )
    )
    assert report["ai_enhanced"] is False
    assert report["ai_status"] == "unconfigured"
    assert report["closed_trades_summary"]["count"] == 2
    assert report["closed_trades_summary"]["win_rate_pct"] == 50.0
    assert report["closed_trades_summary"]["total_pnl"] == -3470.0
    assert report["guardian_summary"]["retired"] == 1
    assert "追高FOMO" in report["markdown"]
    assert "周度个人交易体检报告" in report["markdown"]
    assert len(report["action_items"]) >= 2


def test_weekly_coach_uses_ai_tools_when_configured(tmp_path: Path, monkeypatch):
    data_dir = tmp_path
    monkeypatch.setattr(
        "app.services.journal.build_journal_stats",
        lambda days=30: {
            "window_entries": 0,
            "avg_discipline_score": 0,
            "plan_verdict_summary": {},
            "mistake_counts": [],
            "good_tag_counts": [],
            "behavior_pnl_attribution": [],
        },
    )
    monkeypatch.setattr("app.services.ai_provider.ai_configured", lambda provider=None: True)

    async def _fake_with_tools(messages, tools, *, execute_tool, **kwargs):
        await execute_tool("get_weekly_closed_trades_detail", {})
        return [*messages, {"role": "assistant", "content": "# AI 增强周报\n本周执行稳健。"}]

    monkeypatch.setattr("app.services.ai_provider.generate_ai_text_with_tools", _fake_with_tools)

    report = asyncio.run(
        weekly_coach.generate_weekly_coach_report(
            data_dir,
            days=7,
            use_ai=True,
            today=date(2026, 12, 26),
        )
    )
    assert report["ai_enhanced"] is True
    assert report["ai_status"] == "enhanced"
    assert "AI 增强周报" in report["markdown"]
