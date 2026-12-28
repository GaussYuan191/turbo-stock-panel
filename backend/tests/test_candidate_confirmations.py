"""Candidate filters must be opt-in and preserve existing signal semantics."""
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from app.backtest.matrix import build_market_data_matrix
from app.strategy.engine import StrategyEngine


@pytest.fixture(scope="module")
def engine():
    return StrategyEngine(strategy_dirs=[Path(__file__).resolve().parents[1] / "app/strategy/builtin"])


def market(**changes):
    data = []
    for i in range(4):
        for j, symbol in enumerate(["000001.SZ", "000002.SZ", "000003.SZ"]):
            row = dict(
                date=date(2025, 1, 2) + timedelta(days=i), symbol=symbol, listing_date=date(2020, 1, 1),
                close=10., open=9., high=11., low=8., volume=100., raw_close=10.,
                high_60d=9., ma5=10., ma20=9., ma60=8., boll_upper=9.5,
                change_pct=0.03, vol_ratio_5d=3., rsi_14=24., limit_up_count_60d=4.,
                total_shares=(1+j)*1e8, float_shares=(1+j)*1e8, amount_mean_20d=1.,
                turnover_mean_20d=1.+j, turn_corr_20d=j/10., log_float_mv=20.+j,
                pb_latest=1.+j, pe_ttm=10.+j, ep_ttm=1/(10.+j), roe_latest=4.,
                revenue_yoy_latest=1., net_income_yoy_latest=1., annual_vol_20d=0.2,
            )
            for key, values in changes.items():
                row[key] = values(i, j) if callable(values) else values[j]
            data.append(row)
    panel = pl.DataFrame(data)
    return build_market_data_matrix(panel, field_columns=set(panel.columns))


def pair(engine, sid, key, data, **extra):
    strategy = engine.get(sid)
    assert next(p["default"] for p in strategy.meta["params"] if p["id"] == key) is False
    params = {"use_market_regime": False, **extra}
    compute = strategy.matrix_strategy.compute_signals
    baseline = compute(data, params)
    disabled = compute(data, {**params, key: False})
    np.testing.assert_array_equal(baseline.entry, disabled.entry)
    np.testing.assert_array_equal(baseline.exit, disabled.exit)
    return baseline, compute(data, {**params, key: True})


@pytest.mark.parametrize("sid", ["boll_breakout", "breakout_new_high_60d", "trend_breakout"])
def test_strong_close_requires_range_and_handles_boundary(engine, sid):
    data = market(high=[11., 12., 10.], low=[8., 8., 10.], boll_upper=lambda i, _: 11. if i < 3 else 9.5)
    old, new = pair(engine, sid, "confirm_close", data)
    assert old.entry[-1].tolist() == [1, 1, 1]
    assert new.entry[-1].tolist() == [1, 0, 0]
    np.testing.assert_array_equal(old.exit, new.exit)


def test_reversal_needs_higher_low_and_close(engine):
    data = market(low=lambda i, j: 8. if i < 3 else [8.5, 7., 8.5][j],
                  close=lambda i, j: 10. if i < 3 else [10.5, 10.5, 9.5][j])
    old, new = pair(engine, "oversold_bounce", "confirm_reversal", data)
    assert old.entry[-1].tolist() == [1, 1, 1]
    assert new.entry[-1].tolist() == [1, 0, 0]
    assert not new.entry[0].any()
    np.testing.assert_array_equal(old.exit, new.exit)


def test_pullback_needs_trend_and_non_falling_ma(engine):
    data = market(vol_ratio_5d=[1.] * 3, ma60=[8., 9.5, 8.],
                  ma20=lambda i, j: 9.5 if i == 0 and j == 2 else 9.)
    old, new = pair(engine, "quant_watch_resonance", "confirm_pullback", data)
    assert old.entry[-1].tolist() == [1, 1, 1]
    assert new.entry[-1].tolist() == [1, 0, 0]
    np.testing.assert_array_equal(old.exit, new.exit)


@pytest.mark.parametrize("sid", ["vq_small_cap_low_price", "vq_small_cap_rotation",
                                 "vq_low_turnover_20d", "vq_price_turn_divergence"])
def test_rank_risk_is_an_equal_weight_term_and_missing_does_not_rank(engine, sid):
    data = market(annual_vol_20d=[np.nan, 0.3, 0.2])
    old, new = pair(engine, sid, "rank_low_vol", data, top_n=1, keep_n=2)
    assert old.entry[0].tolist() == [1, 0, 0]
    assert new.entry[0].tolist() == [0, 1, 0]
    assert new.exit[0, 0]
    assert new.score[0, 1] < 100


def test_double_growth_excludes_zero_and_missing_and_keeps_stricter_floor(engine):
    data = market(revenue_yoy_latest=[0., 2., 3.], net_income_yoy_latest=[1., np.nan, 1.])
    old, new = pair(engine, "vq_small_cap_profitable", "require_double_growth", data)
    assert old.entry[0].tolist() == [1, 1, 1]
    assert new.entry[0].tolist() == [0, 0, 1]
    _, stricter = pair(engine, "vq_small_cap_profitable", "require_double_growth", data, min_profit_yoy=2.)
    assert not stricter.entry.any()


@pytest.mark.parametrize("sid", ["vq_positive_roe_low_pb", "vq_value_ep_bp"])
def test_value_requires_available_ma_before_ranking(engine, sid):
    data = market(ma60=[11., np.nan, 10.])
    old, new = pair(engine, sid, "require_ma60", data, top_n=1, keep_n=1)
    assert old.entry[0].tolist() == [1, 0, 0]
    assert new.entry[0].tolist() == [0, 0, 1]
    assert engine.get(sid).matrix_strategy.required_warmup_bars({"require_ma60": True}) >= 60
