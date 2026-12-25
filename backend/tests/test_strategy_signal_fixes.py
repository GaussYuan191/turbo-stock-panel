"""Regression tests for trader-audit fixes to builtin strategy signals."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl

from app.backtest.matrix import build_market_data_matrix, matrix_feature
from app.strategy.engine import StrategyEngine

STRATEGY_DIR = Path(__file__).resolve().parents[1] / "app" / "strategy"
BUILTIN_DIR = STRATEGY_DIR / "builtin"
RESEARCH_DIR = STRATEGY_DIR / "research"


def _build_engine() -> StrategyEngine:
    return StrategyEngine(strategy_dirs=[BUILTIN_DIR, RESEARCH_DIR])


def _weekdays(count: int, start: date = date(2026, 1, 5)) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _make_matrix(rows: list[dict], *, field_columns: set[str] | None = None):
    panel = pl.DataFrame(rows).sort(["symbol", "date"])
    return build_market_data_matrix(panel, field_columns=field_columns or set())


def _base_row(
    symbol: str,
    dt: date,
    close: float,
    *,
    open_p: float | None = None,
    high: float | None = None,
    low: float | None = None,
    volume: float = 1000.0,
    turnover_rate: float = 3.0,
    raw_close: float | None = None,
    **extra,
) -> dict:
    o = close if open_p is None else open_p
    h = max(o, close) * 1.005 if high is None else high
    l_ = min(o, close) * 0.995 if low is None else low
    row = {
        "symbol": symbol,
        "name": f"股{symbol[:6]}",
        "date": dt,
        "open": o,
        "high": h,
        "low": l_,
        "close": close,
        "raw_close": close if raw_close is None else raw_close,
        "volume": volume,
        "amount": close * volume * 100.0,
        "turnover_rate": turnover_rate,
        "total_shares": 5e8,
        "float_shares": 3e8,
        "consecutive_limit_ups": 0,
        "signal_limit_up": False,
        "signal_limit_down": False,
        "price_limit_pct": 0.10,
    }
    row.update(extra)
    return row


def test_consecutive_limit_ups_and_momentum_have_exit_and_tighter_risk():
    engine = _build_engine()
    days = _weekdays(25)
    rows = []
    for i, d in enumerate(days):
        close = 10.0 + i * 0.1
        if i == 22:
            # 断板收阴且跌破均线
            rows.append(_base_row("000001.SZ", d, 11.0, open_p=12.4, high=12.5, low=10.9, signal_limit_up=False))
        elif i == 21:
            rows.append(_base_row("000001.SZ", d, 12.2, open_p=11.9, high=12.2, low=11.8, signal_limit_up=True, consecutive_limit_ups=2))
        else:
            rows.append(_base_row("000001.SZ", d, close, open_p=close - 0.05))
    market = _make_matrix(
        rows,
        field_columns={"raw_close", "consecutive_limit_ups", "signal_limit_up", "signal_limit_down"},
    )

    for sid in ("consecutive_limit_ups", "limit_up_momentum"):
        s = engine.get(sid)
        assert s.stop_loss == -0.06
        assert s.max_hold_days == 5
        assert s.exit_signals == ["signal_limit_up_break"]
        sig = s.matrix_strategy.compute_signals(market, {"use_market_regime": False})
        assert sig.exit[22, 0] == 1
        assert sig.exit[21, 0] == 0


def test_boll_breakout_enters_only_on_cross_and_exits_below_ma20():
    engine = _build_engine()
    days = _weekdays(30)
    rows = []
    for i, d in enumerate(days):
        if i < 22:
            c = 10.0
        elif i in (22, 23, 24):
            c = 10.6 + (i - 22) * 0.2
        elif i == 25:
            c = 9.7  # 跌破 MA20 * 0.98
        else:
            c = 9.8
        vol = 3000.0 if i in (22, 23, 24) else 1000.0
        rows.append(_base_row("000001.SZ", d, c, open_p=c - 0.05, volume=vol))
    market = _make_matrix(rows)
    s = engine.get("boll_breakout")
    assert s.exit_signals == ["signal_ma20_breakdown"]
    sig = s.matrix_strategy.compute_signals(
        market,
        {"use_market_regime": False, "max_change_pct": 10.0, "vol_ratio_min": 1.0},
    )
    assert sig.entry[22, 0] == 1
    assert sig.entry[23, 0] == 0
    assert sig.entry[24, 0] == 0
    assert sig.exit[25, 0] == 1


def test_macd_below_zero_revival_requires_turn_up_and_exits_on_dead_cross():
    engine = _build_engine()
    s = engine.get("macd_below_zero_revival")
    assert s.exit_signals == ["signal_macd_dead"]
    assert s.stop_loss == -0.08

    # Build a declining-then-bouncing-then-falling series so we can check all invariants
    days = _weekdays(80)
    prices = (
        [20.0 - i * 0.12 for i in range(40)]  # sharp drop
        + [15.2 + i * 0.08 for i in range(15)]  # rebound
        + [16.4 - i * 0.10 for i in range(15)]  # second drop
        + [14.9 + i * 0.15 for i in range(10)]  # sharp rally above zero
    )
    rows = [_base_row("000001.SZ", d, p, open_p=p - 0.05) for d, p in zip(days, prices, strict=True)]
    market = _make_matrix(rows)
    sig = s.matrix_strategy.compute_signals(market, {"use_market_regime": False})

    dif = matrix_feature(market, "macd_dif")[:, 0]
    dea = matrix_feature(market, "macd_dea")[:, 0]
    hist = matrix_feature(market, "macd_hist")[:, 0]

    # Every entry must have dif turning up and hist improving
    entry_idx = np.flatnonzero(sig.entry[:, 0])
    for idx in entry_idx:
        assert dif[idx] > dif[idx - 1]
        assert hist[idx] > hist[idx - 1]

    # Dead crosses must trigger exit
    dead_cross = np.flatnonzero((dif[1:] < dea[1:]) & (dif[:-1] >= dea[:-1])) + 1
    assert dead_cross.size > 0
    for idx in dead_cross:
        assert sig.exit[idx, 0] == 1


def test_macd_below_zero_revival_triggers_on_recent_low_bullish_divergence():
    engine = _build_engine()
    s = engine.get("macd_below_zero_revival")
    assert "low" in s.matrix_strategy.required_fields()

    # Build a price series: sharp drop (deeply negative DIF) -> partial rebound ->
    # dip piercing the 20d intraday low with shallower DIF -> bullish up-close recovery bar.
    days = _weekdays(95)
    prices = (
        [20.0 - i * 0.10 for i in range(25)]  # 0..24: 20.0 -> 17.6
        + [17.5 - i * 0.18 for i in range(25)]  # 25..49: deep drop to 13.18
        + [13.2 + i * 0.06 for i in range(15)]  # 50..64: slow base
        + [13.95, 13.80, 13.65, 13.85, 14.15, 14.45]  # 65..70: quick dip (67) + bullish recovery
        + [14.45 + i * 0.05 for i in range(24)]  # trailing bars
    )
    rows = []
    for i, (d, p) in enumerate(zip(days, prices, strict=True)):
        if i == 67:
            # Pierce 20d intraday low while closing slightly below open (down-close)
            rows.append(_base_row("000001.SZ", d, p, open_p=p + 0.08, high=p + 0.12, low=12.80))
        elif i in (68, 69, 70):
            # Bullish up-close recovery bars within 1-2 trading days after low pierce
            rows.append(_base_row("000001.SZ", d, p, open_p=p - 0.12, high=p + 0.05, low=p - 0.15))
        else:
            rows.append(_base_row("000001.SZ", d, p, open_p=p + 0.02))
    market = _make_matrix(rows)
    sig = s.matrix_strategy.compute_signals(market, {"use_market_regime": False})

    dif = matrix_feature(market, "macd_dif")[:, 0]
    hist = matrix_feature(market, "macd_hist")[:, 0]
    close = market.close[:, 0]
    open_ = market.open[:, 0]

    recovery_entries = [idx for idx in (68, 69, 70) if sig.entry[idx, 0] == 1]
    assert len(recovery_entries) >= 1, (
        f"Expected entry in recovery window (68..70), got dif={dif[66:72]}, hist={hist[66:72]}"
    )

    for idx in np.flatnonzero(sig.entry[:, 0]):
        assert close[idx] > open_[idx]
        assert close[idx] > close[idx - 1]
        assert dif[idx] < 0
        assert dif[idx] > dif[idx - 1]
        assert hist[idx] > hist[idx - 1]


def test_n_day_low_reversal_intraday_pierce_and_low_breakdown_exit():
    engine = _build_engine()
    s = engine.get("n_day_low_reversal")
    assert s.take_profit == 0.15
    assert s.exit_signals == ["signal_reversal_fail"]

    days = _weekdays(68)
    rows = []
    for i, d in enumerate(days):
        if i < 62:
            c = 15.0 - i * 0.05
            rows.append(_base_row("000001.SZ", d, c, open_p=c + 0.02, high=c + 0.1, low=c - 0.1))
        elif i == 62:
            # 盘中刺穿60日低点但收阳在日内上半区且放量
            rows.append(_base_row("000001.SZ", d, 12.1, open_p=11.8, high=12.2, low=11.4, volume=3000.0))
        elif i == 63:
            # 未创新低，稳住
            rows.append(_base_row("000001.SZ", d, 12.15, open_p=12.0, high=12.25, low=11.9))
        elif i == 64:
            # 跌破前3日最低价 (远低于 MA20)，仍应触发退出
            rows.append(_base_row("000001.SZ", d, 11.2, open_p=11.9, high=11.95, low=11.1))
        else:
            rows.append(_base_row("000001.SZ", d, 11.3, open_p=11.2))
    market = _make_matrix(rows)
    sig = s.matrix_strategy.compute_signals(market, {"vol_ratio_min": 1.2})
    assert sig.entry[62, 0] == 1
    assert sig.exit[64, 0] == 1


def test_broken_board_recovery_requires_engulfing_above_prev_body():
    engine = _build_engine()
    s = engine.get("broken_board_recovery")
    assert s.entry_signals == ["signal_broken_board_recovery"]
    assert s.exit_signals == ["signal_ma5_breakdown"]
    assert s.stop_loss == -0.06
    assert s.max_hold_days == 5

    days = _weekdays(25)
    rows = []
    for i, d in enumerate(days):
        if i == 20:
            rows.append(_base_row("000001.SZ", d, 11.0, open_p=10.5, high=11.0, low=10.4, signal_limit_up=True))
        elif i == 21:
            # 断板阴线，实体上沿 11.2
            rows.append(_base_row("000001.SZ", d, 10.7, open_p=11.2, high=11.3, low=10.6, signal_limit_up=False))
        elif i == 22:
            # 收阳但未过昨日实体上沿 11.2 -> 不应触发
            rows.append(_base_row("000001.SZ", d, 11.1, open_p=10.65, high=11.15, low=10.6, volume=3000.0))
        else:
            rows.append(_base_row("000001.SZ", d, 10.0))
    market = _make_matrix(rows, field_columns={"raw_close", "signal_limit_up", "signal_limit_down"})
    sig = s.matrix_strategy.compute_signals(market, {"use_market_regime": False})
    assert sig.entry[22, 0] == 0

    rows[22] = _base_row("000001.SZ", days[22], 11.4, open_p=10.7, high=11.45, low=10.65, volume=3000.0)
    market2 = _make_matrix(rows, field_columns={"raw_close", "signal_limit_up", "signal_limit_down"})
    sig2 = s.matrix_strategy.compute_signals(market2, {"use_market_regime": False})
    assert sig2.entry[22, 0] == 1


def test_active_limit_gene_rejects_crash_and_exits_below_ma20():
    engine = _build_engine()
    s = engine.get("active_limit_gene")
    days = _weekdays(25)
    rows = []
    for i, d in enumerate(days):
        if i in (5, 10, 15):
            rows.append(_base_row("000001.SZ", d, 10.5, consecutive_limit_ups=1))
        elif i == 22:
            # 急跌 -6%，即使60日涨停>=3也不应买入，且跌破MA20应触发退出
            rows.append(_base_row("000001.SZ", d, 9.4, open_p=10.0, high=10.0, low=9.3, volume=800.0))
        else:
            rows.append(_base_row("000001.SZ", d, 10.0, volume=1000.0))
    market = _make_matrix(rows, field_columns={"consecutive_limit_ups"})
    sig = s.matrix_strategy.compute_signals(market, {"use_market_regime": False})
    assert sig.entry[22, 0] == 0
    assert sig.exit[22, 0] == 1


def test_high_turnover_surge_rejects_bearish_distribution():
    engine = _build_engine()
    s = engine.get("high_turnover_surge")
    days = _weekdays(25)
    rows = [_base_row("000001.SZ", d, 10.0, turnover_rate=2.0) for d in days]
    # 高换手冲高回落假阴线: 涨幅 +4% 但收盘低于开盘
    rows[22] = _base_row("000001.SZ", days[22], 10.4, open_p=10.8, high=10.9, low=10.3, turnover_rate=8.0)
    # 阳线强势收在高位
    rows[23] = _base_row("000001.SZ", days[23], 10.9, open_p=10.45, high=10.95, low=10.4, turnover_rate=8.0)
    market = _make_matrix(rows, field_columns={"turnover_rate"})
    sig = s.matrix_strategy.compute_signals(market, {"use_market_regime": False})
    assert sig.entry[22, 0] == 0
    assert sig.entry[23, 0] == 1


def test_near_limit_up_rejects_locked_limit_up():
    engine = _build_engine()
    s = engine.get("near_limit_up")
    assert s.entry_signals == ["signal_near_limit_up"]
    assert s.exit_signals == ["signal_ma5_breakdown"]
    assert s.stop_loss == -0.07
    assert s.max_hold_days == 8

    days = _weekdays(25)
    rows = [_base_row("000001.SZ", d, 10.0) for d in days]
    # 涨停封死
    rows[22] = _base_row("000001.SZ", days[22], 11.0, open_p=10.5, high=11.0, low=10.4, signal_limit_up=True)
    # 逼近涨停未封板收阳
    rows[23] = _base_row("000001.SZ", days[23], 11.9, open_p=11.1, high=11.95, low=11.0, signal_limit_up=False)
    market = _make_matrix(
        rows,
        field_columns={"price_limit_pct", "signal_limit_up", "signal_limit_down"},
    )
    sig = s.matrix_strategy.compute_signals(market, {"use_market_regime": False})
    assert sig.entry[22, 0] == 0
    assert sig.entry[23, 0] == 1


def test_long_lower_shadow_does_not_spuriously_exit_below_ma5():
    engine = _build_engine()
    s = engine.get("long_lower_shadow_reversal")
    days = _weekdays(25)
    rows = []
    for i, d in enumerate(days):
        if i < 18:
            rows.append(_base_row("000001.SZ", d, 12.0))
        elif i in (18, 19, 20):
            c = 12.0 - (i - 17) * 0.5
            rows.append(_base_row("000001.SZ", d, c, open_p=c + 0.2, high=c + 0.25, low=c - 0.1))
        elif i == 21:
            # 跳空大跌但守住长下影，close 仍 < ma5 * 0.96 但不是新下穿 -> 不应误平
            rows.append(_base_row("000001.SZ", d, 10.0, open_p=10.0, high=10.1, low=9.4, volume=3000.0))
        elif i == 22:
            # 稳住未跌破前3日最低 9.4，close 仍 < ma5 * 0.97 但前日也 < ma5 * 0.97 -> 不应误平
            rows.append(_base_row("000001.SZ", d, 9.95, open_p=9.9, high=10.05, low=9.6))
        else:
            rows.append(_base_row("000001.SZ", d, 10.0))
    market = _make_matrix(rows)
    sig = s.matrix_strategy.compute_signals(market, {})
    assert sig.exit[22, 0] == 0


def test_vq_strategies_exclude_negative_pb_and_negative_cash_yield():
    engine = _build_engine()
    days = _weekdays(70)
    rows = []
    for i, d in enumerate(days):
        px = 10.0 + 0.05 * np.sin(i / 2.0)
        # 000001.SZ: 资不抵债 (pb = -1.5), 现金流为负
        rows.append(
            _base_row(
                "000001.SZ",
                d,
                px,
                pb_latest=-1.5,
                roe_latest=12.0,
                roa_ttm=5.0,
                ocf_assets_ttm=0.1,
                gross_margin_latest=30.0,
                net_income_yoy_latest=40.0,
                revenue_yoy_latest=30.0,
                debt_ratio_latest=10.0,
                q_profit_yoy=50.0,
                q_sales_yoy=40.0,
                cash_yield_ttm=-0.05,
                turnover_rate=2.0,
            )
        )
        # 000002.SZ: 正常标的
        rows.append(
            _base_row(
                "000002.SZ",
                d,
                px,
                pb_latest=1.8,
                roe_latest=10.0,
                roa_ttm=4.0,
                ocf_assets_ttm=0.08,
                gross_margin_latest=25.0,
                net_income_yoy_latest=30.0,
                revenue_yoy_latest=28.0,
                debt_ratio_latest=35.0,
                q_profit_yoy=35.0,
                q_sales_yoy=30.0,
                cash_yield_ttm=0.08,
                turnover_rate=2.0,
            )
        )
    fields = {
        "raw_close", "total_shares", "float_shares", "turnover_rate",
        "pb_latest", "roe_latest", "roa_ttm", "ocf_assets_ttm",
        "gross_margin_latest", "net_income_yoy_latest", "revenue_yoy_latest",
        "debt_ratio_latest", "q_profit_yoy", "q_sales_yoy", "cash_yield_ttm",
    }
    market = _make_matrix(rows, field_columns=fields)

    for sid in (
        "vq_four_factor_quality_value",
        "vq_low_leverage",
        "vq_quarterly_dual_growth",
        "vq_seven_factor_quality",
        "vq_cash_yield_value",
    ):
        s = engine.get(sid)
        sig = s.matrix_strategy.compute_signals(market, {})
        assert sig.entry[:, 0].sum() == 0, f"{sid} must exclude 000001.SZ"
        assert sig.entry[:, 1].sum() > 0, f"{sid} should select 000002.SZ"
