"""Unit and API tests for the kline-training backend extension."""
from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.kline_training import EXTENSION_API_VERSION, EXTENSION_ID, setup
from app.custom.kline_training.scenarios import (
    PLAYABLE_BARS,
    SIMULATED_TOTAL_BARS,
    SIMULATED_WARMUP_END,
    NoRealDataError,
    count_real_candidates,
    draw_real_blind_box,
    draw_simulated_blind_box,
)
from app.custom.kline_training.store import (
    CreateRoundRequest,
    CreateSessionRequest,
    KlineTrainingStore,
)
from app.extensions.registry import BackendExtensionRegistrar


class _FakeRepo:
    def __init__(
        self,
        *,
        data_dir: Path,
        symbols: dict[str, int],
        index_symbols: set[str] | None = None,
        etf_symbols: set[str] | None = None,
        names: dict[str, str] | None = None,
    ) -> None:
        self.store = type("_Store", (), {"data_dir": data_dir})()
        self._symbols = symbols
        self._index_symbols = index_symbols or set()
        self._etf_symbols = etf_symbols or set()
        self._names = names or {}

    def execute_all(self, sql: str, params: list | None = None) -> list[tuple]:
        del sql
        min_bars = int(params[0]) if params else 0
        return [(sym,) for sym, count in sorted(self._symbols.items()) if count >= min_bars]

    def get_index_symbol_set(self) -> set[str]:
        return set(self._index_symbols)

    def get_etf_symbol_set(self) -> set[str]:
        return set(self._etf_symbols)

    def get_name_map(self, symbols: list[str] | None = None) -> dict[str, str]:
        if not symbols:
            return dict(self._names)
        return {s: self._names[s] for s in symbols if s in self._names}

    def get_daily(self, symbol: str, start: date, end: date) -> pl.DataFrame:
        del start, end
        count = self._symbols.get(symbol, 0)
        if count <= 0:
            return pl.DataFrame()
        base = date(2025, 1, 2)
        rows = []
        price = 10.0
        for i in range(count):
            d = base + timedelta(days=i)
            o = round(price, 2)
            c = round(price * (1.0 + (0.01 if i % 2 == 0 else -0.005)), 2)
            h = round(max(o, c) * 1.01, 2)
            low = round(min(o, c) * 0.99, 2)
            rows.append(
                {
                    "symbol": symbol,
                    "date": d,
                    "open": o,
                    "high": h,
                    "low": low,
                    "close": c,
                    "volume": 100000.0 + i * 100.0,
                }
            )
            price = c
        return pl.DataFrame(rows)


def _build_test_client(tmp_path: Path, repo: object | None) -> TestClient:
    app = FastAPI()
    app.state.data_dir = tmp_path
    app.state.repo = repo
    registrar = BackendExtensionRegistrar(EXTENSION_ID, api_version=EXTENSION_API_VERSION)
    setup(registrar)
    for router in registrar.routers:
        app.include_router(router)
    return TestClient(app)


def test_store_crud_and_persistence(tmp_path: Path) -> None:
    store = KlineTrainingStore(tmp_path)
    assert store.list_sessions() == []

    created = store.create_session(
        CreateSessionRequest(
            title="  MA20 均线趋势验证  ",
            description="  站上 MA20 买入  ",
            planned_rounds=3,
            initial_cash=100_000,
            data_source="real",
        )
    )
    assert created.title == "MA20 均线趋势验证"
    assert created.description == "站上 MA20 买入"
    assert len(store.list_sessions()) == 1

    updated = store.append_round(
        created.id,
        CreateRoundRequest(
            round_num=1,
            data_source="real",
            scenario_key="real:000001.SZ:2025-05-01:2025-07-30",
            blind_box_label="A股盲盒 #1234",
            reveal_title="平安银行 (000001.SZ)",
            symbol="000001.SZ",
            stock_name="平安银行",
            start_date="2025-05-01",
            end_date="2025-07-30",
            start_equity=100_000,
            end_equity=112_500,
            strat_ret=12.5,
            bench_ret=4.2,
            win_rate=100,
            trade_count=2,
            max_dd=2.1,
        ),
    )
    assert updated is not None
    assert len(updated.rounds) == 1
    assert updated.rounds[0].end_equity == 112_500

    # Reload from disk
    reloaded = KlineTrainingStore(tmp_path).get_session(created.id)
    assert reloaded is not None
    assert reloaded.rounds[0].symbol == "000001.SZ"

    assert store.delete_session(created.id) is True
    assert store.delete_session(created.id) is False
    assert store.list_sessions() == []


def test_simulated_blind_box_rotation_and_zero_date_leak() -> None:
    first = draw_simulated_blind_box()
    assert first.data_source == "simulated"
    assert first.warmup_end == SIMULATED_WARMUP_END
    assert len(first.bars) == SIMULATED_TOTAL_BARS
    assert len(first.bars) - first.warmup_end == PLAYABLE_BARS
    assert "date" not in first.bars[0].model_dump()

    second = draw_simulated_blind_box({first.scenario_key})
    assert second.scenario_key != first.scenario_key


def test_real_blind_box_excludes_non_stocks_and_adapts_window(tmp_path: Path) -> None:
    repo = _FakeRepo(
        data_dir=tmp_path,
        symbols={
            "000001.SZ": 150,
            "600519.SH": 300,
            "510300.SH": 300,
            "000300.SH": 300,
            "300001.SZ": 100,
        },
        index_symbols={"000300.SH"},
        etf_symbols={"510300.SH"},
        names={"000001.SZ": "平安银行", "600519.SH": "贵州茅台"},
    )
    assert count_real_candidates(repo) == 2

    payload = draw_real_blind_box(
        repo,
        exclude_keys={"real:600519.SH:2025-05-01:2025-07-01"},
        rng=random.Random(42),
    )
    assert payload.data_source == "real"
    assert payload.reveal.symbol == "000001.SZ"
    assert payload.reveal.stock_name == "平安银行"
    assert 140 <= len(payload.bars) <= 150
    assert 80 <= payload.warmup_end <= 90
    assert len(payload.bars) - payload.warmup_end == PLAYABLE_BARS
    assert "date" not in payload.bars[0].model_dump()


def test_real_blind_box_fails_closed_when_insufficient(tmp_path: Path) -> None:
    repo = _FakeRepo(data_dir=tmp_path, symbols={"000001.SZ": 90})
    with pytest.raises(NoRealDataError, match="140"):
        draw_real_blind_box(repo)


def test_api_endpoints_roundtrip(tmp_path: Path) -> None:
    repo = _FakeRepo(
        data_dir=tmp_path,
        symbols={"000001.SZ": 200},
        names={"000001.SZ": "平安银行"},
    )
    client = _build_test_client(tmp_path, repo)

    status_res = client.get("/api/custom/kline-training/status")
    assert status_res.status_code == 200
    assert status_res.json() == {
        "real_stock_count": 1,
        "min_bars_required": 140,
        "simulated_count": 6,
    }

    bad_create = client.post("/api/custom/kline-training/sessions", json={"title": "   "})
    assert bad_create.status_code == 422

    create_res = client.post(
        "/api/custom/kline-training/sessions",
        json={
            "title": "布林带回踩验证",
            "description": "触及下轨试仓",
            "planned_rounds": 3,
            "initial_cash": 100000,
            "data_source": "real",
            "default_normalize": True,
            "default_indicators": {"ma": False, "boll": True, "vol": True, "macd": True},
        },
    )
    assert create_res.status_code == 200
    session_id = create_res.json()["id"]

    box_res = client.post(
        "/api/custom/kline-training/blind-box",
        json={"data_source": "real", "exclude_keys": []},
    )
    assert box_res.status_code == 200
    box = box_res.json()
    assert len(box["bars"]) - box["warmup_end"] == PLAYABLE_BARS

    round_res = client.post(
        f"/api/custom/kline-training/sessions/{session_id}/rounds",
        json={
            "round_num": 1,
            "data_source": "real",
            "scenario_key": box["scenario_key"],
            "blind_box_label": box["blind_box_label"],
            "reveal_title": box["reveal"]["title"],
            "reveal_desc": box["reveal"]["desc"],
            "symbol": box["reveal"]["symbol"],
            "stock_name": box["reveal"]["stock_name"],
            "start_date": box["reveal"]["start_date"],
            "end_date": box["reveal"]["end_date"],
            "start_equity": 100000,
            "end_equity": 108500,
            "strat_ret": 8.5,
            "bench_ret": 3.1,
            "win_rate": 100,
            "trade_count": 2,
            "max_dd": 1.4,
        },
    )
    assert round_res.status_code == 200
    assert len(round_res.json()["rounds"]) == 1

    del_res = client.delete(f"/api/custom/kline-training/sessions/{session_id}")
    assert del_res.status_code == 200
    assert client.delete(f"/api/custom/kline-training/sessions/{session_id}").status_code == 404

    empty_client = _build_test_client(tmp_path, _FakeRepo(data_dir=tmp_path, symbols={}))
    no_data = empty_client.post(
        "/api/custom/kline-training/blind-box",
        json={"data_source": "real", "exclude_keys": []},
    )
    assert no_data.status_code == 422
