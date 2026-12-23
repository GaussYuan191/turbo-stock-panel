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
