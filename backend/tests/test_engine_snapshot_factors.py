"""Tests for engine-jobs snapshot factor preparation and error messages."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import polars as pl
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tivelo_contracts.errors import ErrorCode, TiveloError

from app.api.engine_jobs import _tivelo_error_message, router
from app.tickflow.capabilities import CapabilitySet


class _FakeStore:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir


class _FakeRepo:
    def __init__(self, data_dir: Path) -> None:
        self.store = _FakeStore(data_dir)


def _client(tmp_path: Path, *, capset: CapabilitySet | None = None) -> TestClient:
    app = FastAPI()
    app.state.repo = _FakeRepo(tmp_path)
    app.state.capabilities = capset if capset is not None else CapabilitySet()
    app.include_router(router)
    return TestClient(app)


def test_tivelo_error_message_distinguishes_missing_factors() -> None:
    factor_err = TiveloError(ErrorCode.SOURCE_UNAVAILABLE, "No legacy stock factor file")
    assert "adj_factor/all.parquet" in _tivelo_error_message(factor_err)

    daily_err = TiveloError(ErrorCode.SOURCE_UNAVAILABLE, "Legacy source table is unavailable")
    assert "数据源不可用" in _tivelo_error_message(daily_err)

    corrupt_err = TiveloError(ErrorCode.ARTIFACT_CORRUPT, "bad digest")
    assert _tivelo_error_message(corrupt_err) == "引擎制品校验失败"


def test_prepare_snapshot_factors_syncs_missing_and_skips_existing(
    tmp_path: Path, monkeypatch
) -> None:
    from app.jobs import daily_pipeline
    from app.services import kline_sync, preferences

    calls: list[list[str]] = []

    def fake_sync(symbols, repo, capset, **kwargs):
        del capset, kwargs
        calls.append(list(symbols))
        out = repo.store.data_dir / "adj_factor" / "all.parquet"
        frame = pl.DataFrame(
            {
                "symbol": symbols,
                "trade_date": [date(2026, 5, 28) for _ in symbols],
                "ex_factor": [1.001 for _ in symbols],
            }
        )
        added, affected = kline_sync._merge_adj_factor_store(out, frame)
        return added, affected

    monkeypatch.setattr(kline_sync, "sync_adj_factor", fake_sync)
    monkeypatch.setattr(preferences, "get_adj_factor_provider", lambda: "public_cn")
    monkeypatch.setattr(daily_pipeline, "_refresh_single_view", lambda repo, name: None)
    monkeypatch.setattr(daily_pipeline, "_invalidate", lambda table=None: None)

    client = _client(tmp_path)

    res1 = client.post(
        "/api/engine-jobs/prepare-snapshot-factors",
        json={"symbols": ["002436.SZ", "002436.sz"]},
    )
    assert res1.status_code == 200
    assert res1.json() == {
        "synced_symbols": ["002436.SZ"],
        "added_rows": 1,
        "skipped_existing": 0,
        "missing_after_sync": [],
    }
    assert calls == [["002436.SZ"]]

    # Second call should skip syncing since 002436.SZ already exists
    res2 = client.post(
        "/api/engine-jobs/prepare-snapshot-factors",
        json={"symbols": ["002436.SZ"]},
    )
    assert res2.status_code == 200
    assert res2.json() == {
        "synced_symbols": [],
        "added_rows": 0,
        "skipped_existing": 1,
        "missing_after_sync": [],
    }
    assert len(calls) == 1


def test_prepare_snapshot_factors_fails_closed_when_unavailable_and_validates_symbols(
    tmp_path: Path, monkeypatch
) -> None:
    from app.services import preferences

    monkeypatch.setattr(preferences, "get_adj_factor_provider", lambda: "tickflow")
    client = _client(tmp_path, capset=SimpleNamespace(has=lambda cap: False))

    bad_symbol = client.post(
        "/api/engine-jobs/prepare-snapshot-factors",
        json={"symbols": ["INVALID"]},
    )
    assert bad_symbol.status_code == 422

    unavailable = client.post(
        "/api/engine-jobs/prepare-snapshot-factors",
        json={"symbols": ["002436.SZ"]},
    )
    assert unavailable.status_code == 400
    assert unavailable.json()["detail"]["code"] == "UNSUPPORTED_CAPABILITY"
