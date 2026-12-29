"""自由因子工厂定向测试: E009 自修复、Holdout 钳制、相关性去重、DSR 记账、强制 draft。"""
from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.factors import router as factors_router
from app.backtest import holdout_vault, research_ledger
from app.factors import ai_factory, store
from app.factors.registry import get_factor, unregister_factor
from app.factors.report_extractor import ExtractedFactorCandidate
from app.services import ai_provider


@pytest.fixture()
def cleanup_registry():
    created: set[str] = set()
    yield created
    for fid in created:
        unregister_factor(fid)


class _FakeEngine:
    """合成面板: 跨 cutoff 日期注入极值未来数据, 验证 Holdout Vault 严格钳制。"""

    def __init__(self, *, cutoff: date | None = None, end_date: date | None = None, n_days: int = 80) -> None:
        end = end_date or date.today()
        rows = []
        for idx in range(n_days):
            day = end - timedelta(days=n_days - 1 - idx)
            for sym, ret in (("A", 0.01), ("B", 0.02), ("C", 0.03), ("D", 0.04)):
                base = (1.0 + ret) ** idx * 10.0 * (ord(sym) - ord("A") + 1)
                # 盲测期故意翻转价格排序, 若泄漏则 IC 会变为负值
                if cutoff is not None and day > cutoff:
                    base = 1000.0 / (ord(sym) - ord("A") + 1)
                rows.append({
                    "symbol": sym,
                    "date": day,
                    "open": base,
                    "high": base * 1.01,
                    "low": base * 0.99,
                    "close": base,
                    "volume": 1000.0 + idx * 10.0,
                    "amount": base * 1000.0,
                    "turnover_rate": 2.0 + (ord(sym) - ord("A")) * 0.5,
                    "change_pct": ret,
                })
        self.panel = pl.DataFrame(rows).sort(["symbol", "date"])

    def load_panel(self, symbols, start, end, *, columns=None, asset_type="stock", **_kwargs):
        frame = self.panel.filter((pl.col("date") >= start) & (pl.col("date") <= end))
        if columns is not None:
            for col in columns:
                if col not in frame.columns:
                    frame = frame.with_columns(pl.lit(None).cast(pl.Float64).alias(col))
            frame = frame.select(columns)
        return frame


def test_e009_compile_failure_repaired_on_second_round(tmp_path, monkeypatch):
    today = date(2026, 6, 30)
    cutoff = date(2026, 6, 1)
    holdout_vault.update_vault_config(
        tmp_path, enabled=True, mode="fixed_date", holdout_start="2026-06-02", reference_date=today,
    )
    engine = _FakeEngine(cutoff=cutoff, end_date=today, n_days=90)

    responses = iter([
        json.dumps({
            "factors": [{
                "name": "嵌套窗口测试",
                "suggested_id": "uf_nested_fix",
                "economic_rationale": "测试自修复",
                "math_formula": "ts_mean(rank(close), 5)",
                "direction_hint": "high",
                "lang": "dsl",
                "formula": "ts_mean(rank(close), 5)",  # 触发 E009
            }]
        }),
        json.dumps({
            "lang": "dsl",
            "formula": "rank(ts_mean(close, 5))",  # 修复后合法且与收益同序
            "fix_summary": "将 rank 移至 ts_mean 外层消除 E009",
        }),
    ])

    async def fake_ai(messages, **kwargs):
        return next(responses)

    monkeypatch.setattr(ai_factory, "generate_ai_text", fake_ai)
    result = asyncio.run(
        ai_factory.generate_factors_by_topic(
            "均线动量",
            engine=engine,
            data_dir=tmp_path,
            count=1,
            days=30,
            reference_date=today,
        )
    )
    assert result["vault_clamped"] is True
    assert result["effective_end"] == cutoff.isoformat()
    assert result["n_trialed"] == 1
    cand = result["candidates"][0]
    assert cand["compiled_ok"] is True
    assert cand["formula"] == "rank(ts_mean(close, 5))"
    assert len(cand["repair_trace"]) == 1
    assert cand["repair_trace"][0]["errors"][0]["code"] == "E009"
    # 盲测期数据已被翻转, 若未钳制 IC 不会接近 +1
    assert cand["metrics"]["ic_mean"] == pytest.approx(1.0, abs=1e-4)

    # DSR 账本强制记账
    ledger_path = tmp_path / "user_data" / research_ledger.LEDGER_FILENAME
    assert ledger_path.is_file()
    entries = [json.loads(line) for line in ledger_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert any(e["source"] == "factor_factory" and e["n_trials_added"] == 1 for e in entries)


def test_trial_panel_clamped_enforces_cutoff(tmp_path):
    from app.factors.dsl import compile_formula

    today = date(2026, 6, 30)
    cutoff = date(2026, 5, 31)
    holdout_vault.update_vault_config(
        tmp_path, enabled=True, mode="fixed_date", holdout_start="2026-06-01", reference_date=today,
    )
    engine = _FakeEngine(cutoff=cutoff, end_date=today, n_days=80)
    compiled = compile_formula("close")
    panel, eff_end, clamped, cutoff_str = ai_factory._trial_panel_clamped(
        engine, tmp_path, compiled, "stock", 30, reference_date=today,
    )
    assert clamped is True
    assert eff_end == cutoff
    assert cutoff_str == cutoff.isoformat()
    assert panel["date"].max() <= cutoff


def test_high_corr_flagged_in_screen():
    cand = pl.DataFrame({
        "symbol": ["A", "B", "C", "A", "B", "C"],
        "date": [date(2026, 1, 1)] * 3 + [date(2026, 1, 2)] * 3,
        "__dsl_factor__": [1.0, 2.0, 3.0, 1.0, 2.0, 3.0],
    })
    ref = pl.DataFrame({
        "symbol": ["A", "B", "C", "A", "B", "C"],
        "date": [date(2026, 1, 1)] * 3 + [date(2026, 1, 2)] * 3,
        "momentum_5d": [1.0, 2.0, 3.0, 1.0, 2.0, 3.0],
    })
    max_corr, most_sim = ai_factory.compute_max_corr_with_existing(
        cand, ref, ["momentum_5d"], days=10,
    )
    assert max_corr == pytest.approx(1.0, abs=1e-6)
    assert most_sim == "momentum_5d"


def test_save_drafts_api_forces_draft_and_rejects_bad(tmp_path, cleanup_registry):
    app = FastAPI()
    app.include_router(factors_router)
    app.state.backtest_engine = _FakeEngine(end_date=date.today(), n_days=60)
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    client = TestClient(app)

    res = client.post("/api/factors/ai/save-drafts", json={
        "asset_type": "stock",
        "items": [
            {
                "suggested_id": "uf_factory_ok",
                "label": "工厂合法因子",
                "lang": "dsl",
                "formula": "rank(close)",
                "direction": "high",
            },
            {
                "suggested_id": "uf_factory_bad",
                "label": "非法公式",
                "lang": "dsl",
                "formula": "ts_delay(close, -3)",
            },
            {
                "suggested_id": "uf_factory_py",
                "label": "T2表达式因子",
                "lang": "python",
                "formula": 'ctx.col("close").rank().over("date")',
            },
        ],
    })
    assert res.status_code == 200
    body = res.json()
    assert len(body["saved"]) == 2
    assert len(body["failed"]) == 1
    assert "E005" in body["failed"][0]["error"]

    for item in body["saved"]:
        cleanup_registry.add(item["id"])
        assert item["status"] == "draft"
        spec = get_factor(item["id"])
        assert spec is not None and spec.stability == "experimental"

    on_disk = {d["id"]: d for d in store.load_all(tmp_path)}
    assert on_disk["uf_factory_ok"]["status"] == "draft"
    assert on_disk["uf_factory_py"]["lang"] == "python"


def test_from_report_endpoint_json_and_infeasible(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_provider, "ai_configured", lambda provider=None: True)

    async def fake_extract(*args, **kwargs):
        from app.factors.report_extractor import ReportExtractionResult

        return ReportExtractionResult(
            source_type="text",
            source_name="测试研报",
            page_count=None,
            chunks_total=1,
            chunks_relevant=1,
            candidates=[
                ExtractedFactorCandidate(
                    name="缺失L2字段因子",
                    suggested_id="uf_missing_l2",
                    economic_rationale="需盘口数据",
                    math_formula="bid1/ask1",
                    feasible=False,
                    missing_fields=["level2_order_book"],
                ),
            ],
        )

    monkeypatch.setattr(ai_factory, "extract_factors_from_text", fake_extract)
    app = FastAPI()
    app.include_router(factors_router)
    app.state.backtest_engine = _FakeEngine(end_date=date.today(), n_days=40)
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    client = TestClient(app)

    res = client.post("/api/factors/ai/from-report", json={"text": "研报正文"})
    assert res.status_code == 200
    body = res.json()
    assert body["n_trialed"] == 0
    assert body["candidates"][0]["screen_status"] == "infeasible"
    assert body["candidates"][0]["missing_fields"] == ["level2_order_book"]
