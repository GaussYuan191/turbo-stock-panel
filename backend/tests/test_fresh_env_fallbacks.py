"""Regression tests for fresh/empty environment fallbacks and fast-fails."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import backtest as backtest_api
from app.api import paper as paper_api
from app.api import screener as screener_api
from app.services.heavy_job_limiter import shared_heavy_job_limiter
from app.tickflow.repository import KlineRepository


def _empty_repo(tmp_path):
    store = SimpleNamespace(data_dir=tmp_path)
    repo = KlineRepository.__new__(KlineRepository)
    repo.store = store
    repo._enriched_cache = None
    repo._enriched_cache_date = None
    repo._enriched_warming = False
    repo._etf_enriched_cache = None
    repo._etf_enriched_cache_date = None
    repo._index_enriched_cache = None
    repo._index_enriched_cache_date = None
    repo._enriched_history_cache = None
    repo._enriched_history_range = None
    repo._enriched_history_generation = None
    repo._agg_cache = {}
    repo._symbol_set_cache = None
    repo._etf_symbol_set_cache = None
    repo._name_map_cache = None
    repo._cache_lock = threading.Lock()
    repo._assert_daily_usable = lambda *args, **kwargs: None
    repo.list_daily_dates = lambda *args, **kwargs: []
    repo.latest_daily_date = lambda *args, **kwargs: None
    repo.latest_enriched_date = lambda *args, **kwargs: None
    repo.clear_cache = lambda: None
    return repo


def test_limit_ladder_empty_env_returns_200_no_data(tmp_path):
    app = FastAPI()
    app.state.repo = _empty_repo(tmp_path)
    app.include_router(screener_api.router)
    client = TestClient(app)

    resp = client.get("/api/screener/limit-ladder")
    assert resp.status_code == 200
    body = resp.json()
    assert body["as_of"] is None
    assert body["tiers"] == []
    assert body["counts"] == {"up": 0, "down": 0}
    assert body["sealed_ready"] is False
    assert body["empty_reason"] == "no_data"


def test_paper_compare_empty_accounts_skips_quote_service(tmp_path):
    app = FastAPI()
    app.state.repo = _empty_repo(tmp_path)
    qs = MagicMock()
    app.state.quote_service = qs
    app.include_router(paper_api.router)
    client = TestClient(app)

    resp = client.get("/api/paper/compare")
    assert resp.status_code == 200
    assert resp.json() == {"accounts": [], "missing_strategies": []}
    qs.get_enriched_today.assert_not_called()


def test_get_enriched_latest_empty_env_does_not_block_on_exclusive_slot(tmp_path):
    repo = _empty_repo(tmp_path)
    entered = threading.Event()
    release = threading.Event()

    def _hold():
        with shared_heavy_job_limiter.slot("exclusive"):
            entered.set()
            release.wait(timeout=5.0)

    t = threading.Thread(target=_hold, daemon=True)
    t.start()
    assert entered.wait(timeout=2.0)
    try:
        started = time.perf_counter()
        df, dt = repo.get_enriched_latest()
        elapsed = time.perf_counter() - started
        assert df.is_empty()
        assert dt is None
        assert elapsed < 0.5
    finally:
        release.set()
        t.join(timeout=2.0)


def test_backtest_streams_fast_fail_on_empty_env(tmp_path, monkeypatch):
    monkeypatch.setattr(backtest_api.settings, "data_dir", tmp_path)
    monkeypatch.setattr(backtest_api, "admit_request", lambda *a, **k: None)

    app = FastAPI()
    app.state.repo = _empty_repo(tmp_path)
    app.include_router(backtest_api.router)
    client = TestClient(app)

    with client.stream(
        "GET",
        "/api/backtest/strategy/stream",
        params={"strategy_id": "ma_cross", "start": "2026-09-25", "end": "2026-12-25"},
    ) as resp:
        assert resp.status_code == 200
        text = "".join(resp.iter_text())
        assert "event: error" in text
        assert "尚未就绪" in text

    with client.stream(
        "GET",
        "/api/backtest/history-batch/stream",
        params={"start": "2026-12-25", "end": "2026-12-25"},
    ) as resp:
        assert resp.status_code == 200
        text = "".join(resp.iter_text())
        assert "event: error" in text
        assert "尚未就绪" in text


def test_public_cn_enrich_stock_shares():
    from app.plugins.public_cn.provider import PublicChinaProvider

    provider = PublicChinaProvider.__new__(PublicChinaProvider)
    # Minimal Tencent quote fields: [3]=price, [4]=prev_close, [44]=float_mv_yi, [45]=total_mv_yi
    fields = [""] * 50
    fields[3] = "10.00"
    fields[4] = "9.80"
    fields[44] = "100.0"  # 100 亿元 -> 1e9 股
    fields[45] = "120.0"  # 120 亿元 -> 1.2e9 股
    provider._quotes = lambda syms: [("000001.SZ", fields)]

    items = [{"symbol": "000001.SZ", "ext": {"listing_date": "1991-04-03"}}]
    out = provider._enrich_stock_shares(items)
    assert out[0]["ext"]["float_shares"] == 1_000_000_000.0
    assert out[0]["ext"]["total_shares"] == 1_200_000_000.0


def test_intraday_indices_supplements_missing_and_converts_pct(tmp_path, monkeypatch):
    from app.api import intraday as intraday_api
    from app.data_providers import custom as custom_sources
    from app.services import preferences

    intraday_api._INDEX_FALLBACK_CACHE.clear()
    fake_provider = SimpleNamespace(
        get_realtime_indices=lambda syms: [
            {"symbol": "000852.SH", "name": "中证1000", "last_price": 6123.45, "change_pct": -0.0218}
        ]
    )
    monkeypatch.setattr(preferences, "get_realtime_data_provider", lambda: "public_cn")
    monkeypatch.setattr(custom_sources, "is_custom_provider", lambda name: name == "public_cn")
    monkeypatch.setattr(custom_sources, "get_provider", lambda name: fake_provider)

    app = FastAPI()
    app.state.repo = _empty_repo(tmp_path)
    app.state.quote_service = None
    app.include_router(intraday_api.router)
    client = TestClient(app)

    resp = client.get("/api/intraday/indices", params={"symbols": "000852.SH"})
    assert resp.status_code == 200
    rows = resp.json()["rows"]
    assert len(rows) == 1
    assert rows[0]["symbol"] == "000852.SH"
    assert abs(rows[0]["change_pct"] - (-2.18)) < 1e-6


def test_index_daily_backfills_when_local_sparse(tmp_path, monkeypatch):
    from datetime import date

    import polars as pl

    from app.api import indices as indices_api
    from app.services import daily_bootstrap

    sparse_df = pl.DataFrame({
        "symbol": ["399006.SZ", "399006.SZ"],
        "date": [date(2026, 12, 24), date(2026, 12, 25)],
        "open": [2220.0, 2226.0],
        "high": [2240.0, 2250.0],
        "low": [2210.0, 2189.0],
        "close": [2238.0, 2189.33],
        "volume": [100.0, 146.0],
    })
    full_df = pl.DataFrame({
        "symbol": ["399006.SZ"] * 5,
        "date": [date(2026, 12, d) for d in (21, 22, 23, 24, 25)],
        "open": [2200.0] * 5,
        "high": [2250.0] * 5,
        "low": [2180.0] * 5,
        "close": [2210.0] * 5,
        "volume": [100.0] * 5,
    })
    called = []
    repo = _empty_repo(tmp_path)
    repo.get_index_daily = lambda symbol, start, end: sparse_df
    repo.get_index_instruments = lambda: pl.DataFrame({"symbol": ["399006.SZ"], "name": ["创业板指"]})
    monkeypatch.setattr(daily_bootstrap, "needs_history", lambda *a, **k: True)
    monkeypatch.setattr(daily_bootstrap, "ensure_history", lambda *a, **k: (called.append(True) or full_df))

    app = FastAPI()
    app.state.repo = repo
    app.state.capabilities = SimpleNamespace()
    app.include_router(indices_api.router)
    client = TestClient(app)

    resp = client.get("/api/index/daily", params={"symbol": "399006.SZ", "start_date": "2026-06-25", "end_date": "2026-12-25"})
    assert resp.status_code == 200
    assert called == [True]
    assert len(resp.json()["rows"]) == 5


def test_prepare_screener_skips_repair_when_broadly_covered(tmp_path, monkeypatch):
    from datetime import date, timedelta

    import polars as pl

    from app.services import page_data

    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(256)]
    catalog = pl.DataFrame({"symbol": [f"{i:06d}.SZ" for i in range(200)], "listing_date": ["2020-01-01"] * 200})
    # 210 full-market days covered -> should return ready without calling ensure_history
    rows_sym, rows_date = [], []
    for d in days[-210:]:
        for i in range(190):
            rows_sym.append(f"{i:06d}.SZ")
            rows_date.append(d)
    stored = pl.DataFrame({"symbol": rows_sym, "date": rows_date})
    repo = _empty_repo(tmp_path)
    repo.get_instruments_asset = lambda asset: catalog
    repo.get_persisted_enriched_range = lambda start, end, cols, asset_type="stock": stored
    state = SimpleNamespace(repo=repo, capabilities=SimpleNamespace(), page_data_jobs=SimpleNamespace(stopping=threading.Event()))
    monkeypatch.setattr(page_data.daily_bootstrap, "ensure_history", lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not loop repair")))

    assert page_data._prepare_screener(state, "stock", days) is True


def test_missing_fundamental_datasets(tmp_path):
    from app.backtest.fundamentals import (
        format_missing_fundamental_error,
        missing_fundamental_datasets,
    )

    missing = missing_fundamental_datasets(tmp_path, {"pe_ttm", "pb_latest", "dividend_yield_ttm"})
    assert missing == ["dividends", "income", "metrics"]
    msg = format_missing_fundamental_error(missing)
    assert "财务" in msg and "核心指标" in msg and "分红数据" in msg

    for tbl in ("dividends", "income", "metrics"):
        p = tmp_path / "financials" / tbl / "part.parquet"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"parquet-stub")
    assert missing_fundamental_datasets(tmp_path, {"pe_ttm", "pb_latest", "dividend_yield_ttm"}) == []


def test_public_cn_dividends_unit_and_filter():
    from app.plugins.public_cn.provider import PublicChinaProvider

    provider = PublicChinaProvider.__new__(PublicChinaProvider)
    fake_resp = {
        "result": {
            "pages": 1,
            "data": [
                {
                    "SECUCODE": "600519.SH",
                    "REPORT_DATE": "2026-09-30 00:00:00",
                    "EX_DIVIDEND_DATE": "2026-12-18 00:00:00",
                    "PRETAX_BONUS_RMB": 256,
                    "ASSIGN_PROGRESS": "实施分配",
                },
                {
                    "SECUCODE": "600519.SH",
                    "REPORT_DATE": "2026-06-30 00:00:00",
                    "EX_DIVIDEND_DATE": None,
                    "PRETAX_BONUS_RMB": 100,
                    "ASSIGN_PROGRESS": "预披露",
                },
            ],
        }
    }
    provider._eastmoney = lambda url, params, finance=False: fake_resp
    df = provider.get_financials("dividends", ["600519.SH"])
    assert df.height == 1
    row = df.to_dicts()[0]
    assert row["symbol"] == "600519.SH"
    assert row["period_end"] == "2026-09-30"
    assert row["announce_date"] == "2026-12-18"
    assert abs(row["cash_div_per_share"] - 25.6) < 1e-6


def test_incomplete_financial_tables_detects_missing_and_sparse(tmp_path):
    import polars as pl

    from app.services.financial_sync import incomplete_financial_tables

    inst_path = tmp_path / "instruments" / "instruments.parquet"
    inst_path.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"symbol": [f"{i:06d}.SZ" for i in range(600)]}).write_parquet(inst_path)

    # metrics 仅有 13 只 (复现早退 bug 留下的残缺文件)
    metrics_path = tmp_path / "financials" / "metrics" / "part.parquet"
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"symbol": [f"{i:06d}.SZ" for i in range(13)]}).write_parquet(metrics_path)

    # income 正常覆盖 200 只
    income_path = tmp_path / "financials" / "income" / "part.parquet"
    income_path.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"symbol": [f"{i:06d}.SZ" for i in range(200)]}).write_parquet(income_path)

    missing = incomplete_financial_tables(tmp_path, ["metrics", "income", "balance_sheet", "dividends"])
    assert missing == ["metrics", "balance_sheet", "dividends"]


def test_financial_scheduler_does_not_record_zero_row_sync(tmp_path, monkeypatch):
    from app.services import financial_sync
    from app.tickflow.capabilities import CapabilitySet

    fs = financial_sync.FinancialScheduler()
    fs._data_dir = tmp_path
    fs._capset = CapabilitySet()
    recorded = []
    monkeypatch.setattr(fs, "_record_sync", lambda tbl: recorded.append(tbl))
    monkeypatch.setattr(
        financial_sync,
        "_sync_history_table_for_symbols",
        lambda tbl, *_a, **_kw: 100 if tbl == "income" else 0,
    )
    monkeypatch.setattr(fs, "_publish_updated", lambda: None)

    result = fs._run_body(tables=["metrics", "income"])
    assert result == {"metrics": 0, "income": 100}
    assert recorded == ["income"]


def test_auto_bootstrap_backfills_index_and_triggers_financials(tmp_path, monkeypatch):
    import polars as pl

    from app.services import abnormal_moves, auto_bootstrap, index_sync, preferences

    # 模拟股票已就绪 (65 天)，指数仅 2 天
    for i in range(65):
        (tmp_path / "kline_daily_enriched" / f"date=2026-09-{i + 1:02d}").mkdir(parents=True, exist_ok=True)
    for i in range(2):
        (tmp_path / "kline_index_enriched" / f"date=2026-12-{24 + i:02d}").mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(auto_bootstrap, "_daily_source_usable", lambda _c: True)
    monkeypatch.setattr(auto_bootstrap, "_financial_source_usable", lambda _c: True)
    monkeypatch.setattr(preferences, "get_pipeline_pull_index", lambda: True)
    index_called = []
    refresh_called = []
    monkeypatch.setattr(
        index_sync,
        "sync_and_persist_index_daily",
        lambda *_a, **_kw: (index_called.append(True) or 250),
    )

    repo = _empty_repo(tmp_path)
    repo.get_instruments = lambda: pl.DataFrame({"symbol": ["000001.SZ"]})
    repo.get_index_instruments = lambda: pl.DataFrame({"symbol": ["000001.SH"]})
    repo.get_etf_instruments = lambda: pl.DataFrame({"symbol": ["510300.SH"]})
    repo.refresh_index_views = lambda: None
    repo.refresh_cache = lambda: refresh_called.append(True)
    abnormal_moves._hist_cache["data"] = {"_ts": 9e12, "rows": {}, "cache_date": None}
    fs = MagicMock()
    fs.ensure_missing_tables.return_value = {"started": True, "tables": ["metrics"]}
    state = SimpleNamespace(repo=repo, capabilities=SimpleNamespace(), financial_scheduler=fs)

    actions = auto_bootstrap.run_auto_bootstrap(state, full_market=True)
    assert actions["pipeline"] is False
    assert actions["index"] is True
    assert actions["financials"] is True
    assert index_called == [True]
    assert refresh_called == [True]
    assert abnormal_moves._hist_cache == {}
    fs.ensure_missing_tables.assert_called_once()


def test_auto_bootstrap_self_heals_instruments_missing_listing_date(tmp_path, monkeypatch):
    import polars as pl

    from app.services import auto_bootstrap, instrument_sync, strategy_cache

    monkeypatch.setattr(auto_bootstrap, "_daily_source_usable", lambda _c: False)
    monkeypatch.setattr(auto_bootstrap, "_financial_source_usable", lambda _c: False)
    sync_calls = []
    cache_clears = []
    monkeypatch.setattr(instrument_sync, "sync_instruments", lambda _d: (sync_calls.append(True) or 500))
    monkeypatch.setattr(strategy_cache, "clear_cache", lambda _d: cache_clears.append(True))

    bad_inst = pl.DataFrame({
        "symbol": [f"{i:06d}.SZ" for i in range(500)],
        "listing_date": pl.Series([None] * 500, dtype=pl.String),
        "float_shares": [1e8] * 500,
    })
    repo = _empty_repo(tmp_path)
    repo.get_instruments = lambda: bad_inst
    repo.get_index_instruments = lambda: pl.DataFrame({"symbol": ["000001.SH"]})
    repo.get_etf_instruments = lambda: pl.DataFrame({"symbol": ["510300.SH"]})
    repo.reload_instruments = lambda: None
    state = SimpleNamespace(repo=repo, capabilities=SimpleNamespace(), financial_scheduler=None)

    actions = auto_bootstrap.run_auto_bootstrap(state)
    assert actions["instruments"] is True
    assert sync_calls == [True]
    assert cache_clears == [True]


def test_daily_data_signature_tracks_instruments_and_financials(tmp_path):
    import time

    from app.services.strategy_fingerprint import daily_data_signature

    enr = tmp_path / "kline_daily_enriched" / "date=2026-12-25"
    enr.mkdir(parents=True)
    (enr / "part.parquet").write_bytes(b"daily-v1")
    inst = tmp_path / "instruments" / "instruments.parquet"
    inst.parent.mkdir(parents=True)
    inst.write_bytes(b"inst-v1")
    metrics = tmp_path / "financials" / "metrics" / "part.parquet"
    metrics.parent.mkdir(parents=True)
    metrics.write_bytes(b"metrics-v1")

    sig1 = daily_data_signature(tmp_path, "stock")
    time.sleep(0.02)
    inst.write_bytes(b"inst-v2-with-listing-date")
    sig2 = daily_data_signature(tmp_path, "stock")
    assert sig2 != sig1

    time.sleep(0.02)
    metrics.write_bytes(b"metrics-v2-with-ratios-and-more")
    sig3 = daily_data_signature(tmp_path, "stock")
    assert sig3 != sig2


def test_automatic_bootstrap_policy_respects_default_explicit_off_and_test_process(monkeypatch):
    from app.services.auto_bootstrap import automatic_bootstrap_enabled

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("TSP_AUTO_BOOTSTRAP", raising=False)
    assert automatic_bootstrap_enabled()
    monkeypatch.setenv("TSP_AUTO_BOOTSTRAP", "0")
    assert not automatic_bootstrap_enabled()
    monkeypatch.setenv("TSP_AUTO_BOOTSTRAP", "1")
    assert automatic_bootstrap_enabled()
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "offline test")
    assert not automatic_bootstrap_enabled()
