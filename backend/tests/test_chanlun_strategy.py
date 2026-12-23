"""Unit tests for the builtin strictly-causal Chanlun trading strategy."""
from __future__ import annotations

import time
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

import numpy as np
import polars as pl

from app.backtest.matrix import build_market_data_matrix
from app.backtest.strategy import StrategyDependencyResolver
from app.strategy.engine import StrategyEngine

STRATEGY_DIR = Path(__file__).resolve().parents[1] / "app" / "strategy"
BUILTIN_DIR = STRATEGY_DIR / "builtin"
RESEARCH_DIR = STRATEGY_DIR / "research"


def _build_engine() -> StrategyEngine:
    return StrategyEngine(strategy_dirs=[BUILTIN_DIR, RESEARCH_DIR])


def _weekdays(count: int, start: date = date(2025, 1, 2)) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _make_row(
    symbol: str,
    dt: date,
    o: float,
    h: float,
    l_: float,
    c: float,
    v: float = 1000.0,
) -> dict:
    return {
        "symbol": symbol,
        "name": f"股{symbol[:6]}",
        "date": dt,
        "open": float(o),
        "high": float(h),
        "low": float(l_),
        "close": float(c),
        "raw_close": float(c),
        "volume": float(v),
        "amount": float(c * v * 100.0),
        "turnover_rate": 3.0,
        "total_shares": 5e8,
        "float_shares": 3e8,
        "consecutive_limit_ups": 0,
        "signal_limit_up": False,
        "signal_limit_down": False,
        "price_limit_pct": 0.10,
    }


def _build_wave_series(waypoints: list[tuple[int, float]], *, pad_pct: float = 0.015) -> list[tuple[float, float, float, float, float]]:
    """Interpolate piecewise-linear OHLCV bars through (day_index, close_price)."""
    n_days = waypoints[-1][0] + 1
    closes = np.empty(n_days, dtype=np.float64)
    for (i0, p0), (i1, p1) in pairwise(waypoints):
        seg = np.linspace(p0, p1, i1 - i0 + 1)
        closes[i0 : i1 + 1] = seg

    bars: list[tuple[float, float, float, float, float]] = []
    for i in range(n_days):
        c = float(closes[i])
        prev_c = float(closes[i - 1]) if i > 0 else c
        delta = c - prev_c
        o = prev_c if i > 0 else c * 0.995
        if abs(delta) < 1e-6:
            o = c * 0.996
        hi = max(o, c) * (1.0 + pad_pct * 0.5)
        lo = min(o, c) * (1.0 - pad_pct * 0.5)
        # Ensure sharp bottom/top reversal bar stays clean for fractal detection
        if i > 0 and i < n_days - 1:
            if closes[i] < closes[i - 1] and closes[i] < closes[i + 1]:
                lo = c * 0.985
                hi = max(o, c) * 1.005
            elif closes[i] > closes[i - 1] and closes[i] > closes[i + 1]:
                hi = c * 1.015
                lo = min(o, c) * 0.995
        # Make rebound bars decisively bullish with healthy volume
        if delta > 0:
            o = min(o, c * 0.985)
            hi = max(hi, c * 1.002)
        vol = 1800.0 if delta > 0 else 1000.0
        bars.append((o, hi, lo, c, vol))
    return bars


def _bars_to_matrix(symbol_bars: dict[str, list[tuple[float, float, float, float, float]]]):
    max_len = max(len(v) for v in symbol_bars.values())
    days = _weekdays(max_len)
    rows: list[dict] = []
    for sym, bars in symbol_bars.items():
        for i, bar in enumerate(bars):
            if bar is None:
                continue
            o, h, l_, c, v = bar
            rows.append(_make_row(sym, days[i], o, h, l_, c, v))
    panel = pl.DataFrame(rows).sort(["symbol", "date"])
    return build_market_data_matrix(
        panel,
        field_columns={"raw_close", "consecutive_limit_ups", "signal_limit_up", "signal_limit_down"},
    )


def test_chanlun_strategy_loads_cleanly_and_declares_contract():
    engine = _build_engine()
    assert engine.load_errors() == []
    strategy = engine.get("chanlun_trading")
    assert strategy.source == "builtin"
    assert strategy.execution_backend == "matrix_native"
    assert strategy.entry_signals == [
        "signal_chanlun_buy1",
        "signal_chanlun_buy2",
        "signal_chanlun_buy3",
    ]
    assert strategy.exit_signals == [
        "signal_chanlun_sell1",
        "signal_chanlun_sell2",
        "signal_chanlun_sell3",
        "signal_chanlun_top_break",
    ]
    assert strategy.stop_loss == -0.08
    assert strategy.take_profit == 0.25
    assert strategy.max_hold_days == 30

    params = engine.resolve_params(strategy)
    plan = StrategyDependencyResolver().resolve(
        strategy,
        params=params,
        basic_filter=strategy.basic_filter,
        entry_signals=[],
        exit_signals=list(strategy.exit_signals),
        overrides={},
        asset_type="stock",
    )
    for col in ("open", "high", "low", "close", "volume"):
        assert col in plan.matrix_columns


def test_chanlun_strict_causality_no_lookahead():
    engine = _build_engine()
    strategy = engine.get("chanlun_trading")
    bars = _build_wave_series([
        (0, 20.0), (15, 19.0), (25, 15.0), (35, 17.5), (47, 13.5),
        (60, 16.8), (70, 14.5), (85, 18.0), (98, 16.2), (112, 20.5),
        (125, 18.0), (140, 22.0), (155, 19.0), (179, 23.0),
    ])
    tampered = list(bars)
    for i in range(120, len(tampered)):
        o, h, l_, c, v = tampered[i]
        tampered[i] = (o * 1.4, h * 1.6, l_ * 0.7, c * 1.5, v * 5.0)

    params = {"use_market_regime": False}
    sig_orig = strategy.matrix_strategy.compute_signals(
        _bars_to_matrix({"000001.SZ": bars}), params
    )
    sig_tamp = strategy.matrix_strategy.compute_signals(
        _bars_to_matrix({"000001.SZ": tampered}), params
    )

    cutoff = 120
    np.testing.assert_array_equal(sig_orig.entry[:cutoff], sig_tamp.entry[:cutoff])
    np.testing.assert_array_equal(sig_orig.exit[:cutoff], sig_tamp.exit[:cutoff])
    np.testing.assert_array_equal(
        sig_orig.entry_signal_code[:cutoff], sig_tamp.entry_signal_code[:cutoff]
    )
    np.testing.assert_array_equal(
        sig_orig.exit_signal_code[:cutoff], sig_tamp.exit_signal_code[:cutoff]
    )


def test_chanlun_emits_buy1_buy2_buy3_and_sells_on_synthetic_waves():
    engine = _build_engine()
    strategy = engine.get("chanlun_trading")

    # 波形 A: 急跌 -> 反弹 -> 缓跌创新低(底背驰一买) -> 大幅反弹 -> 回调不破前低(二买)
    wave_b1_b2 = _build_wave_series([
        (0, 22.0), (12, 22.5), (24, 15.0), (36, 18.5), (54, 14.2),
        (68, 17.8), (78, 15.3), (85, 19.5), (100, 17.0), (108, 21.0),
    ])
    # 波形 B: 构建中枢 [12.0, 14.0] -> 向上突破离开 -> 回调不破 ZG (三买) -> 跌破 ZD 反抽 (三卖)
    wave_b3_s3 = _build_wave_series([
        (0, 13.0), (10, 15.0), (20, 11.5), (30, 14.2), (40, 11.8),
        (50, 14.0), (60, 12.0), (74, 15.6), (84, 14.6), (92, 18.0),
        (110, 10.5), (120, 11.8), (132, 9.5),
    ])
    # 波形 C: 上升趋势后顶背驰(一卖) -> 反弹不过前高(二卖)
    wave_s1_s2 = _build_wave_series([
        (0, 10.0), (12, 9.5), (24, 14.5), (34, 12.5), (50, 15.8),
        (60, 13.0), (72, 14.8), (85, 11.5),
    ])

    params = {
        "use_market_regime": False,
        "vol_ratio_min": 0.0,
        "min_bi_bars": 4,
        "zhongshu_tolerance_pct": 1.0,
    }
    sig_ab = strategy.matrix_strategy.compute_signals(
        _bars_to_matrix({"000001.SZ": wave_b1_b2}), params
    )
    sig_b3 = strategy.matrix_strategy.compute_signals(
        _bars_to_matrix({"000002.SZ": wave_b3_s3}), params
    )
    sig_s = strategy.matrix_strategy.compute_signals(
        _bars_to_matrix({"000003.SZ": wave_s1_s2}), params
    )

    ab_codes = set(sig_ab.entry_signal_code[:, 0].tolist())
    assert 0 in ab_codes, f"expected buy1 (code 0), got {ab_codes}"
    assert 1 in ab_codes, f"expected buy2 (code 1), got {ab_codes}"

    b3_codes = set(sig_b3.entry_signal_code[:, 0].tolist())
    b3_exits = set(sig_b3.exit_signal_code[:, 0].tolist())
    assert 2 in b3_codes, f"expected buy3 (code 2), got {b3_codes}"
    assert (2 in b3_exits) or (3 in b3_exits), f"expected sell3/top_break exit, got {b3_exits}"

    s_exits = set(sig_s.exit_signal_code[:, 0].tolist())
    assert (0 in s_exits) or (1 in s_exits) or (3 in s_exits), f"expected top exit, got {s_exits}"


def test_chanlun_enable_flags_disable_specific_buys():
    engine = _build_engine()
    strategy = engine.get("chanlun_trading")
    wave = _build_wave_series([
        (0, 22.0), (12, 22.5), (24, 15.0), (36, 18.5), (54, 14.2),
        (68, 17.8), (78, 15.3), (85, 19.5), (100, 17.0), (108, 21.0),
    ])
    market = _bars_to_matrix({"000001.SZ": wave})

    sig_none = strategy.matrix_strategy.compute_signals(
        market,
        {
            "use_market_regime": False,
            "vol_ratio_min": 0.0,
            "enable_buy1": False,
            "enable_buy2": False,
            "enable_buy3": False,
        },
    )
    assert int(np.sum(sig_none.entry)) == 0

    sig_only_b2 = strategy.matrix_strategy.compute_signals(
        market,
        {
            "use_market_regime": False,
            "vol_ratio_min": 0.0,
            "enable_buy1": False,
            "enable_buy2": True,
            "enable_buy3": False,
        },
    )
    hit_codes = set(sig_only_b2.entry_signal_code[sig_only_b2.entry == 1].tolist())
    assert hit_codes <= {1}
    assert 1 in hit_codes


def test_chanlun_handles_nan_suspended_days_and_performance():
    engine = _build_engine()
    strategy = engine.get("chanlun_trading")

    # 停牌日 (缺失行导致矩阵中出现 NaN)
    wave = _build_wave_series([
        (0, 20.0), (20, 14.0), (35, 17.0), (50, 13.0), (65, 16.5), (80, 15.0), (95, 18.0),
    ])
    wave_with_gap: list[tuple[float, float, float, float, float] | None] = list(wave)
    for i in (10, 11, 42, 43, 44):
        wave_with_gap[i] = None
    market_gap = _bars_to_matrix({"000001.SZ": wave_with_gap, "000002.SZ": wave})
    sig_gap = strategy.matrix_strategy.compute_signals(
        market_gap, {"use_market_regime": False, "vol_ratio_min": 0.0}
    )
    assert sig_gap.entry.shape == market_gap.shape
    assert sig_gap.exit.shape == market_gap.shape

    # (300, 500) 向量化性能基准
    n_time, n_assets = 300, 500
    days = _weekdays(n_time)
    rng = np.random.default_rng(42)
    base = 10.0 + np.cumsum(rng.normal(0.0, 0.2, size=(n_time, n_assets)), axis=0)
    base = np.clip(base, 3.0, 50.0)
    rows: list[dict] = []
    symbols = [f"{i:06d}.SZ" for i in range(1, n_assets + 1)]
    for t in range(n_time):
        dt = days[t]
        for j in range(n_assets):
            c = float(base[t, j])
            rows.append({
                "symbol": symbols[j],
                "date": dt,
                "open": c * 0.995,
                "high": c * 1.015,
                "low": c * 0.985,
                "close": c,
                "volume": 1000.0,
                "price_limit_pct": 0.10,
            })
    market_perf = build_market_data_matrix(pl.DataFrame(rows).sort(["symbol", "date"]))
    t0 = time.perf_counter()
    sig_perf = strategy.matrix_strategy.compute_signals(market_perf, {"use_market_regime": True})
    elapsed = time.perf_counter() - t0
    assert sig_perf.entry.shape == (n_time, n_assets)
    assert elapsed < 3.0, f"Chanlun compute_signals too slow on (300, 500): {elapsed:.2f}s"
