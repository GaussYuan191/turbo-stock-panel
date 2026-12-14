"""多时段 AI 大盘复盘测试: 快讯获取/降级/筛选、上下文装配、量能折算、多时段调度与报告兼容。"""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.market_time import CN_TZ
from app.services import (
    market_news,
    market_recap,
    market_recap_context,
    market_recap_reports,
    preferences,
)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    pref_path = tmp_path / "preferences.json"
    monkeypatch.setattr(preferences, "_path", lambda: pref_path)
    preferences._invalidate_cache()
    market_news.reset_cache()
    market_recap_context.reset_global_cache()
    market_recap_context.reset_basis_cache()
    yield tmp_path
    preferences._invalidate_cache()
    market_news.reset_cache()
    market_recap_context.reset_global_cache()
    market_recap_context.reset_basis_cache()


# ---------------------------------------------------------------- 1. 实时快讯获取与切换
def test_fetch_latest_news_fallback_to_sina_and_cache(monkeypatch):
    calls = {"em": 0, "sina": 0}

    def _fail_em():
        calls["em"] += 1
        raise RuntimeError("eastmoney down")

    def _ok_sina():
        calls["sina"] += 1
        return [
            {
                "id": "s1",
                "title": "芯片产业链午间突发利好",
                "summary": "国产算力芯片出货加速",
                "published_at": "2026-12-06 12:15:00",
                "published_date": "2026-12-06",
                "source": "新浪财经快讯",
                "important": True,
                "stocks": ["688981"],
            }
        ]

    monkeypatch.setattr(market_news, "_fetch_eastmoney_flash", _fail_em)
    monkeypatch.setattr(market_news, "_fetch_sina_flash", _ok_sina)

    res1 = market_news.fetch_latest_news()
    assert res1["source"] == "新浪财经快讯"
    assert len(res1["items"]) == 1
    assert calls == {"em": 1, "sina": 1}

    # 60s TTL 命中缓存, 不重复发起请求
    res2 = market_news.fetch_latest_news()
    assert len(res2["items"]) == 1
    assert calls == {"em": 1, "sina": 1}


def test_fetch_latest_news_returns_empty_when_all_fail(monkeypatch):
    monkeypatch.setattr(market_news, "_fetch_eastmoney_flash", lambda: (_ for _ in ()).throw(RuntimeError("em err")))
    monkeypatch.setattr(market_news, "_fetch_sina_flash", lambda: (_ for _ in ()).throw(RuntimeError("sina err")))

    res = market_news.fetch_latest_news(refresh=True)
    assert res["items"] == []
    assert res["source"] is None
    assert "em err" in (res["error"] or "")
    assert "sina err" in (res["error"] or "")


def test_select_news_for_slot_zero_lookahead_and_watchlist(monkeypatch):
    monkeypatch.setattr(market_news, "cn_today", lambda: date(2026, 12, 4))
    items = [
        {
            "id": "future",
            "title": "12月5日消息(不应泄露到12月3日)",
            "summary": "未来消息",
            "published_at": "2026-12-05 10:00:00",
            "published_date": "2026-12-05",
            "source": "东方财富快讯",
            "important": True,
            "stocks": [],
        },
        {
            "id": "hist_wl",
            "title": "300750 宁德时代签下海外大单",
            "summary": "涉及 300750",
            "published_at": "2026-12-03 12:10:00",
            "published_date": "2026-12-03",
            "source": "东方财富快讯",
            "important": False,
            "stocks": ["300750"],
        },
        {
            "id": "hist_plain",
            "title": "常规宏观简讯",
            "summary": "一般内容",
            "published_at": "2026-12-03 08:30:00",
            "published_date": "2026-12-03",
            "source": "东方财富快讯",
            "important": False,
            "stocks": [],
        },
    ]

    hist_picked = market_news.select_news_for_slot(
        items,
        slot="midday",
        as_of=date(2026, 12, 3),
        watchlist_symbols={"300750.SZ"},
        limit=10,
    )
    ids = [it["id"] for it in hist_picked]
    assert "future" not in ids
    assert ids[0] == "hist_wl"
    assert hist_picked[0]["watchlist_hit"] is True


# ---------------------------------------------------------------- 2. 推荐时段 & 量能折算 & 外围历史隔离
def test_recommend_slot_boundaries():
    d = date(2026, 12, 4)  # 周五
    assert market_recap_context.recommend_slot(datetime(2026, 12, 4, 9, 26, tzinfo=CN_TZ)) == "pre_open"
    assert market_recap_context.recommend_slot(datetime(2026, 12, 4, 10, 0, tzinfo=CN_TZ)) == "morning"
    assert market_recap_context.recommend_slot(datetime(2026, 12, 4, 12, 55, tzinfo=CN_TZ)) == "midday"
    assert market_recap_context.recommend_slot(datetime(2026, 12, 4, 14, 30, tzinfo=CN_TZ)) == "late_session"
    assert market_recap_context.recommend_slot(datetime(2026, 12, 4, 16, 0, tzinfo=CN_TZ)) == "post_close"
    # 周末默认推荐盘后总复盘
    assert market_recap_context.recommend_slot(datetime(2026, 12, 6, 10, 0, tzinfo=CN_TZ)) == "post_close"
    assert d.weekday() == 4


def test_intraday_volume_projection_and_pre_open_note():
    now_midday = datetime(2026, 12, 4, 12, 55, tzinfo=CN_TZ)
    res_midday = market_recap_context.compute_intraday_volume_context(
        9_000e8, "midday", as_of=None, now=now_midday,
    )
    assert res_midday["is_intraday"] is True
    assert res_midday["elapsed_minutes"] == 120
    assert res_midday["progress_pct"] == pytest.approx(60.0)
    assert res_midday["projected_yi"] == pytest.approx(15000.0)

    now_pre = datetime(2026, 12, 4, 9, 26, tzinfo=CN_TZ)
    res_pre = market_recap_context.compute_intraday_volume_context(
        15_000e8, "pre_open", as_of=None, now=now_pre,
    )
    assert res_pre["projected_yi"] is None
    assert "集合竞价" in res_pre["session_note"]


def test_historical_global_markets_does_not_leak_live_quotes(monkeypatch):
    called = {"n": 0}

    def _boom(*a, **k):
        called["n"] += 1
        return []

    monkeypatch.setattr("app.custom.market_context.sources.global_quotes", _boom)
    res = market_recap_context.fetch_global_markets(as_of=date(2020, 1, 2))
    assert res["historical"] is True
    assert res["items"] == []
    assert called["n"] == 0


# ---------------------------------------------------------------- 3. 自选股单位换算与前序脉络
def test_watchlist_context_converts_decimal_change_pct(monkeypatch):
    monkeypatch.setattr(
        "app.services.watchlist.read_quote_selection",
        lambda gid: ([{"id": "g1", "name": "核心池"}], gid, ["600519.SH"]),
    )
    monkeypatch.setattr(
        "app.services.market_recap_context.read_symbol_quotes",
        lambda repo, qs, syms, freshness: [
            {
                "symbol": "600519.SH",
                "name": "贵州茅台",
                "asset_type": "stock",
                "price": 1520.0,
                "change_pct": 0.0366,  # 原始小数制 3.66%
            }
        ],
    )
    fake_repo = SimpleNamespace(
        get_index_symbol_set=lambda: set(),
        get_enriched_latest=lambda **kw: (pl.DataFrame(), None),
    )
    ctx = market_recap_context.build_watchlist_context(
        fake_repo,
        None,
        watchlist_group_id="g1",
        news_items=[{"title": "600519 贵州茅台业绩预告", "stocks": ["600519"]}],
    )
    assert ctx["total"] == 1
    assert ctx["up"] == 1
    assert ctx["news_hits"] == 1
    assert ctx["avg_change_pct"] == pytest.approx(3.66)
    assert ctx["items"][0]["change_pct"] == pytest.approx(3.66)


def test_prior_chain_collects_prev_post_close_and_same_day_earlier():
    sample_reports = [
        {
            "id": "r_prev",
            "as_of": "2026-12-03",
            "slot": "post_close",
            "summary": "上+0.50% | 情绪60(偏暖)",
            "content": "### 1. 定调\n昨日放量修复。\n### 6. 观察要点\n关注科技延续性。",
            "created_at": "2026-12-03T16:00:00",
        },
        {
            "id": "r_pre",
            "as_of": "2026-12-04",
            "slot": "pre_open",
            "summary": "盘前映射偏暖",
            "content": "### 1. 盘前\n美股纳指上涨，盘前情绪偏暖。",
            "created_at": "2026-12-04T09:26:00",
        },
        {
            "id": "r_late",
            "as_of": "2026-12-04",
            "slot": "late_session",
            "summary": "尾盘确认",
            "content": "不应被 midday 引用",
            "created_at": "2026-12-04T14:30:00",
        },
    ]
    pre_chain = market_recap_context.build_prior_chain("2026-12-04", "pre_open", sample_reports)
    assert [c["slot"] for c in pre_chain] == ["post_close"]

    mid_chain = market_recap_context.build_prior_chain("2026-12-04", "midday", sample_reports)
    assert [c["slot"] for c in mid_chain] == ["pre_open"]


# ---------------------------------------------------------------- 4. 流式复盘与 API 契约
async def test_recap_stream_includes_global_news_watchlist_and_slot_meta(monkeypatch, tmp_path):
    overview = {
        "as_of": "2026-12-04",
        "indices": [{"symbol": "000001.SH", "name": "上证指数", "last_price": 3400.0, "change_pct": 1.15}],
        "emotion": {"score": 68, "label": "偏暖"},
        "breadth": {"up": 3200, "down": 1500, "flat": 100, "up_pct": 66.7},
        "amount": {"total": 1.2e12},
        "limit": {"limit_up": 72, "broken": 14, "limit_down": 3, "seal_rate": 83.7, "sealed_ready": False, "max_boards": 5},
        "trend": {"above_ma5_pct": 65, "above_ma20_pct": 58, "above_ma60_pct": 51},
        "activity": {"avg_turnover": 2.4, "vol_ratio": 1.18},
    }
    monkeypatch.setattr(market_recap, "build_market_overview", lambda *a, **k: overview)
    monkeypatch.setattr("app.services.dragon_tiger.build_recap_context", lambda data_dir: "")
    monkeypatch.setattr("app.services.auction_benchmark.build_recap_context", lambda data_dir: "")

    fake_bundle = {
        "slot": "midday",
        "slot_meta": market_recap_context.get_slot_meta("midday"),
        "global": {
            "items": [{"code": "hkHSTECH", "name": "恒生科技", "market": "港股", "value": 4500.0, "change": 1.65, "time": "12:50"}],
        },
        "news": {
            "items": [{"id": "n1", "title": "午间重大产业政策落地", "summary": "支持高端算力", "source": "东方财富快讯", "published_at": "2026-12-04 12:15:00", "important": True, "watchlist_hit": True}],
        },
        "watchlist": {
            "group_id": None,
            "group_name": "核心观察",
            "total": 1,
            "up": 1,
            "down": 0,
            "flat": 0,
            "avg_change_pct": 4.2,
            "news_hits": 1,
            "items": [{"symbol": "300750.SZ", "name": "宁德时代", "price": 260.0, "change_pct": 4.2, "turnover_rate": 2.1, "news_title": "午间重大产业政策落地"}],
        },
        "intraday_volume": {
            "is_intraday": True,
            "elapsed_minutes": 120,
            "cumulative_yi": 12000.0,
            "projected_yi": 20000.0,
            "progress_pct": 60.0,
            "session_note": "当前为盘中第 120/240 分钟",
        },
        "prior_chain": [{"as_of": "2026-12-04", "slot": "morning", "slot_label": "早盘定调", "summary": "早盘偏强", "excerpt": "半小时放量承接"}],
    }

    captured: list[list[dict]] = []

    async def _fake_stream(messages, **kwargs):
        captured.append(messages)
        yield "午盘复盘结论"

    monkeypatch.setattr("app.services.ai_provider.stream_ai_text", _fake_stream)
    repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))

    events = [
        json.loads(raw)
        async for raw in market_recap.recap_market_stream(
            repo, slot="midday", context_bundle=fake_bundle,
        )
    ]
    meta_evt = events[0]
    assert meta_evt["type"] == "meta"
    assert meta_evt["seal_quality"] == "uncorrected"
    assert "未修正" in meta_evt["summary"]
    assert meta_evt["slot"] == "midday"
    assert meta_evt["slot_label"] == "午盘前瞻"
    assert meta_evt["global_count"] == 1
    assert meta_evt["news_count"] == 1
    assert meta_evt["watchlist_count"] == 1
    assert events[-1]["type"] == "done"

    sys_msg = captured[0][0]["content"]
    user_msg = captured[0][1]["content"]
    assert "封板数据未修正" in user_msg
    assert "12:55" in sys_msg
    assert "恒生科技" in user_msg
    assert "午间重大产业政策落地" in user_msg
    assert "宁德时代(300750.SZ)" in user_msg
    assert "折算全天预估成交额约 20000 亿元" in user_msg
    assert "早盘定调" in user_msg


def test_api_context_and_reports_slot_compatibility(monkeypatch, tmp_path):
    from app.api.market_recap import router

    reports_file = tmp_path / "ai_market_recaps.json"
    monkeypatch.setattr(market_recap_reports._store, "_path", lambda: reports_file)

    # 写入一条无 slot 的历史旧数据, 验证读取兼容默认为 post_close
    reports_file.write_text(
        json.dumps([{"id": "mkr_old", "as_of": "2026-12-01", "content": "旧复盘", "created_at": "2026-12-01T16:00:00"}]),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "app.api.market_recap.build_recap_context_bundle",
        lambda *a, **kw: {
            "as_of": "2026-12-04",
            "slot": kw.get("slot") or "midday",
            "slot_meta": market_recap_context.get_slot_meta(kw.get("slot") or "midday"),
            "recommended_slot": "midday",
            "slots": list(market_recap_context.REVIEW_SLOTS),
            "global": {"items": [], "fetched_at": "2026-12-04T12:55:00"},
            "news": {"items": [], "total_fetched": 0},
            "watchlist": {"groups": [], "group_id": None, "group_name": "全部自选", "total": 0, "up": 0, "down": 0, "flat": 0, "avg_change_pct": None, "items": [], "news_hits": 0},
            "prior_chain": [],
            "generated_at": "2026-12-04T12:55:00",
        },
    )

    app = FastAPI()
    app.include_router(router)
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    app.state.quote_service = None
    client = TestClient(app)

    ctx_resp = client.get("/api/market-recap/context?slot=midday")
    assert ctx_resp.status_code == 200
    assert ctx_resp.json()["slot"] == "midday"

    bad_ctx = client.get("/api/market-recap/context?slot=invalid_slot")
    assert bad_ctx.status_code == 400

    list_resp = client.get("/api/market-recap/reports")
    assert list_resp.status_code == 200
    assert list_resp.json()["reports"][0]["slot"] == "post_close"
    assert "seal_quality" not in list_resp.json()["reports"][0]
    monkeypatch.setattr("app.services.preferences.get_review_push_mode", lambda: "manual")
    payload = {"as_of": "2026-12-04", "content": "复盘", "seal_quality": "corrected"}
    assert client.post("/api/market-recap/reports", json=payload).status_code == 200
    assert client.get("/api/market-recap/reports").json()["reports"][0]["seal_quality"] == "corrected"
    payload["seal_quality"] = "invalid"
    assert client.post("/api/market-recap/reports", json=payload).status_code == 422


def test_seal_quality_missing_and_zero():
    missing = market_recap._build_breadth_block({"limit": {"sealed_ready": True}})
    assert "封板率 —" in missing and "封板数据不全" in missing
    zero = market_recap._build_breadth_block({"limit": {
        "sealed_ready": True, "limit_up": 0, "broken": 1, "limit_down": 0, "seal_rate": 0,
    }})
    assert "封板率 0%" in zero and "封板数据已修正" in zero


# ---------------------------------------------------------------- 5. 多时段调度偏好 & 节假日跳过
def test_preferences_slots_migration_and_scheduler_sync(monkeypatch):
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    from app.api.settings import router as settings_router
    from app.jobs import daily_pipeline

    # 旧配置曾打开 15:40, 首次读取多时段应自动迁移到 post_close
    preferences.set_review_schedule(True, 15, 40)
    slots = preferences.get_review_slots_schedule()
    assert len(slots) == 5
    by_id = {s["slot"]: s for s in slots}
    assert by_id["post_close"]["enabled"] is True
    assert by_id["post_close"]["hour"] == 15
    assert by_id["pre_open"]["enabled"] is False

    # 保存 09:26 + 12:55 两段定时并同步调度器
    monkeypatch.setattr("app.secrets_store.get_ai_key", lambda: "sk-test")

    class _FakeScheduler(AsyncIOScheduler):
        pass

    async def _exercise():
        scheduler = _FakeScheduler(timezone="Asia/Shanghai")
        app = FastAPI()
        app.include_router(settings_router)
        app.state.scheduler = scheduler
        app.state.repo = SimpleNamespace()
        client = TestClient(app)

        resp = client.put(
            "/api/settings/preferences/review-slots-schedule",
            json={
                "slots": [
                    {"slot": "pre_open", "enabled": True, "hour": 9, "minute": 26},
                    {"slot": "midday", "enabled": True, "hour": 12, "minute": 55},
                    {"slot": "post_close", "enabled": False, "hour": 16, "minute": 0},
                ],
                "watchlist_group_id": "g_tech",
                "update_watchlist_group": True,
            },
        )
        assert resp.status_code == 200
        job_ids = sorted(job.id for job in scheduler.get_jobs())
        assert job_ids == ["scheduled_review_midday", "scheduled_review_pre_open"]
        assert preferences.get_review_watchlist_group_id() == "g_tech"

        # 节假日跳过测试
        called = {"stream": 0}
        monkeypatch.setattr("app.services.trading_day.is_trading_day", lambda: False)

        async def _never_stream(*a, **k):
            called["stream"] += 1
            return "正文", {"as_of": "2026-12-04"}

        monkeypatch.setattr(daily_pipeline, "_stream_review_with_retry", _never_stream)
        await daily_pipeline._run_scheduled_review(None, slot="midday", check_trading_day=True)
        assert called["stream"] == 0

    asyncio.run(_exercise())


# ---------------------------------------------------------------- 6. 宏观/量价/盘面结构/基差提示词与期指基差获取
def test_prompts_cover_macro_volume_structure_and_basis():
    for slot_id in ("pre_open", "morning", "midday", "late_session", "post_close"):
        prompt = market_recap.effective_system_prompt(slot_id)
        for keyword in ("宏观", "量价", "盘面结构", "基差"):
            assert keyword in prompt, f"{slot_id} prompt missing {keyword}"

    user_msg = market_recap._build_user_prompt(
        overview={
            "as_of": "2026-12-06",
            "indices": [{"name": "上证指数", "last_price": 3420.0, "change_pct": 0.85}],
            "breadth": {"up": 3200, "down": 1800, "flat": 150, "up_pct": 62.1, "median_pct": 0.48, "avg_pct": 0.65, "strong_up": 410, "strong_down": 85},
            "amount": {"total": 1.65e12},
            "limit": {"limit_up": 72, "broken": 18, "limit_down": 4, "seal_rate": 80, "max_boards": 5},
            "trend": {"above_ma5_pct": 66, "above_ma20_pct": 54, "above_ma60_pct": 48, "new_high": 120, "new_low": 35},
            "activity": {"avg_turnover": 2.35, "high_turnover": 820, "vol_ratio": 1.18, "high_vol_ratio": 22.4},
            "boards": [{"board": "创业板", "avg_pct": 1.45}],
            "emotion": {"score": 68, "label": "偏暖"},
        },
        news=[],
        focus="",
        slot="post_close",
        context_bundle={
            "global": {"items": []},
            "news": {"items": []},
            "futures_basis": {
                "items": [
                    {
                        "code": "IF",
                        "spot_name": "沪深300",
                        "futures_price": 3950.2,
                        "spot_price": 3962.5,
                        "basis": -12.3,
                        "basis_pct": -0.31,
                        "state": "贴水",
                    }
                ]
            },
        },
    )
    assert "股指期货基差 (IF/IH/IC/IM)" in user_msg
    assert "基差 -12.30 点 (-0.310%, 贴水)" in user_msg
    assert "中位数 +0.48%" in user_msg
    assert "分板块盘面结构: 创业板(+1.45%)" in user_msg

    # 历史日期严格零前瞻: 不返回实时基差
    hist = market_recap_context.fetch_futures_basis(as_of=date(2020, 1, 2))
    assert hist["historical"] is True
    assert hist["items"] == []
    assert "暂缺" in market_recap_context.format_futures_basis_block(hist)


def test_fetch_futures_basis_parses_sina_payload(monkeypatch):
    import httpx

    monkeypatch.setattr(market_recap_context, "cn_now", lambda: datetime(2026, 12, 6, 14, 0, tzinfo=CN_TZ))

    raw = (
        'var hq_str_nf_IF0="沪深300,3950,3955,3940.0,3960,3930,0,0,3942";\n'
        'var hq_str_sh000300="沪深300,3950,3952,3955.0,3965,3940";\n'
    ).encode("gb18030")

    class _FakeResp:
        content = raw

        def raise_for_status(self):
            return None

    monkeypatch.setattr(httpx, "get", lambda *a, **k: _FakeResp())
    res = market_recap_context.fetch_futures_basis(refresh=True)
    assert len(res["items"]) == 1
    if_item = res["items"][0]
    assert if_item["code"] == "IF"
    assert if_item["basis"] == -15.0
    assert if_item["state"] == "贴水"
