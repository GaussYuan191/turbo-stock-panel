from datetime import date, timedelta
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom import research_flow
from app.custom.research_flow import short_term


def _make_bars(day: date, *, vol_today: float = 500.0, close_today: float = 10.85):
    rows = []
    # 35 trading days so rolling windows (30d) + prior ma20 are well populated
    start = day - timedelta(days=34)
    for idx in range(35):
        d = start + timedelta(days=idx)
        is_last = d == day
        # MA20 climbs smoothly across days
        base_close = 10.0 + idx * 0.03
        close = close_today if is_last else base_close
        open_p = close - 0.12 if is_last else base_close - 0.05
        high_p = (close + 0.15) if is_last else (base_close + 0.6 if idx == 20 else base_close + 0.1)
        low_p = (close - 0.35) if is_last else base_close - 0.1
        vol = vol_today if is_last else 1000.0
        boards = 3 if idx == 25 else 0
        rows.append({
            "symbol": "000001.SZ",
            "date": d,
            "open": open_p,
            "high": high_p,
            "low": low_p,
            "close": close,
            "volume": vol,
            "amount": vol * close * 100,
            "turnover_rate": 8.5,
            "consecutive_limit_ups": boards,
        })
    return pl.DataFrame(rows)


def test_dip_buy_zero_lookahead_vol_ratio_and_scoring(monkeypatch, tmp_path):
    day = date(2026, 11, 30)
    short_term._WORK._cache.clear()
    bars = _make_bars(day, vol_today=500.0)
    concepts = pl.DataFrame({"_sym_up": ["000001"], "concept": ["算力"]})
    industries = pl.DataFrame({"_sym_up": ["000001"], "industry": ["电子"]})

    def fake_map(_repo, kind="concept"):
        return (concepts, 1) if kind == "concept" else (industries, 1)

    monkeypatch.setattr(short_term, "_load_concept_map_df", fake_map)
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_persisted_enriched_range=lambda *args, **kwargs: bars,
        get_name_map=lambda symbols: {s: "平安测试" for s in symbols},
    )

    res_shrink = short_term.dip_buy(repo, day, min_boards=2, tolerance=0.05)
    assert res_shrink["status"] == "ok"
    assert len(res_shrink["trading_dates"]) == 20
    assert len(res_shrink["items"]) == 1
    item = res_shrink["items"][0]
    assert item["name"] == "平安测试"
    assert item["industry"] == "电子"
    assert item["themes"] == ["算力"]
    # Prior 5 days had volume=1000.0 each; vol_today=500.0 => exact 0.50 without self-inclusion!
    assert item["vol_ratio_5d"] == pytest.approx(0.5)
    assert item["turnover_rate"] == pytest.approx(0.085)
    assert item["recent_boards"] == 3
    assert item["setup_score"] > 70
    assert "极致缩量" in item["setup_tags"]

    # High min_boards filter caches separately and filters out 3-board candidate
    res_four = short_term.dip_buy(repo, day, min_boards=4, tolerance=0.05)
    assert res_four["status"] == "ok"
    assert res_four["items"] == []


def test_dip_buy_route_forwards_query_params(monkeypatch, tmp_path):
    app = FastAPI()
    app.include_router(research_flow.router)
    app.state.repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        latest_enriched_date=lambda **kwargs: date(2026, 11, 30),
    )
    captured = {}

    def fake_dip(repo, day, *, min_boards=2, tolerance=0.02):
        captured["day"] = day
        captured["min_boards"] = min_boards
        captured["tolerance"] = tolerance
        return {"date": day.isoformat(), "trading_dates": [day.isoformat()], "items": [], "status": "ok"}

    monkeypatch.setattr(research_flow, "dip_buy", fake_dip)
    client = TestClient(app)
    resp = client.get("/api/custom/research-flow/dip-buy?trade_date=2026-11-30&min_boards=3&tolerance=0.03")
    assert resp.status_code == 200
    assert captured == {"day": date(2026, 11, 30), "min_boards": 3, "tolerance": 0.03}
