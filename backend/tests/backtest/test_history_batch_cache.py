"""Tests for 7-day persistent history batch cache & per-strategy cache fingerprinting."""
from __future__ import annotations

from datetime import date, timedelta

from app.backtest import history_batch_cache as hbc
from app.backtest.history_batch import HistoryBatchConfig
from app.services import strategy_cache


def _sample_result(start: str, end: str) -> dict:
    return {
        "run_id": "abc123",
        "config": {"start": start, "end": end, "max_positions": 5, "asset_type": "stock"},
        "as_of": end,
        "summary": {
            "total_strategies": 1,
            "succeeded": 1,
            "failed": 0,
            "skipped_minute": 0,
            "as_of": end,
            "day": {"avg_return": 0.01},
            "week": {"avg_return": 0.02},
            "month": {"avg_return": 0.03},
        },
        "items": [{"strategy_id": "boll_breakout", "status": "ok"}],
        "elapsed_ms": 12.3,
        "error": None,
    }


def test_history_cache_separates_style_and_tracks_regime_data(tmp_path):
    cfg = HistoryBatchConfig(start=date(2026, 1, 1), end=date(2026, 12, 1))
    original = hbc.history_batch_config_hash(cfg)
    cfg.match_regime_label = True
    assert hbc.history_batch_config_hash(cfg) != original
    missing = hbc.history_data_signature(tmp_path, "stock")
    folder = tmp_path / "regime_history"
    folder.mkdir()
    (folder / "part.parquet").write_bytes(b"new")
    assert hbc.history_data_signature(tmp_path, "stock") != missing


def test_history_batch_cache_round_trip_and_invalidation(tmp_path):
    cfg = HistoryBatchConfig(start=date(2026, 12, 16), end=date(2026, 12, 23))
    cfg_hash = hbc.history_batch_config_hash(cfg)
    key, cached_at = hbc.write_cache(
        tmp_path,
        cache_date="2026-12-23",
        config_hash=cfg_hash,
        strategy_fingerprint="fp_v1",
        data_signature="date=2026-12-22:1:2",
        result=_sample_result("2026-12-16", "2026-12-23"),
        today=date(2026, 12, 23),
    )
    assert key == f"2026-12-23_{cfg_hash}"
    assert cached_at > 0

    hit = hbc.read_cache(
        tmp_path,
        cache_date="2026-12-23",
        config_hash=cfg_hash,
        strategy_fingerprint="fp_v1",
        data_signature="date=2026-12-22:1:2",
    )
    assert hit is not None
    assert hit["cached"] is True
    assert hit["cache_key"] == key

    # Strategy fingerprint mismatch -> miss
    assert hbc.read_cache(
        tmp_path,
        cache_date="2026-12-23",
        config_hash=cfg_hash,
        strategy_fingerprint="fp_v2",
        data_signature="date=2026-12-22:1:2",
    ) is None

    # Data signature mismatch -> miss
    assert hbc.read_cache(
        tmp_path,
        cache_date="2026-12-23",
        config_hash=cfg_hash,
        strategy_fingerprint="fp_v1",
        data_signature="date=2026-12-23:9:9",
    ) is None


def test_history_batch_cache_retains_7_days_and_prunes_older(tmp_path):
    today = date(2026, 12, 23)
    cfg = HistoryBatchConfig(start=date(2026, 12, 1), end=date(2026, 12, 23))
    cfg_hash = hbc.history_batch_config_hash(cfg)

    for delta in (0, 3, 7, 10):
        day = (today - timedelta(days=delta)).isoformat()
        hbc.write_cache(
            tmp_path,
            cache_date=day,
            config_hash=cfg_hash,
            strategy_fingerprint="fp_v1",
            data_signature="sig",
            result=_sample_result("2026-12-01", day),
            today=today,
        )

    listed = hbc.list_recent_caches(tmp_path, days=7, today=today)
    dates = {item["cache_date"] for item in listed}
    assert "2026-12-23" in dates
    assert "2026-12-20" in dates
    assert "2026-12-16" in dates
    assert "2026-12-13" not in dates


def test_load_cache_by_key_rejects_traversal(tmp_path):
    assert hbc.load_cache_by_key(tmp_path, "../secret") is None
    assert hbc.load_cache_by_key(tmp_path, "2026-12-23_not-hex") is None
    assert hbc.load_cache_by_key(tmp_path, "2026-12-23_0123456789ab") is None


def test_history_batch_cache_delete_and_enriched_meta(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import backtest as backtest_api
    from app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    cfg = HistoryBatchConfig(
        strategy_ids=["boll_breakout", "trend_breakout"],
        start=date(2026, 12, 1),
        end=date(2026, 12, 23),
    )
    cfg_hash = hbc.history_batch_config_hash(cfg)
    result = _sample_result("2026-12-01", "2026-12-23")
    result["config"]["strategy_ids"] = ["boll_breakout", "trend_breakout"]
    result["items"] = [
        {"strategy_id": "boll_breakout", "strategy_name": "布林突破", "status": "ok", "stats": {"total_return": 0.12}},
        {"strategy_id": "trend_breakout", "strategy_name": "趋势突破", "status": "ok", "stats": {"total_return": 0.08}},
    ]
    key, _ = hbc.write_cache(
        tmp_path,
        cache_date="2026-12-23",
        config_hash=cfg_hash,
        strategy_fingerprint="fp_v1",
        data_signature="sig",
        result=result,
        today=date(2026, 12, 23),
    )
    listed = hbc.list_recent_caches(tmp_path, days=7, today=date(2026, 12, 23))
    assert len(listed) == 1
    assert listed[0]["total_return_avg"] == 0.1
    assert listed[0]["strategy_names"] == ["布林突破", "趋势突破"]

    # Invalid / missing delete returns False
    assert hbc.delete_cache_by_key(tmp_path, "../secret") is False
    assert hbc.delete_cache_by_key(tmp_path, "2026-12-23_000000000000") is False

    app = FastAPI()
    app.include_router(backtest_api.router)
    client = TestClient(app)
    assert client.delete("/api/backtest/history-batch/caches/2026-12-23_000000000000").status_code == 404
    resp = client.delete(f"/api/backtest/history-batch/caches/{key}")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "cache_key": key}
    assert hbc.list_recent_caches(tmp_path, days=7, today=date(2026, 12, 23)) == []
    assert hbc.load_cache_by_key(tmp_path, key) is None
    assert client.delete(f"/api/backtest/history-batch/caches/{key}").status_code == 404


def test_strategy_cache_per_strategy_fingerprint_filter(tmp_path):
    strategy_cache.write_cache(
        tmp_path,
        "2026-12-22",
        {
            "s_keep": {"total": 1, "as_of": "2026-12-22", "rows": [{"symbol": "000001.SZ"}]},
            "s_edit": {"total": 1, "as_of": "2026-12-22", "rows": [{"symbol": "000002.SZ"}]},
        },
        strategy_fingerprints={"s_keep": "fp1", "s_edit": "fp2"},
    )
    cached = strategy_cache.read_cache(tmp_path)
    filtered = strategy_cache.filter_fresh_results(
        cached,
        {"s_keep": "fp1", "s_edit": "fp2_changed"},
    )
    assert filtered is not None
    assert set(filtered["results"].keys()) == {"s_keep"}
    # Original cached dict must not be mutated
    assert set(cached["results"].keys()) == {"s_keep", "s_edit"}


def test_research_protocol_is_part_of_cache_identity(monkeypatch):
    from types import SimpleNamespace
    from app.backtest import history_batch_cache
    cfg = SimpleNamespace(strategy_ids=["vq_small_cap_rotation"])
    old = history_batch_cache.history_batch_config_hash(cfg)
    monkeypatch.setattr(history_batch_cache, "_HISTORY_BATCH_PROTOCOL", "next")
    assert history_batch_cache.history_batch_config_hash(cfg) != old


def _write_enriched_day(data_dir, asset_type: str, day: date, close: float) -> None:
    import polars as pl

    from app.enriched_generation import EnrichedPublication

    subdir = "kline_daily_enriched" if asset_type == "stock" else "kline_etf_enriched"
    out = data_dir / subdir / f"date={day.isoformat()}" / "part.parquet"
    pub = EnrichedPublication(data_dir, asset_type=asset_type, recover=True)
    df = pl.DataFrame({
        "symbol": ["000001.SZ"],
        "date": [day],
        "open": [close],
        "high": [close],
        "low": [close],
        "close": [close],
        "volume": [1000.0],
    })
    pub.write_parquet(df, out)
    pub.commit()


def test_history_cache_invalidates_on_earlier_partition_revision(tmp_path):
    """P1 回归: 仅修订区间内较早分区 (21 日) 而最新分区 (22 日) 不变时, 股票与 ETF 均须失效。"""
    import pytest

    d1, d2 = date(2026, 12, 21), date(2026, 12, 22)
    for asset_type in ("stock", "etf"):
        _write_enriched_day(tmp_path, asset_type, d1, 10.0)
        _write_enriched_day(tmp_path, asset_type, d2, 11.0)
        cfg = HistoryBatchConfig(start=d1, end=d2, asset_type=asset_type)
        cfg_hash = hbc.history_batch_config_hash(cfg)

        sig_v1 = hbc.resolve_cache_data_signature(tmp_path, asset_type, end=d2)
        assert sig_v1 is not None
        hbc.write_cache(
            tmp_path,
            cache_date="2026-12-22",
            config_hash=cfg_hash,
            strategy_fingerprint="fp_v1",
            data_signature=sig_v1,
            daily_data_revisions={asset_type: "rev_v1"},
            result=_sample_result(d1.isoformat(), d2.isoformat()),
            today=d2,
        )
        # 无变化命中并保留原修订号
        hit = hbc.read_cache(
            tmp_path,
            cache_date="2026-12-22",
            config_hash=cfg_hash,
            strategy_fingerprint="fp_v1",
            data_signature=sig_v1,
        )
        assert hit is not None
        assert hit["daily_data_revisions"] == {asset_type: "rev_v1"}

        # 仅修订 21 日 -> 签名变更、旧缓存未命中
        _write_enriched_day(tmp_path, asset_type, d1, 12.0)
        sig_v2 = hbc.resolve_cache_data_signature(tmp_path, asset_type, end=d2)
        assert sig_v2 is not None and sig_v2 != sig_v1
        assert hbc.read_cache(
            tmp_path,
            cache_date="2026-12-22",
            config_hash=cfg_hash,
            strategy_fingerprint="fp_v1",
            data_signature=sig_v2,
        ) is None

        # 再修订 22 日 -> 签名继续变化
        _write_enriched_day(tmp_path, asset_type, d2, 12.0)
        sig_v3 = hbc.resolve_cache_data_signature(tmp_path, asset_type, end=d2)
        assert sig_v3 is not None and sig_v3 != sig_v2

    # 不可用 / 未完成发布 fail-closed 禁止缓存复用
    pub = pytest.importorskip("app.enriched_generation").EnrichedPublication(tmp_path, asset_type="stock", recover=True)
    pub.begin()
    try:
        assert hbc.resolve_cache_data_signature(tmp_path, "stock", end=d2) is None
    finally:
        pub.abandon()


def test_history_batch_sync_and_sse_reject_midrun_revision_without_caching(tmp_path, monkeypatch):
    """运行期间修订较早分区: 同步返回 409、SSE 报错, 且均不写入脏缓存。"""
    import asyncio
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import backtest as backtest_api
    from app.config import settings
    from app.services import heavy_job_limiter, strategy_fingerprint

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "backtest_range_guard", False)
    monkeypatch.setattr(backtest_api, "cn_today", lambda: date(2026, 12, 22))
    monkeypatch.setattr(strategy_fingerprint, "global_strategy_fingerprint", lambda *a, **k: "fp_1")
    monkeypatch.setattr(backtest_api, "admit_request", lambda *a, **k: None)

    d1, d2 = date(2026, 12, 21), date(2026, 12, 22)
    _write_enriched_day(tmp_path, "stock", d1, 10.0)
    _write_enriched_day(tmp_path, "stock", d2, 11.0)

    written: list[dict] = []
    orig_write = hbc.write_cache

    def _spy_write(*args, **kwargs):
        written.append(kwargs)
        return orig_write(*args, **kwargs)

    def _fake_worker_mutating(*args, **kwargs):
        _write_enriched_day(tmp_path, "stock", d1, 12.0)
        return _sample_result(d1.isoformat(), d2.isoformat())

    from app.backtest import worker as bt_worker

    monkeypatch.setattr(hbc, "write_cache", _spy_write)
    monkeypatch.setattr(bt_worker, "make_worker_task", lambda *a, **k: object())
    monkeypatch.setattr(bt_worker, "run_worker_task", _fake_worker_mutating)

    class _NoopSlot:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(heavy_job_limiter.shared_heavy_job_limiter, "slot", lambda *a, **k: _NoopSlot())

    app = FastAPI()
    app.include_router(backtest_api.router)
    app.state.strategy_engine = SimpleNamespace(definition_revision=1)
    client = TestClient(app)

    # 1. 同步入口运行中修订 21 日 -> 409 且不写缓存
    resp = client.post("/api/backtest/history-batch/run", json={
        "start": d1.isoformat(), "end": d2.isoformat(), "asset_type": "stock",
    })
    assert resp.status_code == 409
    assert written == []

    # 2. SSE 入口运行中修订 21 日 -> event: error 且不写缓存
    async def _collect_sse():
        fake_req = SimpleNamespace(
            app=app,
            is_disconnected=lambda: asyncio.sleep(0, result=False),
            cookies={},
            headers={},
            query_params={},
            state=SimpleNamespace(),
            client=None,
            url=SimpleNamespace(path="/api/backtest/history-batch/stream"),
        )
        stream = await backtest_api.history_batch_stream(
            fake_req,
            start=d1.isoformat(),
            end=d2.isoformat(),
            asset_type="stock",
            request_id="req_midrun_test",
        )
        chunks = []
        async for chunk in stream.body_iterator:
            chunks.append(chunk if isinstance(chunk, str) else chunk.decode("utf-8"))
        return "".join(chunks)

    body = asyncio.run(_collect_sse())
    assert "event: error" in body
    assert "日K数据已修正" in body
    assert written == []
