"""The IPO-age META gate operates on the signal date, not on the loaded window."""
from datetime import date, datetime
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from app.backtest.engine import BacktestEngine
from app.backtest.matrix import (
    RealtimeMarketDataMatrix,
    attach_matrix_listing_dates,
    build_basic_filter_mask,
    build_market_data_matrix,
    slice_market_data_matrix,
)
from app.backtest.pit_universe import get_pit_universe_summary
from app.services.screener import _join_instruments
from app.strategy.engine import StrategyEngine

FILTER = {"exclude_new_days": 60}
SYMBOLS = ["600001.SH", "600002.SH", "600003.SH", "600004.SH"]
FRIDAY, MONDAY, TUESDAY = date(2024, 3, 1), date(2024, 3, 4), date(2024, 3, 5)


def _panel(days):
    return pl.DataFrame({
        "symbol": SYMBOLS * len(days),
        "name": ["测试股"] * len(SYMBOLS) * len(days),
        "date": [d for d in days for _ in SYMBOLS],
        "open": [10.0] * len(SYMBOLS) * len(days),
        "high": [10.2] * len(SYMBOLS) * len(days),
        "low": [9.8] * len(SYMBOLS) * len(days),
        "close": [10.0] * len(SYMBOLS) * len(days),
        "volume": [100] * len(SYMBOLS) * len(days),
    })


def _instruments():
    # Jan 4 to Mar 4 (leap year) = 60 calendar days. The weekend counts.
    return pl.DataFrame({
        "symbol": SYMBOLS,
        "listing_date": ["2000-01-01", "2024-01-04", None, "2024-03-06"],
    })


def _polars_mask(panel, config=FILTER):
    expr = StrategyEngine._basic_filter_expr(panel, config)
    return panel.select(expr.alias("hit")).to_series().to_list() if expr is not None else [True] * panel.height


def test_listing_age_natural_days_and_unknown_match_in_both_engines():
    panel = _join_instruments(_panel([FRIDAY, MONDAY, TUESDAY]), _instruments())
    expected = [
        [True, False, False, False],
        [True, True, False, False],
        [True, True, False, False],
    ]
    encoded = build_market_data_matrix(panel)
    direct = attach_matrix_listing_dates(build_market_data_matrix(panel.drop("listing_date")), _instruments())
    assert build_basic_filter_mask(encoded, FILTER).tolist() == expected
    assert build_basic_filter_mask(direct, FILTER).tolist() == expected
    assert _polars_mask(panel) == np.asarray(expected).ravel().tolist()
    assert build_basic_filter_mask(direct, {"exclude_new_days": 0}).all()
    assert build_basic_filter_mask(direct, {"enabled": False, **FILTER}).all()
    assert _polars_mask(panel, {"exclude_new_days": 0}) == [True] * panel.height
    assert "listing_date" not in _panel([MONDAY]).columns


def test_prefix_future_perturbation_and_truncated_window():
    original = _join_instruments(_panel([FRIDAY, MONDAY, TUESDAY]), _instruments())
    prefix = original.filter(pl.col("date") <= MONDAY)
    perturb = original.with_columns(
        pl.when(pl.col("date") == TUESDAY).then(date(2020, 1, 1))
        .otherwise(pl.col("listing_date")).alias("listing_date")
    )
    after = slice_market_data_matrix(build_market_data_matrix(original), 1, 3)
    baseline = build_basic_filter_mask(build_market_data_matrix(original), FILTER)
    for candidate in (prefix, perturb):
        got = build_basic_filter_mask(build_market_data_matrix(candidate), FILTER)
        assert np.array_equal(baseline[:2], got[:2])
        assert _polars_mask(original)[:8] == _polars_mask(candidate)[:8]
    assert np.array_equal(baseline[1:], build_basic_filter_mask(after, FILTER))
    assert _polars_mask(original)[4:8] == _polars_mask(original.filter(pl.col("date") == MONDAY))
    # Existing historical unknowns are never back-filled from a known future row.
    assert build_basic_filter_mask(build_market_data_matrix(perturb), FILTER)[-1, 2]


@pytest.mark.parametrize("dtype", [pl.Date, pl.Datetime, pl.String])
def test_bad_and_conflicting_listing_dates_are_not_admitted(dtype):
    inst = pl.DataFrame({
        "symbol": [SYMBOLS[0], SYMBOLS[0], SYMBOLS[1], SYMBOLS[1], SYMBOLS[2]],
        "listing_date": ["2000-01-01", "2001-01-01", "2020-02-03", "2020-02-03", "not a date"],
    })
    if dtype == pl.Date:
        inst = inst.with_columns(pl.col("listing_date").str.to_date(strict=False))
    elif dtype == pl.Datetime:
        inst = inst.with_columns(pl.col("listing_date").str.to_date(strict=False).cast(pl.Datetime))
    panel = _join_instruments(_panel([MONDAY]), inst)
    assert panel.height == 4
    assert _polars_mask(panel) == [False, True, False, False]
    assert build_basic_filter_mask(attach_matrix_listing_dates(build_market_data_matrix(panel), inst), FILTER).tolist() == [[False, True, False, False]]


def test_live_update_preserves_listing_age_threshold():
    old = _join_instruments(_panel([FRIDAY]), _instruments())
    new = _join_instruments(_panel([MONDAY]), _instruments())
    realtime = RealtimeMarketDataMatrix(old, field_columns=set())
    realtime.update(new)
    uninitialized = RealtimeMarketDataMatrix(old.drop("listing_date"), field_columns=set())
    with pytest.raises(ValueError, match="listing-date metadata changed"):
        uninitialized.update(new)
    assert build_basic_filter_mask(realtime.snapshot(), FILTER).tolist() == [
        [True, False, False, False],
        [True, True, False, False],
    ]
    # Decimal time/date is the same calendar-day gate used by a minute scanner.
    minute = new.with_columns(pl.lit(datetime(2024, 3, 4, 9, 31)).alias("datetime")).drop("date")
    assert _polars_mask(minute) == [True, True, False, False]
    assert build_basic_filter_mask(build_market_data_matrix(minute), FILTER).tolist() == [[True, True, False, False]]


def test_actual_backtest_attachment_and_missing_evidence(tmp_path, caplog):
    market = build_market_data_matrix(_panel([MONDAY]))
    engine = BacktestEngine(SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path)))
    merged = engine._attach_market_fields(market, SimpleNamespace(), set(), _instruments())
    assert build_basic_filter_mask(merged, FILTER).tolist() == [[True, True, False, False]]
    # Missing schema: legacy compatibility is explicit; it is never proof of a pass.
    assert build_basic_filter_mask(market, FILTER).all()
    assert _polars_mask(_panel([MONDAY])) == [True] * 4
    assert "exclude_new_days 未执行" in caplog.text
    summary = get_pit_universe_summary(tmp_path)
    assert summary["listing_age_evidence_scope"] == "missing_master"
    (tmp_path / "instruments").mkdir()
    _instruments().write_parquet(tmp_path / "instruments" / "instruments.parquet")
    summary = get_pit_universe_summary(tmp_path)
    assert summary["listing_age_evidence_scope"] == "current_master_only"
    assert summary["listing_master_symbols"] == 4
    assert summary["listing_master_known_dates"] == 3
    assert "未独立验证" in summary["listing_age_evidence_note"]


def test_daily_snapshot_and_polars_feature_loader_gate(tmp_path):
    panel = _panel([FRIDAY, MONDAY]).with_columns(
        pl.lit(False).alias("signal_limit_up"), pl.lit(False).alias("signal_limit_down"),
    )
    instruments = _instruments().with_columns(
        pl.lit("测试股").alias("name"), pl.lit(1e8).alias("float_shares"),
    )
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_instruments_asset=lambda _: instruments,
    )
    snapshot = SimpleNamespace(read_panel=lambda *_: panel)
    engine = BacktestEngine(repo, snapshot=snapshot)
    plan = SimpleNamespace(
        execution_backend="matrix_native",
        base_columns=frozenset({"date", "symbol", "open", "high", "low", "close", "volume"}),
        instrument_columns=frozenset({"name"}),
        matrix_columns=frozenset(),
        signal_columns=frozenset({"signal_limit_up", "signal_limit_down"}),
    )
    expected = [[True, False, False, False], [True, True, False, False]]
    market = engine.load_market_data_matrix_for_backtest(None, FRIDAY, MONDAY, plan)
    assert build_basic_filter_mask(market, FILTER).tolist() == expected
    # Exercise the shared feature-preparation path for normal Polars panel backtests.
    prepared = engine._prepare_panel_features(
        panel, plan, instruments, None, None,
    )
    actual = prepared.sort(["date", "symbol"])
    assert _polars_mask(actual) == np.asarray(expected).ravel().tolist()


def test_all_null_listing_date_degrades_with_warning_instead_of_zeroing_market(caplog):
    """整表 listing_date 全为空时应记警告并跳过过滤，而非把 100% 全市场过滤成 0 信号；部分为空仍严格拒绝。"""
    all_null_inst = pl.DataFrame({
        "symbol": SYMBOLS,
        "listing_date": pl.Series([None] * len(SYMBOLS), dtype=pl.String),
    })
    panel = _join_instruments(_panel([MONDAY]), all_null_inst)
    caplog.clear()
    assert _polars_mask(panel) == [True] * len(SYMBOLS)
    assert "exclude_new_days 未执行" in caplog.text

    caplog.clear()
    market = attach_matrix_listing_dates(build_market_data_matrix(_panel([MONDAY])), all_null_inst)
    assert build_basic_filter_mask(market, FILTER).all()
    assert "exclude_new_days 未执行" in caplog.text

    # 只要维表里至少有 1 条有效上市日期，未知个股仍必须严格拒绝
    partial_inst = pl.DataFrame({
        "symbol": SYMBOLS,
        "listing_date": ["2000-01-01", None, None, None],
    })
    partial_panel = _join_instruments(_panel([MONDAY]), partial_inst)
    assert _polars_mask(partial_panel) == [True, False, False, False]
    partial_market = attach_matrix_listing_dates(build_market_data_matrix(_panel([MONDAY])), partial_inst)
    assert build_basic_filter_mask(partial_market, FILTER).tolist() == [[True, False, False, False]]
