"""策略 -> 模拟盘自动建户与同步 API 契约测试。"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.paper import router as paper_router
from app.api.strategy import (
    CompositeChildItem,
    StrategyCodeSaveRequest,
    StrategyCompositeSaveRequest,
    _save_composite_strategy,
    _save_strategy_code,
    publish_ai_strategy,
)
from app.strategy import paper, paper_auto, paper_strategy_sync
from app.strategy.engine import StrategyEngine


class _FakeEngine:
    def __init__(self, strategies: list[dict]):
        self._items = strategies

    def list_strategies(self, *, include_research: bool = False):
        if include_research:
            return list(self._items)
        return [s for s in self._items if not s.get("research_only")]

    def get(self, sid: str):
        for s in self._items:
            if s["id"] == sid:
                return SimpleNamespace(meta=s)
        raise ValueError(f"unknown strategy: {sid}")


def _code(strategy_id: str, name: str = "测试策略") -> str:
    return f'''"""测试策略"""
import polars as pl

META = {{
    "id": "{strategy_id}",
    "name": "{name}",
    "description": "测试描述",
    "tags": ["测试"],
    "params": [],
    "scoring": {{}},
}}

ENTRY_SIGNALS = []
EXIT_SIGNALS = []
STOP_LOSS = -0.05
MAX_HOLD_DAYS = 20

RULES = """
1. 规则一
"""

def filter(df: pl.DataFrame, params: dict) -> pl.Expr:
    return pl.lit(True)
'''


def _req(tmp_path: Path, engine: StrategyEngine):
    repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    return SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(repo=repo, strategy_engine=engine))
    )


def _paper_client(tmp_path: Path, engine) -> TestClient:
    app = FastAPI()
    app.include_router(paper_router)
    app.state.repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        resolve_asset_type=lambda s: "stock",
    )
    app.state.strategy_engine = engine
    return TestClient(app)


def test_bootstrap_first_install_only_active_public_and_idempotent(tmp_path: Path):
    engine = _FakeEngine([
        {"id": "trend_breakout", "name": "趋势突破"},
        {"id": "macd_golden", "name": "MACD金叉"},  # 默认归档 (不在 DEFAULT_ACTIVE_STRATEGIES)
        {"id": "custom_alpha", "name": "自定义阿尔法"},
        {"id": "ai_draft", "name": "AI草稿", "research_only": True},
    ])

    created = paper_strategy_sync.bootstrap_first_install(tmp_path, engine)
    created_ids = {c["strategy_id"] for c in created}
    assert created_ids == {"trend_breakout", "custom_alpha"}

    marker = tmp_path / "paper" / paper_strategy_sync.BOOTSTRAP_MARKER_NAME
    assert marker.exists()

    # 检查账户元数据与规则
    for item in created:
        acc = paper.get_account(tmp_path, item["account"])
        assert acc is not None
        assert acc["strategy_id"] == item["strategy_id"]
        assert acc["auto_created"] is True
        rules = paper_auto.load_auto_rules(tmp_path, item["account"])
        assert len(rules) == 1
        assert rules[0]["match_kind"] == "strategy"
        assert rules[0]["match_id"] == item["strategy_id"]
        assert rules[0]["side"] == "auto"
        assert rules[0]["max_positions"] == 5
        assert rules[0]["entry_fill"] == "open_t+1"
        assert rules[0]["exit_fill"] == "open_t+1"
        assert rules[0]["position_sizing"] == "equal"
        assert rules[0]["enabled"] is True

    # 删除账户后再次引导不复活
    deleted_acc = created[0]["account"]
    paper.delete_account(tmp_path, deleted_acc, force=True)
    again = paper_strategy_sync.bootstrap_first_install(tmp_path, engine)
    assert again == []
    assert paper.get_account(tmp_path, deleted_acc) is None


def test_bootstrap_skips_when_existing_accounts_present(tmp_path: Path):
    paper.create_account(tmp_path, 500_000.0, account_id="arena_existing", name="已有账户")
    engine = _FakeEngine([{"id": "trend_breakout", "name": "趋势突破"}])

    created = paper_strategy_sync.bootstrap_first_install(tmp_path, engine)
    assert created == []
    assert paper.list_account_ids(tmp_path) == ["arena_existing"]
    assert (tmp_path / "paper" / paper_strategy_sync.BOOTSTRAP_MARKER_NAME).exists()


def test_ensure_strategy_account_deduplicates_all_sources(tmp_path: Path):
    # 1. arena_* + 禁用规则
    paper.create_account(tmp_path, 1_000_000.0, account_id="arena_1", name="对比一")
    paper_auto.create_auto_rule(tmp_path, {
        "name": "对比·s1", "match_kind": "strategy", "match_id": "s1",
        "side": "auto", "size_mode": "pct_equity", "size_value": 10.0,
        "order_type": "next_open", "cooldown_days": 5, "max_positions": 10,
        "enabled": False,
    }, account_id="arena_1")

    # 2. paper_execution 绑定
    paper.create_account(tmp_path, 1_000_000.0, account_id="exec_1", name="快照一")
    exec_dir = tmp_path / "user_data" / "extensions" / "paper_execution"
    exec_dir.mkdir(parents=True, exist_ok=True)
    (exec_dir / "exec_1.json").write_text(
        json.dumps({"snapshot": {"strategy_id": "s2"}}),
        encoding="utf-8",
    )

    assert paper_strategy_sync.ensure_strategy_account(tmp_path, "s1", "S1") is None
    assert paper_strategy_sync.ensure_strategy_account(tmp_path, "s2", "S2") is None

    # 3. 新策略建户后幂等
    first = paper_strategy_sync.ensure_strategy_account(tmp_path, "s3", "S3")
    assert first is not None and first["account"].startswith("strat_")
    assert paper_strategy_sync.ensure_strategy_account(tmp_path, "s3", "S3") is None


def test_strategy_create_composite_and_publish_auto_create_accounts(tmp_path: Path):
    custom_dir = tmp_path / "strategies" / "custom"
    ai_dir = tmp_path / "strategies" / "ai"
    comp_dir = tmp_path / "strategies" / "composite"
    engine = StrategyEngine(strategy_dirs=[custom_dir, ai_dir, comp_dir])
    req_obj = _req(tmp_path, engine)

    # 1. 创建自定义策略 -> 自动建户
    _save_strategy_code(
        StrategyCodeSaveRequest(
            strategy_id="custom_auto_1",
            target_source="custom",
            mode="create",
            code=_code("custom_auto_1", "自动追踪一"),
            name="自动追踪一",
        ),
        req_obj,
    )
    assert "custom_auto_1" in paper_strategy_sync.tracked_strategy_ids(tmp_path)

    # 删除该账户后做 update -> 不复活
    acc_id = paper_strategy_sync.strategy_account_id("custom_auto_1")
    paper.delete_account(tmp_path, acc_id, force=True)
    _save_strategy_code(
        StrategyCodeSaveRequest(
            strategy_id="custom_auto_1",
            target_source="custom",
            mode="update",
            code=_code("custom_auto_1", "自动追踪一-改"),
            name="自动追踪一-改",
        ),
        req_obj,
    )
    assert "custom_auto_1" not in paper_strategy_sync.tracked_strategy_ids(tmp_path)

    # 2. 创建叠加策略 -> 自动建户
    _save_composite_strategy(
        StrategyCompositeSaveRequest(
            strategy_id="composite_auto_1",
            name="组合自动一",
            description="",
            children=[CompositeChildItem(strategy_id="custom_auto_1", weight=1.0)],
            merge_mode="union",
            min_confirm=0,
            mode="create",
        ),
        req_obj,
    )
    assert "composite_auto_1" in paper_strategy_sync.tracked_strategy_ids(tmp_path)

    # 3. 保存 AI 草稿 -> 不建户; publish 后 -> 自动建户
    _save_strategy_code(
        StrategyCodeSaveRequest(
            strategy_id="ai_auto_1",
            target_source="ai",
            mode="create",
            code=_code("ai_auto_1", "AI自动一"),
            name="AI自动一",
        ),
        req_obj,
    )
    assert "ai_auto_1" not in paper_strategy_sync.tracked_strategy_ids(tmp_path)

    publish_ai_strategy("ai_auto_1", req_obj)
    assert "ai_auto_1" in paper_strategy_sync.tracked_strategy_ids(tmp_path)


def test_compare_missing_strategies_and_sync_api(tmp_path: Path):
    engine = _FakeEngine([
        {"id": "trend_breakout", "name": "趋势突破"},
        {"id": "bullish_alignment", "name": "均线多头"},
    ])
    c = _paper_client(tmp_path, engine)

    # 预先只给 trend_breakout 建户
    paper_strategy_sync.ensure_strategy_account(tmp_path, "trend_breakout", "趋势突破")

    resp = c.get("/api/paper/compare")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["accounts"]) == 1
    assert data["accounts"][0]["strategy_id"] == "trend_breakout"
    assert [m["id"] for m in data["missing_strategies"]] == ["bullish_alignment"]

    sync_resp = c.post("/api/paper/sync_strategies", json={"initial_cash": 500_000})
    assert sync_resp.status_code == 200, sync_resp.text
    sync_data = sync_resp.json()
    assert [x["strategy_id"] for x in sync_data["created"]] == ["bullish_alignment"]
    assert sync_data["missing_strategies"] == []

    # 再次调用幂等
    sync_again = c.post("/api/paper/sync_strategies", json={})
    assert sync_again.status_code == 200
    assert sync_again.json()["created"] == []
