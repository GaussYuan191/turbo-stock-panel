"""Entering/exiting at auction must not peek at a later reopening of the board."""
from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from app.backtest.engine import BacktestEngine, MatcherConfig
from app.backtest.matrix import load_market_data_matrix_from_parquet
from tivelo_backtest.research.auction import auction_states

D = date(2024, 1, 2)


def panel(kind):
    rows = []
    for i in range(8):
        opening = 11.0 if kind == "buy" and i == 1 else 9.0 if kind == "sell" and i == 4 else 10.0
        rows.append(dict(date=D + timedelta(days=i), symbol="000001.SZ",
                         open=opening * 2, high=22.0, low=18.0, close=20.0, volume=8000.,
                         raw_open=opening, limit_up_price=None if kind == "unknown" and i == 1 else 11.,
                         limit_down_price=9., signal_limit_up=False, signal_limit_down=False))
    return pl.DataFrame(rows)


@pytest.mark.parametrize("method", ["simulate_independent_candidates", "simulate_portfolio"])
@pytest.mark.parametrize("kind", ["buy", "sell", "unknown", "clear"])
def test_directional_open_does_not_use_the_later_day(method, kind):
    data = panel(kind)
    result = getattr(BacktestEngine(repo=None), method)(
        data, pl.Series([i == 0 for i in range(8)]), pl.Series([i == 3 for i in range(8)]),
        MatcherConfig(matching="open_t+1", fees_pct=0, slippage_bps=0))
    if kind in ("buy", "unknown"):
        assert not result.trades
    else:
        assert len(result.trades) == 1
        assert result.trades[0].entry_date == (D + timedelta(days=1)).isoformat()
        assert result.trades[0].exit_date == (D + timedelta(days=5 if kind == "sell" else 4)).isoformat()


def test_built_and_projected_mmap_retains_dated_quotes(tmp_path):
    data = panel("buy")
    for day in data["date"]:
        part = tmp_path / "daily" / f"date={day}"
        part.mkdir(parents=True)
        data.filter(pl.col("date") == day).write_parquet(part / "p.parquet")
    for expected in ("built", "exact"):
        market = load_market_data_matrix_from_parquet(
            tmp_path / "daily", D, D + timedelta(days=7), field_columns={"close"},
            cache_root=tmp_path / "cached")
        assert market.cache_status == expected
        buy, sell = auction_states(market.fields, market.open.shape)
        assert int(buy[1, 0]) == 1 and int(sell[1, 0]) == 0


def test_explicit_unknown_never_imputed_from_adjusted_open_or_previous_session():
    buy, sell = auction_states({"limit_up_price": np.array([[11.]]),
                                "limit_down_price": np.array([[9.]])}, (1, 1))
    assert buy[0, 0] == sell[0, 0] == -1
    assert auction_states({}, (1, 1)) == (None, None)
