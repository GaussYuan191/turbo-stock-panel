"""跨次分析连续性引擎 + 增量分析 + 报告后自由追问（Prefix Cache & 幻觉隔离）测试。"""
from __future__ import annotations

import datetime
import json
import math
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import stock_analysis as stock_analysis_api
from app.config import settings
from app.custom.stock_research.store import ResearchStore
from app.services import ai_provider, stock_analyzer, stock_followup, stock_reports
from app.services.stock_continuity import (
    build_continuity_context,
    compute_bar_geometry,
    evaluate_levels_since,
    extract_report_state,
)


def _make_df(n: int = 40, *, start: datetime.date = datetime.date(2026, 10, 1)) -> pl.DataFrame:
    """生成 n 个工作日的合成日 K DataFrame。"""
    days: list[datetime.date] = []
    cur = start
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur)
        cur += datetime.timedelta(days=1)

    rows = []
    price = 10.0
    for i, d in enumerate(days):
        o = price
        c = round(price + (0.15 if i % 2 == 0 else -0.05), 2)
        h = round(max(o, c) + 0.1, 2)
        l_ = round(min(o, c) - 0.08, 2)
        ma20 = round(10.0 + i * 0.03, 2)
        rows.append({
            "date": d,
            "open": o,
            "high": h,
            "low": l_,
            "close": c,
            "raw_close": c,
            "volume": 100000.0 + i * 1000.0,
            "change_pct": round((c - o) / o, 6),
            "ma20": ma20,
            "atr_14": 0.4,
            "turnover_rate": 2.5,
        })
        price = c
    return pl.DataFrame(rows)


def test_compute_bar_geometry_classifications_and_nan_safety():
    bull = compute_bar_geometry({
        "date": "2026-12-25", "open": 10.0, "high": 11.0, "low": 10.0, "close": 10.95, "ma20": 10.2,
    })
    assert bull["candle_dir"] == "阳线"
    assert bull["bar_pattern"] == "强实体阳线"
    assert bull["vs_ma20"] == "站上MA20"
    assert bull["upper_wick_ratio"] == pytest.approx(0.05, abs=1e-3)

    doji = compute_bar_geometry({
        "date": "2026-12-25", "open": 10.0, "high": 10.5, "low": 9.5, "close": 10.05,
    })
    assert doji["bar_pattern"] == "十字星/极小实体"

    long_up = compute_bar_geometry({
        "date": "2026-12-25", "open": 10.0, "high": 11.0, "low": 9.9, "close": 10.3,
    })
    assert long_up["bar_pattern"] == "长上影阳线"

    flat = compute_bar_geometry({
        "date": "2026-12-25", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0,
    })
    assert flat["bar_pattern"] == "一字/平盘"
    assert flat["body_ratio"] is None

    nan_row = compute_bar_geometry({
        "date": "2026-12-25", "open": math.nan, "high": 10.0, "low": 9.0, "close": 9.5,
    })
    assert nan_row["bar_pattern"] == "数据缺失"


def test_evaluate_levels_since_detects_break_test_and_intact():
    levels = {
        "sr": [
            {"value": 10.8, "label": "压力1"},
            {"value": 12.0, "label": "压力2"},
            {"value": 9.8, "label": "支撑1"},
            {"value": 9.0, "label": "支撑2"},
        ]
    }
    bars_after = pl.DataFrame([
        {"date": datetime.date(2026, 12, 1), "high": 11.0, "low": 9.75, "close": 10.9},
    ])
    checks = evaluate_levels_since(levels, 10.2, bars_after)
    by_label = {c["label"]: c for c in checks}
    assert by_label["压力1"]["status"] == "broken_up"
    assert by_label["压力2"]["status"] == "intact"
    assert by_label["支撑1"]["status"] == "tested_held"
    assert by_label["支撑2"]["status"] == "intact"

    bars_down = pl.DataFrame([
        {"date": datetime.date(2026, 12, 1), "high": 10.9, "low": 9.2, "close": 9.5},
    ])
    checks_down = evaluate_levels_since(levels, 10.2, bars_down)
    by_label_down = {c["label"]: c for c in checks_down}
    assert by_label_down["压力1"]["status"] == "tested_rejected"
    assert by_label_down["支撑1"]["status"] == "broken_down"


def test_build_continuity_context_trading_days_legacy_and_research_notes(tmp_path):
    df = _make_df(35)
    dates = [d.isoformat() for d in df["date"].to_list()]

    # 无历史报告
    empty_ctx = build_continuity_context(df, None, data_dir=tmp_path, symbol="600000.SH")
    assert empty_ctx["has_previous"] is False
    assert empty_ctx["effective_mode"] == "full"

    # 写入用户研究笔记
    rstore = ResearchStore(tmp_path)
    thesis = rstore.save_entry("600000.SH", "thesis", {"title": "趋势观察", "statement": "关注20日均线得失"})
    rstore.save_entry(
        "600000.SH",
        "criterion",
        {"type": "decision_point", "statement": "核对放量突破", "thesis_id": thesis["id"], "status": "open"},
    )

    # 3 个交易日前的历史报告(含显式 as_of 与状态标签)
    prev_as_of = dates[-4]
    prev_close = float(df.row(-4, named=True)["close"])
    prev = {
        "id": "sar_prev",
        "symbol": "600000.SH",
        "as_of": prev_as_of,
        "close": prev_close,
        "content": "### 1. 🎯 一句话定调\n运行平稳【当前状态:震荡】",
        "levels": {"sr": [{"value": prev_close + 0.1, "label": "近端压力"}]},
    }
    ctx = build_continuity_context(df, prev, data_dir=tmp_path, symbol="600000.SH", mode="auto")
    assert ctx["has_previous"] is True
    assert ctx["bars_elapsed"] == 3
    assert ctx["effective_mode"] == "incremental"
    assert ctx["prev_state"] == "震荡"
    assert ctx["thesis_count"] == 1
    assert ctx["criteria_count"] == 1

    # 存量报告无 as_of -> 按 created_at 回退匹配交易日
    legacy = {
        "id": "sar_legacy",
        "symbol": "600000.SH",
        "created_at": f"{dates[-3]}T16:00:00",
        "close": float(df.row(-3, named=True)["close"]),
        "content": "【当前状态:企稳】",
    }
    legacy_ctx = build_continuity_context(df, legacy, mode="auto")
    assert legacy_ctx["prev_as_of"] == dates[-3]
    assert legacy_ctx["bars_elapsed"] == 2
    assert legacy_ctx["effective_mode"] == "incremental"

    # 跨度 > 10 个交易日 -> auto 切回 full
    far_prev = {"id": "sar_far", "symbol": "600000.SH", "as_of": dates[5], "close": 10.0, "content": ""}
    far_ctx = build_continuity_context(df, far_prev, mode="auto")
    assert far_ctx["bars_elapsed"] == len(dates) - 1 - 5
    assert far_ctx["effective_mode"] == "full"

    # 显式 mode="full" 依然携带连续性核验
    forced_full = build_continuity_context(df, prev, mode="full")
    assert forced_full["effective_mode"] == "full"
    assert forced_full["has_previous"] is True


@pytest.mark.asyncio
async def test_analyze_stock_stream_uses_incremental_window_and_continuity_prompt(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    df = _make_df(60)
    dates = [d.isoformat() for d in df["date"].to_list()]

    stock_reports.save_report({
        "id": "sar_anchor",
        "symbol": "600000.SH",
        "name": "测试股",
        "as_of": dates[-4],
        "close": float(df.row(-4, named=True)["close"]),
        "content": "### 1. 🎯 一句话定调\n【当前状态:震荡】",
        "summary": "旧报告摘要",
        "levels": {"sr": [{"value": float(df.row(-4, named=True)["close"]) + 0.05, "label": "压力1"}]},
        "created_at": f"{dates[-4]}T16:00:00",
    })

    captured_messages = []

    async def fake_stream(messages, **kwargs):
        captured_messages.extend(messages)
        yield "### 0. 🔄 连续性核验与增量变化\n已核验。"

    monkeypatch.setattr(ai_provider, "stream_ai_text", fake_stream)
    repo = SimpleNamespace(
        resolve_asset_type=lambda s: "stock",
        get_daily_asset=lambda asset, sym, start, end: df,
    )

    events = [json.loads(line) async for line in stock_analyzer.analyze_stock_stream(repo, tmp_path, "600000.SH")]
    meta = next(e for e in events if e["type"] == "meta")
    assert meta["analysis_mode"] == "incremental"
    assert meta["parent_report_id"] == "sar_anchor"
    assert meta["kline_bars_sent"] < 60
    assert meta["continuity"]["bars_elapsed"] == 3
    assert "连续性核验与增量变化" in captured_messages[0]["content"]
    assert "跨次分析连续性核验" in captured_messages[1]["content"]
    assert "近期K线几何事实（程序计算，唯一可信基准）" in captured_messages[1]["content"]


def test_followup_prefix_cache_invariance_and_hallucination_isolation():
    report = {
        "id": "sar_hc",
        "symbol": "600519.SH",
        "name": "测试茅台",
        "as_of": "2026-12-20",
        "close": 100.0,
        "state_tag": "企稳",
        "summary": "支撑 96.0 · 压力 105.0",
        "levels": {"sr": [{"value": 96.0, "label": "支撑1"}, {"value": 105.0, "label": "压力1"}]},
        # 故意注入一段与实际几何特征矛盾的误导散文
        "content": "### 1. 🎯 一句话定调\n当日收出超长上影线墓碑线【当前状态:企稳】\n" + ("冗余历史描述" * 200),
        "created_at": "2026-12-20T16:05:00",
    }
    anchor_k1 = compute_bar_geometry({
        "date": "2026-12-20", "open": 95.0, "high": 100.0, "low": 95.0, "close": 100.0, "ma20": 97.0,
    })

    msgs1, ru1, hash1, tok1 = stock_followup.build_followup_messages(
        report,
        None,
        "今天怎么看，现在能买吗？",
        live_snapshot_text="【最新已收盘行情快照】2026-12-21 收=101.0",
        anchor_k1=anchor_k1,
    )
    assert "合规提醒" in ru1
    assert "强实体阳线" in msgs1[2]["content"]
    assert "上影0%" in msgs1[2]["content"]
    # 绝不把超长冗余原文整段塞进 assistant 回忆
    assert len(msgs1[2]["content"]) < 700
    assert "created_at" not in msgs1[1]["content"]
    assert tok1 > 0

    thread_after_t1 = {
        "prefix_hash": hash1,
        "turns": [{"rendered_user": ru1, "question": "今天怎么看，现在能买吗？", "answer": "第一轮回答"}],
    }
    msgs2, ru2, hash2, _ = stock_followup.build_followup_messages(
        report,
        thread_after_t1,
        "压力位怎么演变？",
        live_snapshot_text="【最新已收盘行情快照】2026-12-22 收=106.0",
        anchor_k1=anchor_k1,
    )
    assert hash2 == hash1
    assert msgs2[:3] == msgs1[:3]
    # 历史第 1 轮消息逐字节稳定
    assert msgs2[3] == {"role": "user", "content": ru1}
    assert msgs2[4] == {"role": "assistant", "content": "第一轮回答"}
    assert "压力位怎么演变？" in ru2


def test_followup_and_continuity_api_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    df = _make_df(40)
    dates = [d.isoformat() for d in df["date"].to_list()]

    async def fake_stream(messages, **kwargs):
        yield "客观回应内容"

    monkeypatch.setattr(ai_provider, "stream_ai_text", fake_stream)

    app = FastAPI()
    app.include_router(stock_analysis_api.router)
    app.state.repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        resolve_asset_type=lambda s: "stock",
        get_daily_asset=lambda asset, sym, start, end: df,
    )
    client = TestClient(app)

    # 保存一份报告(自动提取 state_tag)
    save_res = client.post("/api/stock-analysis/reports", json={
        "symbol": "600000.SH",
        "name": "浦发银行",
        "content": "### 1. 🎯 一句话定调\n【当前状态:反弹】",
        "summary": "摘要",
        "close": float(df.row(-3, named=True)["close"]),
        "as_of": dates[-3],
        "levels": {"sr": [{"value": float(df.row(-3, named=True)["close"]) + 0.5, "label": "压力1"}]},
    })
    assert save_res.status_code == 200
    report = save_res.json()["report"]
    assert report["state_tag"] == "反弹"
    rid = report["id"]

    # 连续性预览
    cont = client.get("/api/stock-analysis/continuity?symbol=600000.SH")
    assert cont.status_code == 200
    assert cont.json()["bars_elapsed"] == 2
    assert cont.json()["effective_mode"] == "incremental"

    # 不存在的报告追问 -> 404
    assert client.post("/api/stock-analysis/reports/nonexistent/followups", json={"question": "测试"}).status_code == 404

    # 第 1 轮追问
    r1 = client.post(f"/api/stock-analysis/reports/{rid}/followups", json={"question": "第一轮问题"})
    assert r1.status_code == 200
    events1 = [json.loads(line) for line in r1.text.splitlines() if line.strip()]
    meta1 = next(e for e in events1 if e["type"] == "meta")
    assert meta1["prefix_cache_eligible"] is False
    assert any(e["type"] == "done" for e in events1)

    # 第 2 轮追问 -> prefix_cache_eligible=True
    r2 = client.post(f"/api/stock-analysis/reports/{rid}/followups", json={"question": "第二轮问题"})
    assert r2.status_code == 200
    events2 = [json.loads(line) for line in r2.text.splitlines() if line.strip()]
    meta2 = next(e for e in events2 if e["type"] == "meta")
    assert meta2["prefix_cache_eligible"] is True
    assert meta2["prefix_hash"] == meta1["prefix_hash"]

    # GET 追问列表不包含内部 rendered_user
    got = client.get(f"/api/stock-analysis/reports/{rid}/followups").json()
    assert len(got["turns"]) == 2
    assert "rendered_user" not in got["turns"][0]

    # DELETE 清空追问
    assert client.delete(f"/api/stock-analysis/reports/{rid}/followups").status_code == 200
    assert client.get(f"/api/stock-analysis/reports/{rid}/followups").json()["turns"] == []

    # 再次追问后删除报告 -> 级联清理追问线程
    client.post(f"/api/stock-analysis/reports/{rid}/followups", json={"question": "待清理"})
    assert len(client.get(f"/api/stock-analysis/reports/{rid}/followups").json()["turns"]) == 1
    assert client.delete(f"/api/stock-analysis/reports/{rid}").status_code == 200
    assert client.get(f"/api/stock-analysis/reports/{rid}/followups").json()["turns"] == []
    assert extract_report_state("【当前状态：震荡】") == "震荡"
