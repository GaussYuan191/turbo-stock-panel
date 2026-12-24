"""Phase 2 parity tests: compute_enriched_storage, ReadStore, and single-pass repair."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from app.indicators.pipeline import (
    _select_storage_cols,
    compute_enriched,
    compute_enriched_storage,
    recompute_daily_symbols,
)
from app.tickflow.read_store import ReadStore


def _synthetic_raw() -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    base = date(2026, 1, 2)
    dates = [base + timedelta(days=i) for i in range(15)]
    rows = []
    for sym, p0 in [("000001.SZ", 10.0), ("600000.SH", 20.0), ("300001.SZ", 15.0)]:
        price = p0
        for idx, d in enumerate(dates):
            # Include a halt day (volume=0) for 600000.SH on idx=5
            if sym == "600000.SH" and idx == 5:
                rows.append({
                    "symbol": sym, "date": d,
                    "open": price, "high": price, "low": price, "close": price,
                    "volume": 0.0, "amount": 0.0, "quote_ts": 1700000000000 + idx,
                })
                continue
            # Force limit-up streak on 000001.SZ idx 2..4
            if sym == "000001.SZ" and idx in (2, 3, 4):
                price = round(price * 1.10, 2)
            else:
                price = round(price * (1.0 + (idx % 3 - 1) * 0.01), 2)
            rows.append({
                "symbol": sym, "date": d,
                "open": round(price * 0.99, 2),
                "high": price,
                "low": round(price * 0.98, 2),
                "close": price,
                "volume": 10000.0 + idx * 500.0,
                "amount": (10000.0 + idx * 500.0) * price * 100.0,
                "quote_ts": 1700000000000 + idx,
            })
    raw = pl.DataFrame(rows)
    factors = pl.DataFrame({
        "symbol": ["000001.SZ", "000001.SZ", "600000.SH"],
        "trade_date": [dates[0], dates[7], dates[0]],
        "ex_factor": [1.0, 1.25, 1.0],
    })
    instruments = pl.DataFrame({
        "symbol": ["000001.SZ", "600000.SH", "300001.SZ"],
        "name": ["平安测试", "浦发测试", "创业测试"],
        "float_shares": [1_000_000_000.0, 2_000_000_000.0, 500_000_000.0],
        "limit_up": [0.0, 0.0, 0.0],
        "limit_down": [0.0, 0.0, 0.0],
        "listing_date": [date(2010, 1, 1), date(2010, 1, 1), date(2015, 1, 1)],
        "as_of": [dates[-1], dates[-1], dates[-1]],
    })
    return raw, factors, instruments


def test_compute_enriched_storage_matches_full_pipeline_bit_exact():
    raw, factors, instruments = _synthetic_raw()
    expected = _select_storage_cols(
        compute_enriched(raw, factors=factors, instruments=instruments)
    ).sort(["symbol", "date"])
    actual = compute_enriched_storage(
        raw, factors=factors, instruments=instruments
    ).sort(["symbol", "date"])
    assert actual.columns == expected.columns
    assert actual.shape == expected.shape
    for col in expected.columns:
        assert actual[col].equals(expected[col], null_equal=True), f"mismatch in column {col}"


def test_read_store_hot_ipc_yearly_and_tail_overlay(tmp_path: Path):
    base = date(2025, 12, 30)
    days = [base + timedelta(days=i) for i in range(6)]
    tbl = tmp_path / "kline_daily_enriched"
    for idx, d in enumerate(days[:4]):
        p = tbl / f"date={d.isoformat()}" / "part.parquet"
        p.parent.mkdir(parents=True, exist_ok=True)
        pl.DataFrame({
            "symbol": ["000001.SZ", "600000.SH"],
            "date": [d, d],
            "open": [10.0 + idx, 20.0 + idx],
            "high": [10.5 + idx, 20.5 + idx],
            "low": [9.5 + idx, 19.5 + idx],
            "close": [10.2 + idx, 20.2 + idx],
            "volume": [100.0, 200.0],
            "amount": [1000.0, 4000.0],
            "raw_close": [10.2 + idx, 20.2 + idx],
            "raw_high": [10.5 + idx, 20.5 + idx],
            "raw_low": [9.5 + idx, 19.5 + idx],
            "turnover_rate": [1.0, 2.0],
            "consecutive_limit_ups": pl.Series([0, 0], dtype=pl.UInt32),
            "consecutive_limit_downs": pl.Series([0, 0], dtype=pl.UInt32),
            "quote_ts": [1, 1],
        }).write_parquet(p)

    rs = ReadStore(tmp_path)
    assert rs.build_table("kline_daily_enriched", generation="gen-1")

    # Add a new tail partition after compact build.
    tail_d = days[4]
    tp = tbl / f"date={tail_d.isoformat()}" / "part.parquet"
    tp.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({
        "symbol": ["000001.SZ", "600000.SH"],
        "date": [tail_d, tail_d],
        "open": [99.0, 88.0],
        "high": [99.5, 88.5],
        "low": [98.5, 87.5],
        "close": [99.2, 88.2],
        "volume": [300.0, 400.0],
        "amount": [3000.0, 8000.0],
        "raw_close": [99.2, 88.2],
        "raw_high": [99.5, 88.5],
        "raw_low": [98.5, 87.5],
        "turnover_rate": [1.5, 2.5],
        "consecutive_limit_ups": pl.Series([1, 0], dtype=pl.UInt32),
        "consecutive_limit_downs": pl.Series([0, 0], dtype=pl.UInt32),
        "quote_ts": [2, 2],
    }).write_parquet(tp)

    got = rs.read_enriched(days[0], tail_d, generation="gen-1")
    assert got is not None
    assert got.height == 10
    tail_rows = got.filter(pl.col("date") == tail_d).sort("symbol")
    assert tail_rows["close"].to_list() == [99.2, 88.2]

    # Generation mismatch must fail-closed to None so caller falls back safely.
    assert rs.read_enriched(days[0], tail_d, generation="gen-2") is None


def test_recompute_daily_symbols_publishes_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.services import preferences

    raw, _, instruments = _synthetic_raw()
    daily_root = tmp_path / "kline_daily"
    for d_df in raw.partition_by("date"):
        d = d_df["date"][0]
        p = daily_root / f"date={d.isoformat()}" / "part.parquet"
        p.parent.mkdir(parents=True, exist_ok=True)
        d_df.write_parquet(p)

    monkeypatch.setattr(preferences, "get_enriched_batch_size", lambda: 1)

    calls: list[tuple[list[str], int]] = []

    class _FakeRepo:
        store = type("S", (), {"data_dir": tmp_path})()

        def daily_repair_files(self, asset_type):
            return sorted(str(p) for p in daily_root.rglob("*.parquet"))

        def get_instruments_asset(self, asset_type):
            return instruments

        def replace_enriched_rows(self, asset_type, frame, *, start, symbols, publication):
            calls.append((list(symbols), frame.height))
            return frame.height

        def refresh_view(self, *args, **kwargs):
            pass

        def invalidate_enriched_asset(self, *args, **kwargs):
            pass

    start = raw["date"].max()
    written = recompute_daily_symbols(
        _FakeRepo(), "stock", start=start, symbols=["000001.SZ", "600000.SH", "300001.SZ"]
    )
    assert len(calls) == 1, f"expected single replace_enriched_rows call, got {len(calls)}"
    assert sorted(calls[0][0]) == ["000001.SZ", "300001.SZ", "600000.SH"]
    assert written == 3
