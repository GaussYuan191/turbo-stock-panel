from datetime import date, datetime, timedelta
from types import SimpleNamespace

import polars as pl
import pytest

from app.custom.research_flow import first_yin, market
from app.custom.research_flow.closing import closing_evidence
from app.services.sector_rotation import build_sector_rotation
from app.tickflow.repository import KlineRepository

DAY = date(2026, 11, 30)


def _tail_bars():
    start = datetime(2026, 11, 30, 14, 30)
    rows = []
    for i in range(31):
        close = 10 + i * 0.004
        rows.append({
            "datetime": start + timedelta(minutes=i), "open": close, "close": close,
            "high": close + 0.001, "low": close - 0.001, "volume": 100,
        })
    return rows


def test_closing_evidence_uses_exact_boundary():
    bars = _tail_bars()
    facts = closing_evidence(bars, 9.9)
    assert facts["baseline"] == 10
    assert facts["tier"] == "active"
    assert facts["final_bar"]
    assert facts["dimensions"]["volume"] is None
    incomplete = closing_evidence(bars[1:-1], 9.9)
    assert incomplete["tier"] == "insufficient"
    assert incomplete["baseline"] is None
    assert incomplete["tail_return"] is None
    assert not incomplete["final_bar"]


def test_first_yin_first_crossing_wins_and_equal_is_not_crossing():
    sessions = [DAY + timedelta(days=i) for i in range(4)]
    initial, next_day, third, fourth = sessions
    peak = {"date": DAY - timedelta(days=3), "consecutive_limit_ups": 4, "turnover_rate": 12.0}
    bars = {
        initial: {"consecutive_limit_ups": 0, "open": 10.5, "close": 10.2, "high": 11.0, "low": 10.0, "turnover_rate": 18.0},
        next_day: {"close": 11.0},
        third: {"close": 11.1},
        fourth: {"close": 9.5},
    }
    waiting = first_yin.first_yin_event(peak, sessions[:2], bars)
    assert waiting["state"] == "waiting"
    assert waiting["yin"] and waiting["turnover_ratio"] == 1.5
    result = first_yin.first_yin_event(peak, sessions, bars)
    assert result["state"] == "confirmed" and result["result_date"] == third.isoformat()
    assert first_yin.first_yin_event(peak, sessions, {**bars, next_day: {"close": 9.9}})["state"] == "failed"
    assert first_yin.first_yin_event(peak, sessions, {**bars, next_day: {}})["state"] == "insufficient"
    assert first_yin.first_yin_event(peak, sessions, {**bars, third: {"close": 10}, fourth: {"close": 11}})["result_date"] == fourth.isoformat()
    assert first_yin.first_yin_event(peak, sessions, {initial: {"consecutive_limit_ups": 5}}) is None


def test_first_yin_enhanced_trader_fields():
    sessions = [DAY + timedelta(days=i) for i in range(4)]
    initial, next_day, third, fourth = sessions
    peak = {"date": DAY - timedelta(days=1), "consecutive_limit_ups": 4, "close": 10.0, "high": 10.0, "low": 9.5, "turnover_rate": 10.0}
    bars = {
        initial: {"consecutive_limit_ups": 0, "open": 10.6, "close": 10.2, "high": 10.8, "low": 9.6, "turnover_rate": 7.5},
        next_day: {"close": 10.4},
        third: {"close": 10.6},
        fourth: {"close": 10.9},
    }
    res = first_yin.first_yin_event(peak, sessions, bars)
    assert res["divergence_change"] == pytest.approx(0.02)
    assert res["amplitude"] == pytest.approx(0.12)
    assert res["volume_pattern"] == "shrink"
    assert res["dist_to_confirm"] == pytest.approx((10.8 - 10.9) / 10.9)
    assert res["dist_to_failure"] == pytest.approx((10.9 - 9.6) / 10.9)
    assert len(res["daily_closes"]) == 5
    assert res["daily_closes"][0]["date"] == peak["date"].isoformat()


def test_first_yin_replay_uses_market_calendar_and_expires_old_events(monkeypatch):
    sessions = [DAY + timedelta(days=offset) for offset in range(7)]
    # A missing market-wide stock partition still counts toward the repair
    # window if the benchmark confirms that the market traded that day.
    frame = pl.DataFrame([
        {"symbol": symbol, "date": session, "open": 10.0, "close": 10.5, "high": 11.0, "low": 10.0,
         "consecutive_limit_ups": 3 if offset == peak else 0}
        for symbol, peak in [("000001.SZ", 0), ("000002.SZ", 3)]
        for offset, session in enumerate(sessions) if offset != 5
    ])
    benchmark = pl.DataFrame({"date": sessions})
    repo = SimpleNamespace(
        get_persisted_enriched_range=lambda *args, **kwargs: frame,
        get_index_daily=lambda *args, **kwargs: benchmark,
        get_name_map=lambda symbols: {},
    )
    concepts = pl.DataFrame({"_sym_up": ["000002"], "concept": ["测试题材"]})
    monkeypatch.setattr(first_yin, "_load_concept_map_df", lambda _: (concepts, 1))
    result = first_yin._read_first_yin(repo, sessions[-1], exact=True)
    assert [(item["symbol"], item["state"]) for item in result["items"]] == [("000002.SZ", "insufficient")]
    assert result["items"][0]["themes"] == ["测试题材"]
    assert result["trading_dates"] == [day.isoformat() for day in sessions]


def test_persisted_window_works_without_live_history_and_rejects_changed_generation(tmp_path):
    part = tmp_path / "kline_daily_enriched" / f"date={DAY}"
    part.mkdir(parents=True)
    pl.DataFrame({"date": [DAY], "consecutive_limit_ups": pl.Series([3], dtype=pl.UInt32)}).write_parquet(part / "part.parquet")
    repo = KlineRepository.__new__(KlineRepository)
    repo.store = SimpleNamespace(data_dir=tmp_path)
    repo._assert_daily_usable = lambda **kwargs: None
    versions = iter((1, 1, 1, 2))
    repo.get_enriched_generation_snapshot = lambda _: SimpleNamespace(through=lambda end: next(versions))
    columns = ["date", "consecutive_limit_ups"]
    assert repo.get_persisted_enriched_range(DAY, DAY, columns).to_dicts() == [{"date": DAY, "consecutive_limit_ups": 3}]
    assert repo.get_persisted_enriched_range(DAY, DAY, columns) is None


def test_explicit_minute_day_never_uses_latest_partition(tmp_path):
    last = tmp_path / "kline_minute" / f"date={DAY}"
    last.mkdir(parents=True)
    pl.DataFrame({"symbol": ["000001.SZ"]}).write_parquet(last / "part.parquet")
    repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    selected = DAY - timedelta(days=3)
    observed = build_sector_rotation(repo, trade_date=selected, kind="industry", all_industries=True)
    assert observed["status"] == "no_data"
    assert observed["reason"] == "minute_missing"
    assert observed["date"] == selected.isoformat()


def test_industry_daily_facts_are_same_day_and_deduplicate_codes(monkeypatch):
    mapping = pl.DataFrame({"_sym_up": ["000001.SZ", "000001"], "industry": ["金融", "金融"]})
    monkeypatch.setattr(market, "_load_concept_map_df", lambda *_: (mapping, 1))
    monkeypatch.setattr(market.sector_rotation, "build_sector_rotation", lambda *_, **__: {"status": "no_data"})
    frame = pl.DataFrame({"date": [DAY, DAY + timedelta(days=1)], "symbol": ["000001.SZ"] * 2, "change_pct": [0.02, -0.08]})
    snapshot = market._read_market_session(SimpleNamespace(get_enriched_range=lambda *_, **__: frame), DAY)
    assert snapshot["industries"] == [
        {"name": "金融", "members": 1, "minute_members": 0, "daily": {"change": 0.02, "up": 1, "covered": 1}, "curve": []},
    ]
