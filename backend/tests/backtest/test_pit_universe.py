"""历史点时（Point-in-Time）ST 掩码与研究复权基准测试。"""
from __future__ import annotations

from datetime import date

import numpy as np
import polars as pl

from app.backtest.pit_universe import (
    attach_pit_st_column,
    build_pit_st_matrix,
    get_pit_universe_summary,
    load_st_history,
    resolve_research_price_basis,
    save_delisted_instruments,
    save_st_history,
)


def test_pit_st_matrix_respects_intervals_and_fallback(tmp_path):
    save_st_history(
        tmp_path,
        [
            # 000001.SZ 仅在 2024-01-02 ~ 2024-01-03 为 ST，其余时间正常
            {"symbol": "000001.SZ", "start_date": "2024-01-02", "end_date": "2024-01-03", "is_st": True},
        ],
    )
    st_df = load_st_history(tmp_path)
    dates = ("2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04")
    symbols = ("000001.SZ", "000002.SZ", "000003.SZ")
    # 000001.SZ 当前名称是 *ST 平安，但在历史非 ST 日不应被过滤；000002.SZ 无记录回退静态 ST 名
    names = ("*ST平安", "ST万科", "正常股")

    mask = build_pit_st_matrix(dates, symbols, names, st_df)
    assert mask is not None
    assert mask.shape == (4, 3)
    assert mask[:, 0].tolist() == [False, True, True, False]
    assert mask[:, 1].tolist() == [True, True, True, True]
    assert mask[:, 2].tolist() == [False, False, False, False]
    assert not mask.flags.writeable


def test_attach_pit_st_column_polars(tmp_path):
    save_st_history(
        tmp_path,
        [{"symbol": "600001.SH", "start_date": "2024-01-02", "end_date": "2024-01-03", "is_st": True}],
    )
    st_df = load_st_history(tmp_path)
    panel = pl.DataFrame({
        "symbol": ["600001.SH", "600001.SH", "600001.SH", "600002.SH"],
        "name": ["*ST测试", "*ST测试", "*ST测试", "ST回退"],
        "date": [date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 4), date(2024, 1, 1)],
        "close": [10.0, 10.1, 10.2, 5.0],
    })
    out = attach_pit_st_column(panel, st_df)
    assert "_pit_is_st" in out.columns
    assert out["_pit_is_st"].to_list() == [False, True, False, True]


def test_summary_and_research_basis_fallback(tmp_path):
    save_delisted_instruments(
        tmp_path,
        [{"symbol": "000999.SZ", "name": "退市示例", "last_trade_date": "2023-06-01"}],
    )
    summary = get_pit_universe_summary(tmp_path)
    assert summary["delisted_count"] == 1
    assert summary["st_mask_mode"] == "static_fallback"
    basis = resolve_research_price_basis(tmp_path)
    assert basis["recommended_basis"] in ("dynamic", "hfq")
    assert isinstance(basis["dynamic_available"], bool)
    assert np.isfinite(summary["st_history_rows"])


def test_st_observations_do_not_rewrite_history_or_override_better_sources(tmp_path):
    symbol = "000011.SZ"
    save_st_history(tmp_path, [
        {"symbol": symbol, "start_date": "2010-01-01", "is_st": True, "source": "current_snapshot"},
        {"symbol": symbol, "start_date": "2024-01-03", "end_date": "2024-01-05", "is_st": False, "source": "official"},
        {"symbol": symbol, "start_date": "2024-01-04", "end_date": "2024-01-06", "is_st": True, "source": "imported"},
        {"symbol": symbol, "start_date": "2024-01-05", "end_date": "2024-01-05", "is_st": True, "source": "observed_date"},
        {"symbol": symbol, "start_date": "2024-01-08", "end_date": "2024-01-08", "is_st": True, "source": "observed_date"},
    ])
    dates = [date(2024, 1, d) for d in (2, 3, 4, 5, 6, 7, 8, 9)]
    history = load_st_history(tmp_path)
    expected = [False, False, False, False, True, False, True, False]
    panel = pl.DataFrame({"date": dates, "symbol": [symbol] * len(dates), "name": ["*ST如今"] * len(dates)})
    for h in (history, history.reverse()):
        mask = build_pit_st_matrix([d.isoformat() for d in dates], [symbol], ["*ST如今"], h)
        assert mask is not None and mask[:, 0].tolist() == expected
        assert attach_pit_st_column(panel, h)["_pit_is_st"].to_list() == expected
    summary = get_pit_universe_summary(tmp_path)
    assert summary["st_evidence_scope"] == "partial_intervals"
    assert summary["st_observed_rows"] == 2
    assert summary["st_legacy_unverified_rows"] == 1


def test_scanned_st_is_only_a_dated_observation_and_repeat_is_idempotent(tmp_path, monkeypatch):
    from app.backtest import pit_universe as pit
    from app.tickflow.repository import enriched_dirname

    today = date(2026, 12, 25)
    monkeypatch.setattr(pit, "cn_today", lambda: today)
    symbol = "000021.SZ"
    inst = tmp_path / "instruments"
    bars = tmp_path / enriched_dirname("stock")
    inst.mkdir()
    bars.mkdir()
    pl.DataFrame({"symbol": [symbol], "name": ["ST今日"], "listing_date": [date(2010, 1, 1)]}).write_parquet(inst / "instruments.parquet")
    pl.DataFrame({"symbol": [symbol], "date": [date(2026, 12, 18)]}).write_parquet(bars / "sample.parquet")
    assert pit.scan_local_pit_universe(tmp_path)["st_snapshot_added"] == 1
    assert pit.scan_local_pit_universe(tmp_path)["st_snapshot_added"] == 0
    history = load_st_history(tmp_path)
    obs = history.row(0, named=True)
    assert (obs["start_date"], obs["end_date"], obs["source"]) == (today, today, "observed_date")
    summary = get_pit_universe_summary(tmp_path)
    assert summary["st_evidence_scope"] == "observed_dates_only"
    assert summary["st_mask_mode"] != "pit_interval"
    mask = build_pit_st_matrix(["2026-12-18", "2026-12-25", "2026-12-28"], [symbol], ["ST今日"], history)
    assert mask is not None and mask[:, 0].tolist() == [False, True, False]
    # A fresh record whose start/end exactly collide must never erase a higher-quality official correction.
    save_st_history(tmp_path, [{"symbol": symbol, "start_date": today, "end_date": today, "is_st": False, "source": "official"}])
    assert load_st_history(tmp_path).filter(pl.col("source") == "official")["is_st"].to_list() == [False]


def test_legacy_only_snapshot_is_not_proof_of_historical_st(tmp_path):
    save_st_history(tmp_path, [{"symbol": "000011.SZ", "start_date": "2010-01-01", "source": "current_snapshot"}])
    history = load_st_history(tmp_path)
    mask = build_pit_st_matrix(["2016-01-04"], ["000011.SZ", "000012.SZ"], ["*ST旧", "*ST无记录"], history)
    assert mask is not None and mask.tolist() == [[False, True]]
    summary = get_pit_universe_summary(tmp_path)
    assert summary["st_evidence_scope"] == "legacy_unverified"
    assert summary["st_interval_symbols"] == 0


def test_same_day_import_corrections_and_bad_observation_are_not_order_dependent(tmp_path):
    sym = "000016.SZ"
    exact = {"symbol": sym, "start_date": "2024-01-04", "end_date": "2024-01-04"}
    save_st_history(tmp_path, [{**exact, "source": "official", "is_st": False}])
    save_st_history(tmp_path, [{**exact, "source": "imported", "is_st": True}])
    # A correction to the official record should replace its own previous value.
    save_st_history(tmp_path, [{**exact, "source": "official", "is_st": True}])
    save_st_history(tmp_path, [
        {"symbol": sym, "start_date": "2020-01-02", "end_date": None,
         "source": "observed_date", "is_st": True}
    ])
    labels = ["2024-01-03", "2024-01-04", "2024-01-05"]
    history = load_st_history(tmp_path)
    mask = build_pit_st_matrix(labels, [sym], ["ST新名"], history)
    panel = pl.DataFrame({"symbol": [sym] * 3, "date": [date.fromisoformat(x) for x in labels]})
    expected = [False, True, False]
    assert mask is not None and mask[:, 0].tolist() == expected
    assert attach_pit_st_column(panel, history)["_pit_is_st"].to_list() == expected
