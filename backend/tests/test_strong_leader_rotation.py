"""择强换仓(乌江望月) builtin strategy & companion position policy unit tests."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl

from app.backtest import position_policies as pp
from app.backtest.matrix import build_market_data_matrix
from app.strategy.engine import StrategyEngine

STRATEGY_DIR = Path(__file__).resolve().parents[1] / "app" / "strategy"
BUILTIN_DIR = STRATEGY_DIR / "builtin"
RESEARCH_DIR = STRATEGY_DIR / "research"


def _load_strategy():
    engine = StrategyEngine(strategy_dirs=[BUILTIN_DIR, RESEARCH_DIR])
    return engine.get("strong_leader_rotation").matrix_strategy


def _trading_dates(n: int, start: date = date(2025, 1, 2)) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _build_synthetic_panel(*, etf: bool = False) -> tuple[pl.DataFrame, list[date]]:
    """Build a deterministic 160-bar synthetic panel with one clear leader & weak peers."""
    dates = _trading_dates(160)
    rows: list[dict] = []

    if etf:
        specs = [
            ("512480.SH", "半导体ETF", "leader"),
            ("512880.SH", "证券ETF", "flat"),
            ("510300.SH", "沪深300ETF", "weak"),
            ("512660.SH", "军工ETF", "weak"),
            ("515030.SH", "新能车ETF", "weak"),
            ("512010.SH", "医药ETF", "weak"),
        ]
    else:
        specs = [
            ("600001.SH", "强势龙头", "leader"),
            ("300002.SZ", "高位透支", "overheat"),
            ("600003.SH", "天量派发", "distribution"),
            ("600004.SH", "横盘股", "flat"),
            ("600005.SH", "弱势股1", "weak"),
            ("600006.SH", "弱势股2", "weak"),
            ("600007.SH", "弱势股3", "weak"),
            ("600008.SH", "弱势股4", "weak"),
        ]

    for sym, name, mode in specs:
        for i, dt in enumerate(dates):
            if mode == "leader":
                if i < 140:
                    close = 10.0 * (1.003 ** i)
                    open_ = close * 0.996
                    high = close * 1.008
                    low = close * 0.992
                    amt = 8.0e8
                elif i < 155:
                    # 15-bar tight consolidation box
                    base = 10.0 * (1.003 ** 139)
                    osc = 0.015 * np.sin(i * 1.3)
                    close = base * (1.0 + osc)
                    open_ = base * (1.0 + osc * 0.5)
                    high = base * 1.03
                    low = base * 0.97
                    amt = 6.0e8
                elif i == 155:
                    # Buy A: platform breakout with volume surge
                    base = 10.0 * (1.003 ** 139)
                    open_ = base * 1.01
                    close = base * 1.055
                    high = base * 1.06
                    low = base * 1.005
                    amt = 12.0e8
                elif i == 156:
                    # Buy B: shrink-volume pullback to MA10
                    base = 10.0 * (1.003 ** 139)
                    open_ = base * 1.05
                    close = base * 1.045
                    high = base * 1.055
                    low = base * 1.00
                    amt = 3.5e8
                else:
                    # Sharp breakdown below MA20
                    base = 10.0 * (1.003 ** 139)
                    close = base * 0.88
                    open_ = base * 0.92
                    high = base * 0.93
                    low = base * 0.87
                    amt = 9.0e8
            elif mode == "overheat":
                close = 10.0 * (1.002 ** i) if i < 154 else 10.0 * (1.002 ** 153) * (1.13 ** (i - 153))
                open_ = close * 0.98
                high = close * 1.01
                low = close * 0.97
                amt = 8.0e8
            elif mode == "distribution":
                close = 10.0 * (1.0028 ** i)
                if i == 155:
                    open_ = close * 1.06
                    close = close * 0.96
                    high = open_ * 1.02
                    low = close * 0.99
                    amt = 30.0e8
                else:
                    open_ = close * 0.995
                    high = close * 1.01
                    low = close * 0.99
                    amt = 8.0e8
            elif mode == "flat":
                close = 10.0 + 0.05 * np.sin(i * 0.4)
                open_ = close * 0.998
                high = close * 1.005
                low = close * 0.995
                amt = 6.0e8
            else:
                close = 12.0 * (0.998 ** i)
                open_ = close * 1.002
                high = close * 1.008
                low = close * 0.992
                amt = 6.0e8

            prev_c = close * 0.995 if i == 0 else rows[-1]["close"]
            chg = (close / prev_c - 1.0) if prev_c > 0 else 0.0
            vol = amt / max(close, 0.1) / 100.0
            row = {
                "symbol": sym,
                "date": dt,
                "name": name,
                "open": float(open_),
                "high": float(high),
                "low": float(low),
                "close": float(close),
                "raw_close": float(close),
                "volume": float(vol),
                "amount": float(amt),
                "change_pct": float(chg),
            }
            if not etf:
                row["float_shares"] = 1.5e9
                row["total_shares"] = 2.0e9
            rows.append(row)

    return pl.DataFrame(rows), dates


def test_engine_loads_strong_leader_rotation_cleanly() -> None:
    engine = StrategyEngine(strategy_dirs=[BUILTIN_DIR, RESEARCH_DIR])
    assert engine.load_errors() == []
    strat = engine.get("strong_leader_rotation")
    assert strat is not None
    assert strat.source == "builtin"
    assert strat.execution_backend == "matrix_native"
    assert "stock" in strat.meta["asset_types"]
    assert "etf" in strat.meta["asset_types"]
    assert strat.stop_loss is not None and strat.stop_loss < 0


def test_stock_signals_breakout_pullback_veto_and_ma20_exit() -> None:
    panel, _ = _build_synthetic_panel(etf=False)
    market = build_market_data_matrix(
        panel,
        field_columns={"open", "high", "low", "close", "volume", "amount", "raw_close", "float_shares", "change_pct"},
    )
    strategy = _load_strategy()
    params = {
        "rps_min": 60.0,
        "min_rise_from_low_60d": 0.15,
        "min_amount_5d_yi": 1.0,
        "min_float_cap_yi": 10.0,
        "box_amp_max": 0.15,
        "breakout_vol_ratio": 1.2,
        "pullback_vol_ratio": 0.9,
        "ma20_confirm_days": 1,
        "use_market_regime": False,
        "exit_rps_threshold": 70.0,
        "replace_rps_min": 80.0,
        "force_exit_rps": 60.0,
    }
    signals = strategy.compute_signals(market, params)
    sym_idx = {s: i for i, s in enumerate(market.symbols)}
    leader = sym_idx["600001.SH"]
    overheat = sym_idx["300002.SZ"]
    dist = sym_idx["600003.SH"]

    # Buy A on breakout bar 155
    assert signals.entry[155, leader] == 1
    assert signals.entry_signal_code[155, leader] == 0
    # Buy B on shrink-volume pullback bar 156
    assert signals.entry[156, leader] == 1
    # Breakdown exit below MA20 on bar 157+
    assert signals.exit[157, leader] == 1
    assert signals.exit_signal_code[157, leader] == 0
    # Negative filter vetoes overheat & distribution day
    assert np.all(signals.entry[155:, overheat] == 0)
    assert np.all(signals.entry[155:158, dist] == 0)
    # Leader carries higher score than weak stock
    weak = sym_idx["600005.SH"]
    assert signals.score[155, leader] > signals.score[155, weak]


def test_etf_mode_works_without_float_shares() -> None:
    panel, _ = _build_synthetic_panel(etf=True)
    market = build_market_data_matrix(
        panel,
        field_columns={"open", "high", "low", "close", "volume", "amount", "raw_close", "change_pct"},
    )
    strategy = _load_strategy()
    signals = strategy.compute_signals(
        market,
        {
            "rps_min": 65.0,
            "etf_min_amount_5d_yi": 0.5,
            "etf_bias20_max": 0.12,
            "ma20_confirm_days": 1,
            "use_market_regime": False,
        },
    )
    sym_idx = {s: i for i, s in enumerate(market.symbols)}
    leader = sym_idx["512480.SH"]
    assert signals.entry[155, leader] == 1
    assert signals.exit[157, leader] == 1


def test_strong_leader_drawdown_policy_roundtrip_and_smoke(tmp_path: Path) -> None:
    meta = dict(pp.TEMPLATE_STRONG_LEADER_DRAWDOWN["meta"])
    meta["id"] = "up_strong_leader_dd"
    saved = pp.save_policy(tmp_path, meta, pp.TEMPLATE_STRONG_LEADER_DRAWDOWN["code"])
    assert saved["ok"], saved["issues"]
    policy = pp.get_policy(tmp_path, "up_strong_leader_dd")
    assert policy is not None
    res = pp.validate_policy_code(Path(policy.source_file).read_text(encoding="utf-8"))
    assert res["ok"], res["issues"]
