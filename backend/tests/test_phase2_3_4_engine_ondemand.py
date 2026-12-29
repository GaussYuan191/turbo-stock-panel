"""Phase 2/3/4 regression tests: concurrent engine, on-demand requirements, single-flight publish, data_state."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import backtest as backtest_api
from app.market_time import CN_TZ
from app.plugins.public_cn.provider import PublicChinaProvider, _AdaptiveConcurrency
from app.services import (
    data_publish,
    data_requirements,
    instrument_sync,
    market_overview_builder,
    page_data,
    quote_service,
)


def test_adaptive_concurrency_scales_up_and_halves_on_error():
    aimd = _AdaptiveConcurrency(max_workers=6, min_workers=2)
    assert aimd.current_workers == 4
    for _ in range(20):
        aimd.record_success("ifzq.gtimg.cn", 12.0)
    assert aimd.current_workers == 6
    delay = aimd.record_error("ifzq.gtimg.cn", 50.0, rate_limited=True)
    assert aimd.current_workers == 3
    assert 0.2 <= delay <= 0.5
    snap = aimd.snapshot()
    assert snap["domains"]["ifzq.gtimg.cn"]["requests"] == 21
    assert snap["domains"]["ifzq.gtimg.cn"]["errors"] == 1


def test_kline_circuit_breaker_isolated_from_push2_and_finance(monkeypatch):
    provider = PublicChinaProvider()
    calls = []

    def _down(*_a, **_k):
        calls.append(1)
        raise backtest_api.HTTPException if False else RuntimeError  # pragma: no cover

    from app.data_providers.base import ProviderRequestError

    def _fail(*_a, **_k):
        calls.append(1)
        raise ProviderRequestError("down")

    monkeypatch.setattr(provider, "_get", _fail)
    for _ in range(3):
        with pytest.raises(ProviderRequestError):
            provider._eastmoney("https://push2his.eastmoney.com/test", {}, channel="kline")

    stats = provider.network_stats()
    assert stats["breakers"]["push2his_open"] is True
    assert stats["breakers"]["push2_open"] is False
    assert stats["breakers"]["datacenter_open"] is False


def test_concurrent_iter_bars_preserves_symbol_order(monkeypatch):
    provider = PublicChinaProvider()

    def _fake_bars(sym, period, start, end):
        time.sleep(0.01 if sym == "600000.SH" else 0.002)
        return [{"symbol": sym, "date": date(2026, 12, 29), "open": 10.0, "high": 10.5, "low": 9.8, "close": 10.2, "volume": 100.0, "amount": 1000.0}]

    monkeypatch.setattr(provider, "_bars", _fake_bars)
    seen_progress = []
    frames = list(
        provider._iter_bars(
            ["600000.SH", "600519.SH", "000001.SZ"],
            101,
            datetime(2026, 12, 1),
            datetime(2026, 12, 29),
            lambda cur, tot: seen_progress.append((cur, tot)),
        )
    )
    assert len(frames) == 1
    assert frames[0]["symbol"].to_list() == ["600000.SH", "600519.SH", "000001.SZ"]
    assert seen_progress[-1] == (3, 3)


def test_concurrent_etf_adj_factors_preserves_order(monkeypatch):
    provider = PublicChinaProvider()
    monkeypatch.setattr(provider, "_fetch_factor_data", lambda sym: [{"sym": sym}])
    monkeypatch.setattr(
        provider,
        "_etf_factors",
        lambda sym, events, start, end: [{"symbol": sym, "trade_date": date(2026, 12, 29), "ex_factor": 1.01}],
    )
    progress = []
    df = provider.get_adj_factors(
        ["510300.SH", "159915.SZ", "510050.SH"],
        datetime(2026, 12, 1),
        datetime(2026, 12, 29),
        asset_type="etf",
        on_chunk_done=lambda cur, tot: progress.append((cur, tot)),
    )
    assert df["symbol"].to_list() == ["510300.SH", "159915.SZ", "510050.SH"]
    assert progress[-1] == (3, 3)


def test_data_requirements_pure_technical_vs_fundamental_and_endpoints(tmp_path, monkeypatch):
    class _Strategy:
        def __init__(self, features):
            self.meta = {"asset_types": ["stock"], "timeframes": ["1d"]}
            self.required_features = features
            self.matrix_strategy = None

    strategies = {
        "tech": _Strategy(["ma20"]),
        "fund": _Strategy(["roe_latest"]),
    }
    engine = SimpleNamespace(
        has=lambda sid: sid in strategies,
        get=lambda sid: strategies[sid],
        required_history_bars=lambda ids, **_kw: 60,
    )
    assert data_requirements.required_financial_tables(engine, ["tech"]) == []
    assert "metrics" in data_requirements.required_financial_tables(engine, ["fund"])

    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_instruments_asset=lambda _a: pl.DataFrame({"symbol": [f"{i:06d}.SZ" for i in range(600)]}),
        get_persisted_enriched_range=lambda *_a, **_kw: pl.DataFrame(),
    )
    market_req = data_requirements.assess_requirements(
        repo, engine, asset_type="stock", strategy_ids=["tech"], start=date(2026, 12, 1), end=date(2026, 12, 29),
    )
    assert market_req["scope"] == "market"
    assert market_req["needs_confirmation"] is True
    assert market_req["missing_financial_tables"] == []

    sym_req = data_requirements.assess_requirements(
        repo, engine, asset_type="stock", strategy_ids=["tech"],
        start=date(2026, 12, 1), end=date(2026, 12, 29), symbols=["600519.SH", "000001.SZ"],
    )
    assert sym_req["scope"] == "symbols"
    assert sym_req["needs_confirmation"] is False
    assert sym_req["missing_symbols"] == 2

    prep_calls = []
    monkeypatch.setattr(
        page_data,
        "prepare_daily_with_progress",
        lambda _s, sym, *_a, **_kw: (prep_calls.append(sym) or ("loading", {})),
    )
    app = FastAPI()
    app.include_router(backtest_api.router)
    app.state.repo = repo
    app.state.strategy_engine = engine
    app.state.financial_scheduler = MagicMock()
    client = TestClient(app)

    r1 = client.post("/api/backtest/requirements", json={"strategy_ids": ["tech"], "symbols": ["600519.SH"]})
    assert r1.status_code == 200
    assert r1.json()["scope"] == "symbols"

    r2 = client.post("/api/backtest/prepare", json={"strategy_ids": ["tech"], "symbols": ["600519.SH", "000001.SZ"]})
    assert r2.status_code == 200
    assert r2.json()["status"] == "loading"
    assert prep_calls == ["600519.SH", "000001.SZ"]
    app.state.financial_scheduler.ensure_missing_tables.assert_not_called()


def test_data_publish_ensure_instruments_single_flight(tmp_path, monkeypatch):
    holder = {"df": pl.DataFrame()}
    sync_calls = []
    gate = threading.Event()

    def _fake_sync(_dir):
        sync_calls.append(1)
        gate.wait(0.15)
        holder["df"] = pl.DataFrame({"symbol": ["600519.SH"]})
        return 1

    monkeypatch.setattr(instrument_sync, "sync_instruments", _fake_sync)
    monkeypatch.setattr(data_publish, "publish_instruments_updated", lambda _repo, _asset: None)
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_instruments=lambda: holder["df"],
    )
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: data_publish.ensure_instruments_synced(repo, "stock"), range(4)))
    assert len(sync_calls) == 1
    assert sum(results) == 1


def test_market_overview_data_state_empty_and_partial(tmp_path):
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_index_symbol_set=lambda: {"000001.SH"},
        get_etf_symbol_set=lambda: set(),
        get_name_map=lambda _s=None: {"600519.SH": "贵州茅台"},
        get_enriched_latest=lambda **_kw: (pl.DataFrame(), None),
        get_enriched_latest_asset=lambda *_a, **_kw: (pl.DataFrame(), None),
        enriched_latest_date=lambda *_a, **_kw: None,
        execute_all=lambda *_a, **_kw: [],
    )
    empty = market_overview_builder.build_market_overview(repo, None, None, as_of=None)
    assert empty["data_state"] == "empty"

    now = datetime(2026, 12, 29, 10, 30, tzinfo=CN_TZ)
    ts_ms = int(now.timestamp() * 1000)
    qs = quote_service.QuoteService()
    qs._update_live_quotes_cache(
        {
            "stock": [
                {
                    "symbol": "600519.SH", "name": "贵州茅台", "last_price": 1500.0,
                    "prev_close": 1480.0, "volume": 100.0, "amount": 1.5e7,
                    "change_pct": 0.0135, "change_amount": 20.0, "timestamp": ts_ms,
                }
            ]
        },
        ts_ms,
    )
    partial = market_overview_builder.build_market_overview(repo, qs, None, as_of=None)
    assert partial["data_state"] == "partial"
    assert partial["breadth"]["total"] == 1
