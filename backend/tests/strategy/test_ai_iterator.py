"""AI 策略迭代器最优回滚、标记解析与记忆闭环测试。"""
from __future__ import annotations

import ast
import asyncio
import json

from app.services import tool_catalog
from app.strategy import ai_iterator as it
from app.strategy import iteration_memory
from app.strategy.ai_generator import AIStrategyGenerator as RealGen
from app.strategy.ai_generator import find_meta_assignment

V1_CODE = '''"""v1 策略"""
import polars as pl

META = {
    "id": "ai_placeholder",
    "name": "v1",
    "description": "v1",
    "tags": ["ai"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "params": [],
    "scoring": {"change_pct": 1.0},
    "order_by": "score",
    "descending": True,
    "limit": 100,
}

EXECUTION_BACKEND = "polars_expr"

def filter(df: pl.DataFrame, params: dict) -> pl.Expr:
    return pl.col("close") > pl.col("ma5")
'''

V2_BAD_CODE = V1_CODE.replace(
    'return pl.col("close") > pl.col("ma5")',
    'return (pl.col("close") > pl.col("ma5")) & (pl.col("volume") > pl.col("vol_ma5") * 5.0)',
).replace('"name": "v1"', '"name": "v2_bad"')

V3_GOOD_CODE = V1_CODE.replace(
    'return pl.col("close") > pl.col("ma5")',
    'return (pl.col("close") > pl.col("ma5")) & (pl.col("ma5") > pl.col("ma20"))',
).replace('"name": "v1"', '"name": "v3_good"')

META = {
    "name": "v1",
    "description": "v1",
    "tags": ["ai"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "params": [],
    "scoring": {"change_pct": 1.0},
    "order_by": "score",
    "descending": True,
    "limit": 100,
}


class _FakeEngine:
    def __init__(self):
        self.reloads = 0

    def has(self, sid):
        return False

    def reload(self):
        self.reloads += 1


class _FakeGenerator:
    def __init__(self, **kwargs):
        pass

    def needs_structural_repair(self, result):
        return False

    def _get_guide(self):
        return "guide"

    async def generate(self, prompt):
        return {"code": V1_CODE, "meta": dict(META), "valid": True, "error": None}

    def validate_code(self, code):
        stripped = RealGen._extract_code_block(code)
        return {"code": stripped, "meta": dict(META), "valid": True, "error": None}

    async def repair_code(self, code, error):
        raise AssertionError("unexpected repair")


def test_parse_structured_markers_and_fallback():
    text = (
        "[HYPOTHESIS] 均线过滤减少震荡\n"
        "[CHANGE] 新增 ma5 > ma20\n"
        "[EXPECTED] 提升夏普并降低回撤\n"
        "```python\nx = 1\n```"
    )
    hyp, chg, exp, summary = it._parse_structured_markers(text)
    assert hyp == "均线过滤减少震荡"
    assert chg == "新增 ma5 > ma20"
    assert exp == "提升夏普并降低回撤"
    assert summary == "新增 ma5 > ma20"

    hyp2, chg2, _exp2, summary2 = it._parse_structured_markers("简单改进\n```python\nx = 1\n```")
    assert hyp2 == ""
    assert chg2 == ""
    assert summary2 == "简单改进"


def test_rollback_on_regress_keeps_best_code_on_disk(monkeypatch, tmp_path):
    """第 2 轮改坏 (夏普骤降) 触发自动回滚, 末轮落盘文件必须是最优的 v1 (或更优 v3)."""
    monkeypatch.setattr(it, "AIStrategyGenerator", _FakeGenerator)

    seen_prompts: list[str] = []
    call_idx = 0

    async def fake_loop(messages, tools, *, execute_tool, **kwargs):
        nonlocal call_idx
        call_idx += 1
        user_msg = messages[-1]["content"]
        seen_prompts.append(user_msg)
        draft_id = user_msg.split("策略草稿已保存为 ", 1)[1].split("。", 1)[0]
        await execute_tool("run_backtest", {"strategy_id": draft_id})
        if call_idx == 1:
            return [{
                "role": "assistant",
                "content": (
                    "[HYPOTHESIS] 放大成交量阈值过滤噪音\n"
                    "[CHANGE] 增加 volume > vol_ma5 * 5\n"
                    "[EXPECTED] 提升胜率\n"
                    f"```python\n{V2_BAD_CODE}\n```"
                ),
            }]
        return [{
            "role": "assistant",
            "content": f"[CHANGE] 维持最优\n```python\n{V1_CODE}\n```",
        }]

    bt_calls = 0

    async def fake_execute(name, args, **kwargs):
        nonlocal bt_calls
        bt_calls += 1
        if bt_calls == 1:
            # v1 基线很好
            return {"ok": True, "result": {"stats": {
                "sharpe": 1.6, "max_drawdown": -0.10, "total_return": 0.25, "win_rate": 0.58, "n_trades": 30,
            }}}
        # v2_bad 显著退化
        return {"ok": True, "result": {"stats": {
            "sharpe": 0.2, "max_drawdown": -0.30, "total_return": -0.05, "win_rate": 0.35, "n_trades": 8,
        }}}

    monkeypatch.setattr(it, "generate_ai_text_with_tools", fake_loop)
    monkeypatch.setattr(tool_catalog, "execute_tool", fake_execute)

    # 预先写入一条带敏感盲测数值的历史教训, 验证注入 Prompt 不含盲测数值
    iteration_memory.append_entry(
        tmp_path,
        {
            "strategy_id": "ai_old",
            "outcome": "overfit_flag",
            "holdout_verdict": "overfit",
            "execution_backend": "polars_expr",
            "asset_type": "stock",
            "hypothesis": "均线策略",
            "lesson": "2026-08-01 盲测夏普 -1.2 过于激进",
        },
    )

    result = asyncio.run(
        it.AIStrategyIterator(max_rounds=2).iterate(
            "做一个均线策略",
            engine=_FakeEngine(),
            data_dir=str(tmp_path),
            enforce_isolation=False,
            use_memory=True,
            rollback_on_regress=True,
        )
    )
    assert result["rolled_back_rounds"] == [2]
    assert result["best_round"] == 1
    assert result["rounds"][1]["rolled_back"] is True
    assert result["rounds"][1]["decision"] == "reject"
    assert "自动回滚" in result["rounds"][1]["negative_knowledge"]
    assert "vol_ma5 * 5.0" not in result["final_code"]

    # 落盘文件为最优 v1 且 research_only=True
    draft_path = tmp_path / "strategies" / "ai" / f"{result['draft_strategy_id']}.py"
    disk_code = draft_path.read_text(encoding="utf-8")
    assert "vol_ma5 * 5.0" not in disk_code
    assert ast.literal_eval(find_meta_assignment(disk_code)[1])["research_only"] is True

    # Prompt 注入了历史记忆但绝不含盲测数值与日期
    assert "历史避坑教训" in seen_prompts[0]
    assert "2026-08-01" not in seen_prompts[0]
    assert "-1.2" not in seen_prompts[0]
    # 第 2 轮提示词携带上轮回滚反馈且基于 v1 而非 v2_bad
    assert "已回滚" in seen_prompts[1]
    assert "vol_ma5 * 5.0" not in seen_prompts[1]


def test_zero_trades_triggers_rollback_and_records_lesson(monkeypatch, tmp_path):
    monkeypatch.setattr(it, "AIStrategyGenerator", _FakeGenerator)

    async def fake_loop(messages, tools, *, execute_tool, **kwargs):
        draft_id = messages[-1]["content"].split("策略草稿已保存为 ", 1)[1].split("。", 1)[0]
        await execute_tool("run_backtest", {"strategy_id": draft_id})
        return [{
            "role": "assistant",
            "content": (
                "[CHANGE] 极端放量阈值\n"
                f"```python\n{V2_BAD_CODE}\n```"
            ),
        }]

    bt_calls = 0

    async def fake_execute(name, args, **kwargs):
        nonlocal bt_calls
        bt_calls += 1
        if bt_calls == 1:
            return {"ok": True, "result": {"stats": {
                "sharpe": 1.2, "max_drawdown": -0.12, "total_return": 0.15, "n_trades": 20,
            }}}
        return {"ok": True, "result": {"stats": {
            "sharpe": 0.0, "max_drawdown": 0.0, "total_return": 0.0, "n_trades": 0,
        }}}

    monkeypatch.setattr(it, "generate_ai_text_with_tools", fake_loop)
    monkeypatch.setattr(tool_catalog, "execute_tool", fake_execute)

    result = asyncio.run(
        it.AIStrategyIterator(max_rounds=1).iterate(
            "放量策略",
            engine=_FakeEngine(),
            data_dir=str(tmp_path),
            enforce_isolation=False,
        )
    )
    assert result["rolled_back_rounds"] == [2]
    assert result["best_round"] == 1
    assert "vol_ma5 * 5.0" not in result["final_code"]
    items, _total = iteration_memory.list_entries(tmp_path, outcome="zero_trades")
    assert len(items) == 1
    assert json.dumps(items[0], ensure_ascii=False)
