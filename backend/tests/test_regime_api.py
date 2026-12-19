"""市场环境 API 测试：截止日期截断、状态分布、覆盖信息与增量补算。"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.regime import invalidate_regime_cache, router
from app.services import regime_builder


def _make_app(tmp_path) -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    return app


def _seed_regime(tmp_path, dates: list[str]) -> None:
    rows = []
    for i, d in enumerate(dates):
        rows.append({
            "date": date.fromisoformat(d),
            "state": "strong" if i % 2 == 0 else "weak",
            "score": 80 if i % 2 == 0 else 20,
            "limit_up": 50,
            "limit_down": 5,
            "broken_limit": 10,
            "max_consecutive": 4,
            "seal_rate": 0.75,
            "up_count": 3000,
            "down_count": 1500,
            "up_ratio": 0.65,
            "index_pct": 0.01,
            "above_ma20_pct": 0.55,
            "total_amount": 100000.0,
            "avg_turnover": 0.03,
            "profit_score": 70.0,
            "speculation_score": 65.0,
            "resilience_score": 80.0,
            "trend_score": 75.0,
        })
    regime_builder.upsert_regime_history(tmp_path, pl.DataFrame(rows))


@pytest.fixture(autouse=True)
def _clear_cache():
    invalidate_regime_cache()
    yield
    invalidate_regime_cache()


def test_history_end_and_limit_returns_trailing_rows(tmp_path):
    _seed_regime(tmp_path, ["2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-12-01"])
    with TestClient(_make_app(tmp_path)) as client:
        resp = client.get("/api/regime/history", params={"end": "2026-11-27", "limit": 2})
        assert resp.status_code == 200
        assert [r["date"] for r in resp.json()["rows"]] == ["2026-11-26", "2026-11-27"]

        all_resp = client.get("/api/regime/history", params={"start": "2026-11-24", "end": "2026-11-27", "limit": 2})
        assert all_resp.status_code == 200
        assert [r["date"] for r in all_resp.json()["rows"]] == [
            "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27",
        ]


def test_states_filters_by_end_date(tmp_path):
    _seed_regime(tmp_path, ["2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"])
    with TestClient(_make_app(tmp_path)) as client:
        resp = client.get("/api/regime/states", params={"days": 2, "end": "2026-11-26"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["days"] == 2
        assert sum(item["count"] for item in body["distribution"]) == 2


def test_coverage_exposes_enriched_latest_date(tmp_path):
    _seed_regime(tmp_path, ["2026-11-26", "2026-11-27"])
    enriched_day = tmp_path / "kline_daily_enriched" / "date=2026-12-04"
    enriched_day.mkdir(parents=True)
    pl.DataFrame({"symbol": ["000001.SZ"]}).write_parquet(enriched_day / "part.parquet")

    with TestClient(_make_app(tmp_path)) as client:
        resp = client.get("/api/regime/coverage")
        assert resp.status_code == 200
        assert resp.json() == {
            "rows": 2,
            "earliest_date": "2026-11-26",
            "latest_date": "2026-11-27",
            "enriched_latest_date": "2026-12-04",
        }


def test_recompute_incremental_fills_missing_dates_and_invalidates_cache(tmp_path, monkeypatch):
    _seed_regime(tmp_path, ["2026-11-26"])

    def fake_incremental(repo, data_dir, *, today=None, since=None):
        added = pl.DataFrame([{
            "date": date(2026, 11, 27),
            "state": "strong",
            "score": 82,
            "limit_up": 60,
            "limit_down": 3,
            "broken_limit": 8,
            "max_consecutive": 5,
            "seal_rate": 0.8,
            "up_count": 3200,
            "down_count": 1200,
            "up_ratio": 0.72,
            "index_pct": 0.015,
            "above_ma20_pct": 0.6,
            "total_amount": 120000.0,
            "avg_turnover": 0.035,
            "profit_score": 78.0,
            "speculation_score": 72.0,
            "resilience_score": 85.0,
            "trend_score": 80.0,
        }])
        regime_builder.upsert_regime_history(data_dir, added)
        return added

    monkeypatch.setattr(regime_builder, "compute_regime_incremental", fake_incremental)
    from app.services import market_mainline
    monkeypatch.setattr(market_mainline, "compute_mainline_incremental", lambda *a, **kw: pl.DataFrame())

    with TestClient(_make_app(tmp_path)) as client:
        before = client.get("/api/regime/history").json()
        assert [r["date"] for r in before["rows"]] == ["2026-11-26"]

        rec = client.post("/api/regime/recompute", params={"incremental": "true"})
        assert rec.status_code == 200
        assert rec.json()["computed"] == 1

        after = client.get("/api/regime/history").json()
        assert [r["date"] for r in after["rows"]] == ["2026-11-26", "2026-11-27"]


def test_mainline_metrics_scope(tmp_path, monkeypatch):
    from app.services import market_mainline

    with TestClient(_make_app(tmp_path)) as client:
        url = "/api/regime/mainline/metrics?as_of=2026-12-11"
        assert client.get(url + "&kind=bad").status_code == 422
        assert client.get(url).json()["items"] == {}
        monkeypatch.setattr(market_mainline, "mainline_metrics", lambda repo, day, kind, members: {
            members[0]: {"relative_pp": -1, "amount_share": 0.03, "valid_returns": 3},
        })
        resp = client.get(url + "&member=甲")
        assert resp.json()["as_of"] == "2026-12-11"
        assert resp.json()["items"]["甲"]["relative_pp"] == -1


def test_full_recompute_replaces_stale_rows(tmp_path, monkeypatch):
    """全量重算(不传 start)应清除旧稀疏日期，仅保留重算区间内有效行。"""
    _seed_regime(tmp_path, ["2024-01-02", "2026-11-26"])

    monkeypatch.setattr(regime_builder, "earliest_enriched_date", lambda repo: date(2026, 11, 26))
    monkeypatch.setattr(
        regime_builder,
        "run_regime_batch",
        lambda repo, start, end: pl.DataFrame([{
            "date": date(2026, 11, 26),
            "state": "strong",
            "score": 82,
            "limit_up": 60,
            "limit_down": 3,
            "broken_limit": 8,
            "max_consecutive": 5,
            "seal_rate": 0.8,
            "up_count": 3200,
            "down_count": 1200,
            "up_ratio": 0.72,
            "index_pct": 0.015,
            "above_ma20_pct": 0.6,
            "total_amount": 120000.0,
            "avg_turnover": 0.035,
            "profit_score": 78.0,
            "speculation_score": 72.0,
            "resilience_score": 85.0,
            "trend_score": 80.0,
        }]),
    )
    from app.services import market_mainline
    monkeypatch.setattr(market_mainline, "compute_mainline_range", lambda *a, **kw: pl.DataFrame())

    with TestClient(_make_app(tmp_path)) as client:
        rec = client.post("/api/regime/recompute")
        assert rec.status_code == 200
        assert rec.json()["computed"] == 1
        rows = client.get("/api/regime/history", params={"start": "2020-01-01"}).json()["rows"]
        assert [r["date"] for r in rows] == ["2026-11-26"]
