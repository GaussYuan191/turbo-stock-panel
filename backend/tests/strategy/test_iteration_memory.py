"""AI 迭代进化记忆单元测试: 原子写/裁剪、检索排序、长度截断、防盲测泄漏、API。"""
from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.strategy import router as strategy_router
from app.strategy import iteration_memory


def test_atomic_append_trim_and_delete(tmp_path, monkeypatch):
    monkeypatch.setattr(iteration_memory, "MAX_ENTRIES", 5)
    monkeypatch.setattr(iteration_memory, "KEEP_ENTRIES", 3)

    ids = []
    for i in range(6):
        entry = iteration_memory.append_entry(
            tmp_path,
            {
                "strategy_id": f"ai_{i}",
                "outcome": "regressed",
                "lesson": f"教训 {i}",
            },
        )
        ids.append(entry["entry_id"])

    items, total = iteration_memory.list_entries(tmp_path, limit=20)
    assert total == 3
    assert [it["entry_id"] for it in items] == list(reversed(ids[-3:]))
    assert not (tmp_path / "user_data" / f"{iteration_memory.MEMORY_FILENAME}.tmp").exists()

    assert iteration_memory.delete_entry(tmp_path, ids[-1]) is True
    assert iteration_memory.delete_entry(tmp_path, "mem_nonexistent") is False
    items_after, total_after = iteration_memory.list_entries(tmp_path, limit=20)
    assert total_after == 2
    assert ids[-1] not in [it["entry_id"] for it in items_after]


def test_retrieve_ranking_limits_and_prompt_leak_protection(tmp_path):
    # 插入 4 条负知识 + 3 条正知识, 含敏感盲测日期和数值
    for i in range(4):
        iteration_memory.append_entry(
            tmp_path,
            {
                "strategy_id": f"ai_neg_{i}",
                "execution_backend": "polars_expr",
                "asset_type": "stock",
                "factor_refs": ["ma20", "volume"] if i == 0 else ["rsi_14"],
                "hypothesis": "均线放量突破" if i == 0 else "其他尝试",
                "outcome": "overfit_flag" if i == 1 else "regressed",
                "holdout_verdict": "overfit" if i == 1 else "warning",
                "lesson": (
                    "2026-09-15 盲测夏普 -0.85, 盲测收益 -12.3% — 过滤条件过严"
                    if i == 1
                    else f"均线放量改动 {i} 导致退化"
                ),
            },
        )
    for i in range(3):
        iteration_memory.append_entry(
            tmp_path,
            {
                "strategy_id": f"ai_pos_{i}",
                "execution_backend": "polars_expr",
                "asset_type": "stock",
                "factor_refs": ["ma20", "volume"] if i == 2 else [],
                "hypothesis": "均线突破提升夏普" if i == 2 else "通用改善",
                "outcome": "improved",
                "lesson": f"有效改动 {i}: " + ("放宽成交量阈值提升稳定度 " * 15),
            },
        )

    res = iteration_memory.retrieve_lessons(
        tmp_path,
        prompt="做一个均线放量突破策略",
        code='pl.col("close") > pl.col("ma20")',
        asset_type="stock",
        execution_backend="polars_expr",
        max_negative=3,
        max_positive=2,
        max_chars=600,
    )
    assert len(res["negative"]) == 3
    assert len(res["positive"]) == 2
    assert len(res["prompt_block"]) <= 600
    # 严禁泄漏盲测日期或具体数值
    assert "2026-09-15" not in res["prompt_block"]
    assert "-0.85" not in res["prompt_block"]
    assert "-12.3%" not in res["prompt_block"]


def test_memory_api_list_and_delete(tmp_path):
    saved = iteration_memory.append_entry(
        tmp_path,
        {"strategy_id": "ai_api", "outcome": "zero_trades", "lesson": "阈值过严 0 成交"},
    )
    app = FastAPI()
    app.include_router(strategy_router)
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    client = TestClient(app)

    listed = client.get("/api/strategies/ai/memory?limit=10&outcome=zero_trades")
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 1
    assert body["items"][0]["entry_id"] == saved["entry_id"]

    removed = client.delete(f"/api/strategies/ai/memory/{saved['entry_id']}")
    assert removed.status_code == 200
    assert removed.json()["ok"] is True

    missing = client.delete(f"/api/strategies/ai/memory/{saved['entry_id']}")
    assert missing.status_code == 404
