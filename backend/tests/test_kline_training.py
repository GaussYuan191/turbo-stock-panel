"""Unit and API tests for the kline-training backend extension (daily & minute)."""
from __future__ import annotations

import json
import random
from datetime import date, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.kline_training import EXTENSION_API_VERSION, EXTENSION_ID, setup
from app.custom.kline_training.scenarios import (
    PLAYABLE_BARS,
    SIMULATED_MINUTE_SCENARIO_CONFIGS,
    SIMULATED_TOTAL_BARS,
    SIMULATED_WARMUP_END,
    NoRealDataError,
    count_real_candidates,
    draw_real_blind_box,
    draw_real_minute_blind_box,
    draw_simulated_blind_box,
    draw_simulated_minute_blind_box,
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
                    "raw_close": c,
                    "volume": 100000.0 + i * 100.0,
                }
            )
            price = c
        return pl.DataFrame(rows)


def _build_test_client(tmp_path: Path, repo: object | None) -> TestClient:
    app = FastAPI()
    app.state.data_dir = tmp_path
    app.state.repo = repo
    app.state.capabilities = None
    registrar = BackendExtensionRegistrar(EXTENSION_ID, api_version=EXTENSION_API_VERSION)
    setup(registrar)
    for router in registrar.routers:
        app.include_router(router)
    return TestClient(app)


def test_store_crud_and_legacy_backward_compat(tmp_path: Path) -> None:
    store = KlineTrainingStore(tmp_path)
    assert store.list_sessions() == []

    # Write a legacy v1 JSON file without bar_interval / trading_mode / vwap
    legacy_path = tmp_path / "user_data" / "kline_training.json"
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    legacy_path.write_text(
        json.dumps(
            [
                {
                    "id": "kt-legacy",
                    "title": "旧版日K记录",
                    "description": "兼容测试",
                    "created_at": "2026-01-01",
                    "planned_rounds": 3,
                    "initial_cash": 100000,
                    "data_source": "real",
                    "default_normalize": True,
                    "default_indicators": {"ma": True, "boll": False, "vol": True, "macd": True},
                    "rounds": [],
                }
            ]
        ),
        encoding="utf-8",
    )
    loaded = store.list_sessions()
    assert len(loaded) == 1
    assert loaded[0].bar_interval == "1d"
    assert loaded[0].trading_mode == "t1"
    assert loaded[0].default_indicators.vwap is True

    created = store.create_session(
        CreateSessionRequest(
            title="  5m 回踩 VWAP  ",
            description="  严格5%止损  ",
            planned_rounds=5,
            initial_cash=100_000,
            data_source="simulated",
            bar_interval="5m",
            trading_mode="t1",
            default_stop_loss_pct=5.0,
        )
    )
    assert created.bar_interval == "5m"
    assert created.trading_mode == "t1"
    assert created.default_stop_loss_pct == 5.0

    updated = store.append_round(
        created.id,
        CreateRoundRequest(
            round_num=1,
            data_source="simulated",
            bar_interval="5m",
            trading_mode="t1",
            scenario_key="sim:5m:m01",
            blind_box_label="分钟模拟 #01 (5m)",
            reveal_title="分钟剧本 1",
            start_equity=100_000,
            end_equity=106_200,
            strat_ret=6.2,
            bench_ret=2.1,
            win_rate=67,
            trade_count=4,
            max_dd=1.8,
            payoff_ratio=2.3,
            expectancy_pct=1.4,
            profit_factor=2.9,
            total_fees=48.5,
            avg_mae_pct=-1.2,
            avg_mfe_pct=3.8,
            stop_loss_hits=1,
            take_profit_hits=1,
            tag_stats={"回踩均价线": {"count": 2, "wins": 2, "total_pnl": 6200.0, "avg_ret_pct": 3.1}},
            slot_stats={"10:00-11:30": {"count": 2, "wins": 2, "total_pnl": 6200.0, "avg_ret_pct": 3.1}},
        ),
    )
    assert updated is not None
    assert updated.rounds[0].payoff_ratio == 2.3
    assert updated.rounds[0].total_fees == 48.5
    assert store.delete_session(created.id) is True


def test_simulated_blind_box_rotation_and_zero_date_leak() -> None:
    first = draw_simulated_blind_box()
    assert first.data_source == "simulated"
    assert first.bar_interval == "1d"
    assert first.warmup_end == SIMULATED_WARMUP_END
    assert len(first.bars) == SIMULATED_TOTAL_BARS
    assert len(first.bars) - first.warmup_end == PLAYABLE_BARS
    assert "date" not in first.bars[0].model_dump()

    second = draw_simulated_blind_box({first.scenario_key})
    assert second.scenario_key != first.scenario_key


@pytest.mark.parametrize("interval", ["1m", "5m", "15m", "30m", "60m"])
def test_simulated_minute_blind_box_all_intervals(interval: str) -> None:
    payload = draw_simulated_minute_blind_box(interval, set())  # type: ignore[arg-type]
    assert payload.data_source == "simulated"
    assert payload.bar_interval == interval
    assert len(payload.bars) > payload.warmup_end >= 1
    assert len(payload.daily_context) == 60
    sample = payload.bars[0].model_dump()
    assert "date" not in sample
    assert "datetime" not in sample
    assert sample["day_idx"] == 0
    assert sample["hhmm"] is not None
    assert sample["prev_close"] is not None and sample["prev_close"] > 0
    assert sample["limit_up"] > sample["prev_close"] > sample["limit_down"]

    for b in payload.bars:
        assert b.hhmm is not None
        assert ("09:31" <= b.hhmm <= "11:30") or ("13:01" <= b.hhmm <= "15:00")
        assert b.high >= max(b.open, b.close)
        assert b.low <= min(b.open, b.close)
        assert b.volume >= 0


def test_real_minute_blind_box_from_local_30m_cache(tmp_path: Path) -> None:
    repo = _FakeRepo(
        data_dir=tmp_path,
        symbols={"000001.SZ": 200},
        names={"000001.SZ": "平安银行"},
    )
    # Seed isolated 30m parquet cache with 14 trading days * 8 bars/day = 112 bars
    m30_dir = tmp_path / "kline_minute_30m" / "date=2025-06-01"
    m30_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    base_d = date(2025, 5, 12)
    times = [(10, 0), (10, 30), (11, 0), (11, 30), (13, 30), (14, 0), (14, 30), (15, 0)]
    p = 12.0
    for d_off in range(15):
        day = base_d + timedelta(days=d_off)
        for hh, mm in times:
            dt = datetime(day.year, day.month, day.day, hh, mm)
            rows.append(
                {
                    "symbol": "000001.SZ",
                    "datetime": dt,
                    "open": p,
                    "high": p + 0.1,
                    "low": p - 0.1,
                    "close": p + 0.05,
                    "volume": 50000.0,
                }
            )
            p += 0.02
    pl.DataFrame(rows).write_parquet(m30_dir / "part.parquet")

    payload = draw_real_minute_blind_box(
        repo,
        capset=None,
        bar_interval="30m",
        exclude_keys=set(),
        rng=random.Random(7),
    )
    assert payload.data_source == "real"
    assert payload.bar_interval == "30m"
    assert payload.reveal.symbol == "000001.SZ"
    assert len(payload.bars) >= 96
    assert len(payload.daily_context) > 0
    dumped = payload.bars[0].model_dump()
    assert "date" not in dumped
    assert "datetime" not in dumped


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
        "minute_local_count": 0,
        "minute_30m_count": 0,
        "minute_simulated_count": len(SIMULATED_MINUTE_SCENARIO_CONFIGS),
        "minute_live_available": True,
        "watchlist_count": 0,
        "holdings_count": 0,
    }

    bad_create = client.post("/api/custom/kline-training/sessions", json={"title": "   "})
    assert bad_create.status_code == 422

    # Simulated 5m blind-box endpoint
    sim_min_res = client.post(
        "/api/custom/kline-training/blind-box",
        json={"data_source": "simulated", "bar_interval": "5m", "exclude_keys": []},
    )
    assert sim_min_res.status_code == 200
    sim_box = sim_min_res.json()
    assert sim_box["bar_interval"] == "5m"
    assert len(sim_box["daily_context"]) == 60
    assert sim_box["bars"][0]["hhmm"] is not None

    create_res = client.post(
        "/api/custom/kline-training/sessions",
        json={
            "title": "布林带回踩验证",
            "description": "触及下轨试仓",
            "planned_rounds": 3,
            "initial_cash": 100000,
            "data_source": "real",
            "bar_interval": "1d",
            "trading_mode": "t1",
            "default_normalize": True,
            "default_indicators": {"ma": False, "vwap": True, "boll": True, "vol": True, "macd": True},
        },
    )
    assert create_res.status_code == 200
    session_id = create_res.json()["id"]

    box_res = client.post(
        "/api/custom/kline-training/blind-box",
        json={"data_source": "real", "bar_interval": "1d", "exclude_keys": []},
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
        json={"data_source": "real", "bar_interval": "1d", "exclude_keys": []},
    )
    assert no_data.status_code == 422


def test_phase_c_pools_scenario_filters_and_journal_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import journal as journal_svc

    monkeypatch.setattr(journal_svc, "_store_path", lambda: tmp_path / "user_data" / "trading_journal.json")

    repo = _FakeRepo(
        data_dir=tmp_path,
        symbols={"000001.SZ": 200, "518880.SH": 200},
        etf_symbols={"518880.SH"},
        names={"000001.SZ": "平安银行", "518880.SH": "黄金ETF华安"},
    )
    client = _build_test_client(tmp_path, repo)

    # Empty watchlist / holdings return clear 422
    wl_empty = client.post(
        "/api/custom/kline-training/blind-box",
        json={"data_source": "real", "bar_interval": "1d", "symbol_pool": "watchlist"},
    )
    assert wl_empty.status_code == 422
    hl_empty = client.post(
        "/api/custom/kline-training/blind-box",
        json={"data_source": "real", "bar_interval": "1d", "symbol_pool": "holdings"},
    )
    assert hl_empty.status_code == 422

    # Seed watchlist parquet & lots/closed_trades
    user_dir = tmp_path / "user_data"
    user_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"symbol": ["518880.SH"]}).write_parquet(user_dir / "watchlist.parquet")
    lots_dir = user_dir / "lots"
    lots_dir.mkdir(parents=True, exist_ok=True)
    (lots_dir / "lot_1.json").write_text(
        json.dumps({"id": "lot_1", "symbol": "000001.SZ", "name": "平安银行", "shares": 100, "cost_price": 10.0}),
        encoding="utf-8",
    )

    st = client.get("/api/custom/kline-training/status").json()
    assert st["watchlist_count"] == 1
    assert st["holdings_count"] == 1

    # Simulated scenario filter returns targeted script note
    sim_res = client.post(
        "/api/custom/kline-training/blind-box",
        json={
            "data_source": "simulated",
            "bar_interval": "5m",
            "scenario_filter": "sharp_drop_rebound",
        },
    )
    assert sim_res.status_code == 200
    assert "急跌承接" in (sim_res.json().get("source_note") or "")

    # Real daily draw from watchlist ETF with scenario filter
    wl_box = client.post(
        "/api/custom/kline-training/blind-box",
        json={
            "data_source": "real",
            "bar_interval": "1d",
            "symbol_pool": "watchlist",
            "scenario_filter": "breakout_pullback",
        },
    )
    assert wl_box.status_code == 200
    assert wl_box.json()["reveal"]["symbol"] == "518880.SH"
    assert "自选池" in (wl_box.json().get("source_note") or "")

    # Seed an existing journal note to confirm non-destructive append
    journal_svc.upsert_entry(
        "2026-12-26",
        {
            "title": "原复盘",
            "sections": {"lessons": "原有教训保留"},
            "behavior_tags": ["分批建仓"],
            "trade_notes": [],
        },
    )

    sess = client.post(
        "/api/custom/kline-training/sessions",
        json={
            "title": "专项回踩验证",
            "data_source": "real",
            "bar_interval": "5m",
            "trading_mode": "t1",
            "symbol_pool": "holdings",
            "scenario_filter": "breakout_pullback",
        },
    ).json()
    client.post(
        f"/api/custom/kline-training/sessions/{sess['id']}/rounds",
        json={
            "round_num": 1,
            "data_source": "real",
            "bar_interval": "5m",
            "trading_mode": "t1",
            "scenario_key": "real:000001.SZ:5m:2026-12-22:2026-12-25",
            "blind_box_label": "A股 5m 盲盒 #9999",
            "reveal_title": "平安银行 (000001.SZ)",
            "symbol": "000001.SZ",
            "stock_name": "平安银行",
            "start_equity": 100000,
            "end_equity": 103200,
            "strat_ret": 3.2,
            "bench_ret": 1.1,
            "win_rate": 100,
            "trade_count": 2,
            "max_dd": 0.9,
            "payoff_ratio": 2.1,
            "stop_loss_hits": 1,
            "tag_stats": {"情绪追高": {"count": 1, "wins": 0, "total_pnl": -100.0, "avg_ret_pct": -0.5}},
        },
    )

    exp1 = client.post(
        f"/api/custom/kline-training/sessions/{sess['id']}/export-journal",
        json={"round_num": 1, "trade_date": "2026-12-26", "insights": ["严守止损控制回撤"]},
    )
    assert exp1.status_code == 200
    assert exp1.json()["already_synced"] is False
    assert exp1.json()["trade_notes_added"] == 1
    assert "追高FOMO" in exp1.json()["added_tags"]
    assert "严守止损" in exp1.json()["added_tags"]

    entry = journal_svc.get_entry("2026-12-26")
    assert entry is not None
    assert "原有教训保留" in entry["sections"]["lessons"]
    assert "专项回踩验证" in entry["sections"]["lessons"]
    assert "分批建仓" in entry["behavior_tags"]
    assert len(entry["trade_notes"]) == 1

    # Second call is idempotent
    exp2 = client.post(
        f"/api/custom/kline-training/sessions/{sess['id']}/export-journal",
        json={"round_num": 1, "trade_date": "2026-12-26"},
    )
    assert exp2.status_code == 200
    assert exp2.json()["already_synced"] is True
