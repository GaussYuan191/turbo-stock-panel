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
