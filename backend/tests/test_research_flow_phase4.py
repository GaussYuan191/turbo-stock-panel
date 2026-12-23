from datetime import date, timedelta
from types import SimpleNamespace

import polars as pl
import pytest

from app.custom.research_flow import resonance, short_term
from app.data_providers.base import ProviderRequestError
from app.plugins.public_cn.minute_closes import fetch_minute_closes

DAY = date(2026, 11, 30)


def _public_response(*rows):
    return {
        "code": 0, "data": {"sh000300": {"data": [
            {"date": "20261201", "data": ["0930 4109.5 123 456"]},
            {"date": "20261130", "data": list(rows)},
        ]}},
    }


def test_public_benchmark_uses_requested_day_and_trading_minutes():
    def get(*args):
        return SimpleNamespace(json=lambda: _public_response(
            "0930 4051.88 123 456", "1201 4080 800 900", "1300 4098.18 800 900", "1500 4114.32 1000 1200",
            "1530 4114.32 1000 1200",
        ))

    result = fetch_minute_closes(get, "sh000300", DAY)
    assert result["available_dates"] == ["2026-11-30", "2026-12-01"]
    assert result["rows"] == [
        {"datetime": "2026-11-30T09:30:00", "close": 4051.88},
        {"datetime": "2026-11-30T13:00:00", "close": 4098.18},
        {"datetime": "2026-11-30T15:00:00", "close": 4114.32},
    ]
    assert fetch_minute_closes(get, "sh000300", DAY - timedelta(days=1))["rows"] == []
    with pytest.raises(ProviderRequestError):
        fetch_minute_closes(
            lambda *args: SimpleNamespace(json=lambda: _public_response("0930 0", "0930 4000")), "sh000300", DAY,
        )


def test_benchmark_acquire_retains_full_snapshot_when_provider_returns_no_data(tmp_path, monkeypatch):
    provider = SimpleNamespace()
    stamp = resonance.kline_sync.MinuteSourceStamp(tmp_path, "public_cn", b"test")
    monkeypatch.setattr(resonance.kline_sync, "minute_source_stamp", lambda: stamp)
    monkeypatch.setattr(resonance.custom, "provider_has_dataset", lambda *_: True)
    monkeypatch.setattr(resonance.custom, "get_provider", lambda _: provider)
    rows = [{"datetime": "2026-11-30T09:30:00", "close": 4051.88}]
    provider.get_recent_minute_closes = lambda *_: {"source": "公开分时", "rows": rows, "available_dates": [DAY.isoformat()]}
    result = resonance.acquire_benchmark(tmp_path, "000300.SH", DAY, None)
    assert result["status"] == "acquired"
    assert resonance.read_benchmark(tmp_path, "000300.SH", DAY)["rows"] == rows
    provider.get_recent_minute_closes = lambda *_: {"source": "公开分时", "rows": [], "available_dates": []}
    assert resonance.acquire_benchmark(tmp_path, "000300.SH", DAY, None)["status"] == "unavailable"
    assert resonance.read_benchmark(tmp_path, "000300.SH", DAY)["rows"] == rows
    assert resonance.read_benchmark(tmp_path, "000300.SH", DAY + timedelta(days=1))["rows"] == []


def test_sector_direction_does_not_treat_missing_amount_as_zero(monkeypatch, tmp_path):
    bars = pl.DataFrame({
        "date": [DAY - timedelta(days=3), DAY] * 3,
        "symbol": ["000001.SZ"] * 2 + ["000002.SZ"] * 2 + ["000003.SZ"] * 2,
        "close": [10.0, 11.0, 20.0, 19.0, 30.0, 33.0],
        "amount": [200.0, 400.0, 200.0, 250.0, None, None],
    })
    mapping = pl.DataFrame({"_sym_up": ["000001", "000002", "000003"], "industry": ["金融", "金融", "工业"]})
    monkeypatch.setattr(short_term, "_load_concept_map_df", lambda repo, kind: (mapping, 2))
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_persisted_enriched_range=lambda *args: bars,
        get_name_map=lambda symbols: {symbol: "金融龙头" for symbol in symbols if symbol == "000001.SZ"},
    )
    sector, missing = short_term.sector_direction(repo, "industry", DAY)["items"]
    assert sector["direction"] == 150.0 and sector["turnover"] == 650.0 and sector["up"] == 1
    assert sector["leader"] == "000001.SZ" and sector["leader_name"] == "金融龙头"
    assert missing["direction"] is None and missing["amount_covered"] == 0 and missing["covered"] == 1
