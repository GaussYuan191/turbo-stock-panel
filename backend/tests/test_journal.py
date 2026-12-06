"""每日复盘总结服务与 API 测试: CRUD、交易日回溯、单位口径、统计、Markdown导出与流式起草。"""
from __future__ import annotations

import asyncio
import json
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.journal import router as journal_router
from app.services import journal


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(journal.settings, "data_dir", tmp_path)
    yield tmp_path


def test_upsert_list_get_delete_entry_roundtrip():
    saved = journal.upsert_entry(
        "2026-12-04",
        {
            "title": "主线缩量分歧，守住纪律未追高",
            "market_cycle": "分歧",
            "market_difficulty": "均衡震荡",
            "mindset": "冷静客观",
            "discipline_score": 5,
            "behavior_tags": ["知行合一", "严守止损"],
            "sections": {
                "market_read": "沪指微涨，两市缩量 1200 亿。",
                "trade_attribution": "持仓按 5 日线移动止盈半仓。",
                "lessons": "盘中冲高忍住没追跟风票。",
                "tomorrow_outlook": "观察量能能否重回 1.5 万亿。",
            },
            "tomorrow_plans": [
                {"id": "p1", "target": "算力核心", "condition": "竞价高开且不破分时均线", "action": "持股待涨"},
            ],
            "market_snapshot": {
                "as_of": "2026-12-04",
                "indices": [{"symbol": "000001.SH", "name": "上证指数", "last_price": 3400.0, "change_pct": 0.42}],
                "breadth": {"total": 5000, "up": 2800, "down": 2000, "flat": 200, "up_pct": 56.0, "median_pct": 0.31},
                "amount_total": 1.62e12,
                "limit": {"limit_up": 68, "limit_down": 5, "broken": 18, "max_boards": 5, "seal_rate": 79.0},
                "emotion": {"score": 66.0, "label": "偏暖"},
                "top_industries": [],
                "bottom_industries": [],
                "top_concepts": [],
            },
        },
    )
    assert saved["trade_date"] == "2026-12-04"
    assert saved["discipline_score"] == 5
    created_at = saved["created_at"]
    assert created_at

    # 更新时应保留 created_at 并更新字段
    updated = journal.upsert_entry("2026-12-04", {**saved, "discipline_score": 4})
    assert updated["created_at"] == created_at
    assert updated["discipline_score"] == 4

    items = journal.list_entries()
    assert len(items) == 1
    assert journal.get_entry("2026-12-04")["title"] == "主线缩量分歧，守住纪律未追高"

    md = journal.export_entry_markdown(updated)
    assert "2026-12-04 交易复盘总结" in md
    assert "上证指数 +0.42%" in md
    assert "若 竞价高开且不破分时均线 → 则 持股待涨" in md

    assert journal.delete_entry("2026-12-04") is True
    assert journal.get_entry("2026-12-04") is None
    assert journal.delete_entry("2026-12-04") is False


def test_resolve_prev_trading_day_skips_weekend_and_uses_db():
    class FakeRepo:
        def execute_all(self, sql, params):
            return [(date(2026, 12, 4),)]

    assert journal.resolve_prev_trading_day(FakeRepo(), date(2026, 12, 7)) == date(2026, 12, 4)
    # 无 repo 时周一应跳过周日周六回到上周五
    assert journal.resolve_prev_trading_day(None, date(2026, 12, 7)) == date(2026, 12, 4)


def test_build_snapshot_explicit_unit_conversion_and_prev_plan(monkeypatch, tmp_path):
    # 写入前一日 (2026-12-03) 复盘总结作为预案来源
    journal.upsert_entry(
        "2026-12-03",
        {
            "title": "前日",
            "sections": {"tomorrow_outlook": "观察算力回流"},
            "tomorrow_plans": [
                {"id": "prev_1", "target": "核心A", "condition": "回踩10日线承接", "action": "低吸1成"},
            ],
        },
    )

    monkeypatch.setattr(
        journal,
        "build_market_overview",
        lambda repo, qs, ds, as_of=None: {
            "as_of": "2026-12-04",
            "indices": [{"symbol": "000001.SH", "name": "上证指数", "last_price": 3410.0, "change_pct": 1.25}],
            "breadth": {"total": 5000, "up": 3500, "down": 1300, "flat": 200, "up_pct": 70.0, "median_pct": 0.85},
            "amount": {"total": 1.85e12},
            "limit": {"limit_up": 85, "limit_down": 3, "broken": 15, "max_boards": 6, "seal_rate": 85.0},
            "emotion": {"score": 74.0, "label": "强势"},
            "industry_rank": {"leading": [{"name": "半导体", "avg_pct": 0.031}], "lagging": [{"name": "煤炭", "avg_pct": -0.012}]},
            "concept_rank": {"leading": [{"name": "算力", "avg_pct": 0.029}], "lagging": []},
        },
    )
    monkeypatch.setattr(
        journal.lots_domain,
        "load_all",
        lambda data_dir: [{"id": "l1", "symbol": "688981.SH", "qty": 100, "cost_price": 80.0}],
    )
    # read_symbol_quotes 的 change_pct 是小数制 (0.0366 = +3.66%)
    monkeypatch.setattr(
        journal,
        "read_symbol_quotes",
        lambda repo, qs, syms, freshness: [
            {"symbol": "688981.SH", "name": "中芯国际", "price": 88.0, "change_pct": 0.0366}
        ],
    )
    monkeypatch.setattr(journal.watchlist, "read_quote_selection", lambda g: ([], None, ["688981.SH"]))
    monkeypatch.setattr(
        journal.market_recap_reports,
        "list_reports",
        lambda: [
            {
                "id": "mkr_1",
                "as_of": "2026-12-04",
                "slot": "post_close",
                "summary": "放量普涨",
                "emotion_score": 74,
                "emotion_label": "强势",
                "content": "### 1. 定调\n放量普涨主线聚焦半导体。",
                "created_at": "2026-12-04T16:00:00",
            }
        ],
    )
    monkeypatch.setattr(journal.paper_domain, "list_account_ids", lambda d: [])

    fake_repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        execute_all=lambda sql, params: [(date(2026, 12, 3),)],
    )
    bundle = journal.build_journal_snapshot(fake_repo, None, None, target_date=date(2026, 12, 4))

    assert bundle["trade_date"] == "2026-12-04"
    assert bundle["prev_trade_date"] == "2026-12-03"
    assert bundle["prev_plan_source"]["tomorrow_plans"][0]["target"] == "核心A"
    # overview 指数已是百分点 1.25; 持仓报价小数 0.0366 必须显式转换为 +3.66%; 行业 avg_pct 0.031 -> 3.1
    assert bundle["snapshot"]["market"]["indices"][0]["change_pct"] == 1.25
    assert bundle["snapshot"]["market"]["top_industries"][0] == {
        "name": "半导体", "change_pct": 3.1, "up_count": None, "limit_up_count": None,
    }
    assert bundle["snapshot"]["recaps"][0]["content"] == "### 1. 定调\n放量普涨主线聚焦半导体。"
    holding = bundle["snapshot"]["holdings"][0]
    assert holding["day_change_pct"] == 3.66
    assert holding["pnl_pct"] == 10.0
    assert holding["unrealized_pnl"] == 800.0


def test_stats_and_api_routes(tmp_path):
    journal.upsert_entry(
        "2026-12-03",
        {
            "discipline_score": 2,
            "market_cycle": "高潮",
            "mindset": "贪婪亢奋",
            "behavior_tags": ["追高FOMO", "仓位过重"],
            "prev_plan_verdicts": [{"plan_id": "a", "condition": "x", "action": "y", "verdict": "missed", "note": ""}],
            "market_snapshot": {"emotion": {"score": 82.0, "label": "强势"}},
        },
    )
    journal.upsert_entry(
        "2026-12-04",
        {
            "discipline_score": 5,
            "market_cycle": "分歧",
            "mindset": "冷静客观",
            "behavior_tags": ["知行合一", "追高FOMO"],
            "prev_plan_verdicts": [{"plan_id": "b", "condition": "x", "action": "y", "verdict": "matched", "note": ""}],
            "market_snapshot": {"emotion": {"score": 68.0, "label": "偏暖"}},
        },
    )

    stats = journal.build_journal_stats(days=30)
    assert stats["total_entries"] == 2
    assert stats["avg_discipline_score"] == 3.5
    assert stats["plan_verdict_summary"]["hit_rate_pct"] == 50.0
    fomo = next(m for m in stats["mistake_counts"] if m["tag"] == "追高FOMO")
    assert fomo["count"] == 2
    assert fomo["avg_emotion_score"] == 75.0

    app = FastAPI()
    app.state.repo = None
    app.include_router(journal_router)
    client = TestClient(app)

    assert client.get("/api/journal/meta").status_code == 200
    assert len(client.get("/api/journal/entries").json()["entries"]) == 2
    exp = client.get("/api/journal/export?date=2026-12-04")
    assert exp.status_code == 200
    assert exp.json()["filename"] == "复盘总结_2026-12-04.md"
    assert client.put("/api/journal/entries/bad-date", json={"discipline_score": 3}).status_code == 400


def test_draft_journal_stream_success_and_error(monkeypatch):
    async def fake_stream_ok(messages, **kwargs):
        assert any("2026-12-04" in m["content"] for m in messages)
        yield "## 1. 今日盘面与情绪周期定性\n缩量修复。\n"
        yield "## 2. 今日操作与持仓归因\n按计划持有。"

    import app.services.ai_provider as ai_provider

    monkeypatch.setattr(ai_provider, "stream_ai_text", fake_stream_ok)

    async def collect():
        return [
            json.loads(chunk)
            async for chunk in journal.draft_journal_stream(
                None,
                trade_date=date(2026, 12, 4),
                raw_notes="早盘忍住没追高",
            )
        ]

    events = asyncio.run(collect())
    assert events[0]["type"] == "meta"
    assert any(e["type"] == "delta" for e in events)
    assert events[-1]["type"] == "done"

    async def fake_stream_fail(messages, **kwargs):
        raise RuntimeError("未配置 API Key")
        yield ""  # pragma: no cover

    monkeypatch.setattr(ai_provider, "stream_ai_text", fake_stream_fail)
    err_events = asyncio.run(collect())
    assert err_events[-1]["type"] == "error"
    assert "未配置 API Key" in err_events[-1]["message"]
