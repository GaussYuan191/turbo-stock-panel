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
