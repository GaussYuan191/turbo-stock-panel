"""研报 PDF / 文本因子抽取器定向测试。"""
from __future__ import annotations

import asyncio
import io
import json

import pytest
from pypdf import PdfWriter

from app.factors import report_extractor as re_mod


def _make_blank_pdf(n_pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(n_pages):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_pdf_size_and_page_limits_rejected():
    oversized = b"%PDF-1.4" + b"0" * (re_mod.MAX_PDF_BYTES + 1)
    with pytest.raises(ValueError, match="20 MB"):
        re_mod.extract_text_from_pdf(oversized, filename="huge.pdf")

    too_many_pages = _make_blank_pdf(re_mod.MAX_PDF_PAGES + 1)
    with pytest.raises(ValueError, match="120 页"):
        re_mod.extract_text_from_pdf(too_many_pages, filename="many.pdf")

    empty_text_pdf = _make_blank_pdf(2)
    with pytest.raises(ValueError, match="扫描"):
        re_mod.extract_text_from_pdf(empty_text_pdf, filename="scan.pdf")


def test_check_field_feasibility_marks_missing_local_fields():
    ok, norm, missing = re_mod.check_field_feasibility(["close", "vol", "pct_chg"])
    assert ok is True
    assert missing == []
    assert set(norm) == {"close", "volume", "change_pct"}

    ok2, _norm2, missing2 = re_mod.check_field_feasibility(["close", "level2_order_book", "tick_bid_vol"])
    assert ok2 is False
    assert missing2 == ["level2_order_book", "tick_bid_vol"]


def test_extract_factors_dedupe_and_infeasible(monkeypatch):
    calls: list[str] = []

    async def fake_ai(messages, **kwargs):
        system = messages[0]["content"]
        calls.append(system[:12])
        if "初筛" in system:
            return json.dumps({"relevant": True, "reason": "含量化因子公式"})
        return json.dumps({
            "factors": [
                {
                    "name": "5日反转因子",
                    "suggested_id": "uf_rev_5d",
                    "economic_rationale": "短期超涨回落",
                    "math_formula": "-sum(change_pct, 5)",
                    "direction_hint": "high",
                    "required_fields": ["change_pct"],
                    "source_excerpt": "近5日收益率负值",
                },
                {
                    "name": "5日反转因子",
                    "suggested_id": "uf_rev_5d",
                    "economic_rationale": "重复条目",
                    "math_formula": "-sum(change_pct, 5)",
                    "direction_hint": "high",
                    "required_fields": ["change_pct"],
                },
                {
                    "name": "盘口委托失衡",
                    "suggested_id": "uf_l2_imbalance",
                    "economic_rationale": "依赖逐笔委托簿",
                    "math_formula": "(bid1 - ask1) / (bid1 + ask1)",
                    "direction_hint": "high",
                    "required_fields": ["level2_order_book", "close"],
                },
            ]
        })

    monkeypatch.setattr(re_mod, "generate_ai_text", fake_ai)
    result = asyncio.run(re_mod.extract_factors_from_text("包含短期反转与委托失衡的研报内容"))
    assert result.chunks_relevant == 1
    assert len(result.candidates) == 2

    rev = result.candidates[0]
    assert rev.feasible is True
    assert rev.missing_fields == []
    assert rev.suggested_id == "uf_rev_5d"

    l2 = result.candidates[1]
    assert l2.feasible is False
    assert l2.missing_fields == ["level2_order_book"]


def test_irrelevant_report_skipped(monkeypatch):
    async def fake_ai(messages, **kwargs):
        return json.dumps({"relevant": False, "reason": "纯宏观新闻"})

    monkeypatch.setattr(re_mod, "generate_ai_text", fake_ai)
    result = asyncio.run(re_mod.extract_factors_from_text("宏观利率走势回顾"))
    assert result.chunks_relevant == 0
    assert result.candidates == []
    assert result.skipped_reason == "纯宏观新闻"
