from datetime import date, timedelta
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.stock_analysis import router
from app.services import research_score as rs


def test_weights_and_missing():
    assert rs.total([80] * 7) == 80
    assert rs.total([80] * 6 + [None]) is None
    assert rs.total([100, 0, 0, 0, 0, 0, 0]) == 20


def test_diagnosis_uses_prior_announcement_and_excludes_future_bars(monkeypatch, tmp_path):
    day = date(2026, 1, 26)
    sym = "000001.SZ"
    bars = pl.DataFrame([dict(date=day - timedelta(days=i), close=10 if i >= 0 else 99,
                              low=8, high=12, amount=100) for i in range(-1, 20)])
    repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path), resolve_asset_type=lambda s: "stock",
                           get_daily_asset=lambda *a, **kw: bars, latest_enriched_date=lambda *a, **kw: day)
    monkeypatch.setattr(rs, "load_fundamental_snapshot", lambda d: pl.DataFrame({
        "symbol": [sym, sym], "_announce": [day - timedelta(days=1), day], "roe": [10., 90.]}))
    monkeypatch.setattr(rs, "load_regime_history", lambda d: pl.DataFrame({"date": [day], "score": [60]}))
    monkeypatch.setattr(rs, "industry", lambda *a: ("银行", 2.0))
    app = FastAPI()
    app.state.repo = repo
    app.include_router(router)
    with TestClient(app) as client:
        url = "/api/stock-analysis/research-score"
        assert client.get(url, params={"symbol": "bad"}).status_code == 400
        result = client.get(url, params={"symbol": sym}).json()
        assert result["total"] is None
        assert [r["score"] for r in result["items"]] == [50, 50, 70, None, 70, 60, 50]
        monkeypatch.setattr(rs, "flow_value", lambda *a: 2.)
        result = client.get(url, params={"symbol": sym}).json()
        assert result["total"] == pytest.approx(57.5)
        assert result["date"] == str(day)
