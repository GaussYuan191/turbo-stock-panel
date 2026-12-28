"""内置策略目录、默认评分方向与只读保护回归测试。"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import polars as pl
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import strategy as strategy_api
from app.backtest import worker as backtest_worker
from app.strategy.default_pool import DEFAULT_BUILTIN_POOL
from app.strategy.engine import StrategyEngine
from app.strategy.scoring import effective_scoring_directions

STRATEGY_DIR = Path(__file__).resolve().parents[1] / "app" / "strategy"
BUILTIN_DIR = STRATEGY_DIR / "builtin"
RESEARCH_DIR = STRATEGY_DIR / "research"
EXPECTED_BUILTIN_COUNT = 62


def _build_engine() -> StrategyEngine:
    return StrategyEngine(strategy_dirs=[BUILTIN_DIR, RESEARCH_DIR])


def test_builtin_backtest_defaults_are_on_original_strategies():
    engine = _build_engine()
    groups = {
        ("strong", "lean_strong"): {
            "volume_price_surge", "composite_trend_pullback", "bullish_alignment",
            "long_lower_shadow_reversal", "ma_convergence_breakout", "platform_consolidation_breakout",
            "vq_four_factor_quality_value", "vq_low_ps_value", "comp_bull_growth_value_rev_union",
        },
        ("lean_weak", "range", "lean_strong"): {
            "active_limit_gene", "pullback_to_support", "vq_low_vol_high_activity", "vq_quarterly_dual_growth",
        },
        ("weak", "lean_weak"): {"vq_low_vol_60d"},
    }
    expected = {sid: list(states) for states, ids in groups.items() for sid in ids}
    for meta in engine.list_strategies():
        sid = meta["id"]
        detail = strategy_api._strategy_detail(engine.get(sid), engine=engine)
        assert detail.get("backtest_regime_states") == expected.get(sid)
    for sid in ("breakout_new_high_60d", "composite_breakout_resonance", "n_day_low_reversal"):
        assert engine.get(sid).take_profit == 0.15


def test_builtin_strategies_load_cleanly_and_skip_compat_shim():
    engine = _build_engine()

    assert engine.load_errors() == []
    public_strategies = engine.list_strategies()
    builtin_strategies = [item for item in public_strategies if item["source"] == "builtin"]
    assert len(builtin_strategies) == EXPECTED_BUILTIN_COUNT
    assert {item["id"] for item in builtin_strategies} == set(DEFAULT_BUILTIN_POOL)

    # 兼容垫片不作为重复策略加载，research 版本仍保持研究模板可见。
    assert engine.has("factor_rank_research")
    assert engine.get("factor_rank_research").meta.get("research_only") is True
    assert engine.get("factor_rank_research").source == "custom"

    composites = [
        item for item in builtin_strategies if item["execution_backend"] == "composite"
    ]
    assert {item["id"] for item in composites} == {
        "composite_trend_pullback",
        "composite_breakout_resonance",
        "composite_reversal_combo",
        "comp_bull_growth_value_rev_union",
        "comp_bear_value_turn_union",
        "comp_bear_div_lowturn_union",
    }
    for comp in composites:
        spec = engine.get(comp["id"]).composite
        assert spec is not None and len(spec.children) in (2, 3)
        for child in spec.children:
            assert engine.get(child.strategy_id).source == "builtin"


def test_closing_flat_stabilize_filters_volume_and_boll_headroom():
    engine = _build_engine()
    strategy = engine.get("closing_flat_stabilize")
    assert strategy.source == "builtin"
    assert strategy.filter_history_fn is not None
    assert strategy.stop_loss == -0.03
    assert strategy.take_profit == 0.06
    assert strategy.trailing_take_profit_activate == 0.02
    assert strategy.trailing_take_profit_drawdown == 0.015
    assert strategy.max_hold_days == 2
    assert strategy.exit_signals == ["signal_ma5_breakdown"]

    dirs = effective_scoring_directions(None, strategy.meta.get("scoring_directions"))
    assert dirs["ma20_bias"] == "low"
    assert dirs["vol_ratio_5d"] == "high"
    # 用户覆盖应优先于内置默认方向。
    overridden = effective_scoring_directions(
        {"scoring_directions": {"ma20_bias": "high"}},
        strategy.meta.get("scoring_directions"),
    )
    assert overridden["ma20_bias"] == "high"
    assert overridden["vol_ratio_5d"] == "high"

    start = date(2026, 11, 2)
    dates = [start + timedelta(days=i) for i in range(6)]
    base_rows = [
        # (open, high, low, close, ma20, macd_hist, macd_dif, macd_dea)
        (10.00, 10.10, 9.95, 10.00, 9.90, -0.08, -0.02, 0.02),
        (10.00, 10.12, 9.96, 10.02, 9.90, -0.05, -0.01, 0.02),
        (10.02, 10.14, 9.98, 10.05, 9.90, -0.02, 0.00, 0.01),
        (10.04, 10.16, 10.00, 10.10, 9.90, 0.01, 0.01, 0.01),
        (10.08, 10.20, 10.04, 10.15, 9.90, 0.04, 0.02, 0.01),
        (10.12, 10.25, 10.10, 10.22, 9.90, 0.08, 0.03, 0.01),
    ]

    def _rows(symbol: str, vol_ratio: float, boll_upper: float) -> list[dict]:
        return [
            {
                "symbol": symbol,
                "date": dt,
                "open": row[0],
                "high": row[1],
                "low": row[2],
                "close": row[3],
                "ma20": row[4],
                "macd_hist": row[5],
                "macd_dif": row[6],
                "macd_dea": row[7],
                "vol_ratio_5d": vol_ratio,
                "boll_upper": boll_upper,
            }
            for dt, row in zip(dates, base_rows, strict=True)
        ]

    frame = pl.DataFrame(
        _rows("000001.SZ", vol_ratio=1.35, boll_upper=10.80)
        + _rows("000002.SZ", vol_ratio=0.95, boll_upper=10.80)
        + _rows("000003.SZ", vol_ratio=1.35, boll_upper=10.35)
    )
    params = {p["id"]: p["default"] for p in strategy.meta["params"]}
    hits = strategy.filter_history_fn(frame, params).filter(pl.col("date") == dates[-1])
    assert hits["symbol"].to_list() == ["000001.SZ"]


def test_builtin_strategy_api_protection(tmp_path):
    app = FastAPI()
    app.state.strategy_engine = _build_engine()
    app.state.repo = type(
        "Repo",
        (),
        {"store": type("Store", (), {"data_dir": tmp_path})()},
    )()
    app.dependency_overrides[strategy_api.require_management] = lambda: None
    app.include_router(strategy_api.router)
    client = TestClient(app)

    res_del = client.delete("/api/strategies/closing_flat_stabilize")
    assert res_del.status_code == 403
    assert "内置策略" in res_del.json()["detail"]

    res_code = client.post(
        "/api/strategies/code/save",
        json={
            "strategy_id": "closing_flat_stabilize",
            "mode": "update",
            "code": "META = {'id': 'closing_flat_stabilize'}\n",
        },
    )
    assert res_code.status_code == 400
    assert "内置策略" in res_code.json()["detail"]

    res_comp = client.post(
        "/api/strategies/composite/save",
        json={
            "strategy_id": "composite_trend_pullback",
            "name": "稳健趋势低吸组合",
            "description": "test",
            "mode": "update",
            "children": [{"strategy_id": "bullish_alignment", "weight": 1.0}],
        },
    )
    assert res_comp.status_code == 400
    assert "内置叠加策略" in res_comp.json()["detail"]


def test_worker_strategy_dirs_includes_builtin_and_composite(tmp_path):
    dirs = backtest_worker._strategy_dirs(tmp_path)
    dir_names = [d.name for d in dirs]
    assert dir_names[0] == "builtin"
    assert "composite" in dir_names


def test_all_builtin_strategies_declare_stop_loss_and_take_profit():
    engine = _build_engine()
    public = [s for s in engine.list_strategies() if s["source"] == "builtin"]
    assert len(public) == EXPECTED_BUILTIN_COUNT
    for meta in public:
        s = engine.get(meta["id"])
        assert s.stop_loss is not None and s.stop_loss < 0, f"{meta['id']} missing negative STOP_LOSS"
        assert s.take_profit is not None and s.take_profit > 0, f"{meta['id']} missing positive TAKE_PROFIT"


def test_near_limit_up_dependency_plan_includes_price_limit_pct():
    from app.backtest.strategy import StrategyDependencyResolver

    engine = _build_engine()
    strategy = engine.get("near_limit_up")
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
    assert "price_limit_pct" in plan.matrix_columns


def test_quant_watch_resonance_signals_and_causality():
    import numpy as np

    engine = _build_engine()
    strategy = engine.get("quant_watch_resonance")
    assert strategy.source == "builtin"
    assert strategy.stop_loss == -0.10
    assert strategy.take_profit == 0.25
    assert strategy.execution_backend == "matrix_native"

    n_time = 80
    dates = tuple((date(2025, 1, 2) + timedelta(days=i)).isoformat() for i in range(n_time))
    # Build two stocks: 0 triggers box breakout at t=70, 1 triggers blowoff & ma20_break
    close = np.full((n_time, 2), 10.0, dtype=np.float64)
    open_ = np.full((n_time, 2), 10.0, dtype=np.float64)
    high = np.full((n_time, 2), 10.2, dtype=np.float64)
    low = np.full((n_time, 2), 9.8, dtype=np.float64)
    vol = np.full((n_time, 2), 1000.0, dtype=np.float64)
    consec = np.zeros((n_time, 2), dtype=np.float64)

    # Stock 0: gentle uptrend then tight 10d box, then volume breakout at t=70
    for t in range(60):
        c = 8.0 + t * 0.04
        close[t, 0] = c
        open_[t, 0] = c - 0.02
        high[t, 0] = c + 0.08
        low[t, 0] = c - 0.08
    for t in range(60, 70):
        c = 10.40 + (0.04 if t % 2 == 0 else -0.04)
        close[t, 0] = c
        open_[t, 0] = c - 0.01
        high[t, 0] = 10.50
        low[t, 0] = 10.30
    close[70, 0] = 10.80  # +3.8% above prior_hi 10.50
    open_[70, 0] = 10.45
    high[70, 0] = 10.85
    low[70, 0] = 10.42
    vol[70, 0] = 2500.0  # vol_ratio_5d >= 1.5

    # Stock 1: 3 limit-ups for active gene, then low-vol pullback at t=70, blowoff at t=72, breakdown at t=75
    close[:, 1] = 10.0
    for t in (40, 45, 50):
        consec[t, 1] = 1.0
        close[t, 1] = 11.0
    close[69, 1] = 10.2
    close[70, 1] = 10.25
    vol[70, 1] = 800.0
    close[72, 1] = 12.6
    open_[72, 1] = 13.0
    high[72, 1] = 13.2
    low[72, 1] = 12.5
    vol[72, 1] = 3500.0
    close[75, 1] = 9.0
    open_[75, 1] = 9.8
    high[75, 1] = 9.9
    low[75, 1] = 8.9

    def _make_matrix(c, o, h, l_, v, clu):
        from app.backtest.matrix import build_market_data_matrix

        records = []
        for t in range(n_time):
            for s_idx, sym in enumerate(("000001.SZ", "000002.SZ")):
                records.append({
                    "symbol": sym,
                    "date": date.fromisoformat(dates[t]),
                    "open": float(o[t, s_idx]),
                    "high": float(h[t, s_idx]),
                    "low": float(l_[t, s_idx]),
                    "close": float(c[t, s_idx]),
                    "volume": float(v[t, s_idx]),
                    "consecutive_limit_ups": float(clu[t, s_idx]),
                })
        return build_market_data_matrix(
            pl.DataFrame(records),
            field_columns={"open", "high", "low", "close", "volume", "consecutive_limit_ups"},
        )

    params = engine.resolve_params(strategy)
    market = _make_matrix(close, open_, high, low, vol, consec)
    # A two-symbol unit fixture cannot substantiate a market-wide regime.
    assert not strategy.matrix_strategy.compute_signals(market, params).entry.any()
    params = {**params, "use_market_regime": False}
    sig = strategy.matrix_strategy.compute_signals(market, params)
    assert sig.entry[70, 0] == 1 and sig.entry_signal_code[70, 0] == 0  # box breakout
    assert sig.entry[70, 1] == 1 and sig.entry_signal_code[70, 1] == 1  # active pullback
    assert sig.exit[72, 1] == 1 and sig.exit_signal_code[72, 1] == 1    # blowoff
    assert sig.exit[75, 1] == 1 and sig.exit_signal_code[75, 1] == 0    # ma20 breakdown

    # Strict causality: mutating future bars (t >= 71) must not change t <= 70 signals
    close_f = close.copy()
    close_f[71:, :] *= 3.0
    sig_f = strategy.matrix_strategy.compute_signals(_make_matrix(close_f, open_, high, low, vol, consec), params)
    assert np.array_equal(sig.entry[:71], sig_f.entry[:71])
    assert np.array_equal(sig.exit[:71], sig_f.exit[:71])


def test_active_shortlist_has_fifteen_balanced_strategies_and_retains_the_archive():
    from collections import Counter

    from app.strategy.default_pool import DEFAULT_ACTIVE_STRATEGIES, build_default_pool_state
    state = build_default_pool_state("2026-12-28")
    assert len(state["pool"]) == len(set(state["pool"])) == 15
    assert "quant_watch_resonance" in state["pool"]
    assert set(state["pool"]) == {sid for sid, meta in state["meta"].items() if not meta["archived"]}
    assert len(state["meta"]) == EXPECTED_BUILTIN_COUNT
    engine = _build_engine()
    labels = Counter()
    for sid in DEFAULT_ACTIVE_STRATEGIES:
        s = engine.get(sid)
        assert s.meta["prior_validation_summary"]["period"] and not s.meta.get("validation_summary")
        labels[s.meta.get("regime_label")] += 1
        if sid.startswith("vq_") and sid not in {"vq_turnover_stability", "vq_low_vol_high_activity"}:
            assert engine.resolve_params(s)["rebalance_only_entry"] is True
    assert labels == {"稳健策略": 5, "牛市进攻": 5, "熊市防守": 5}


def test_matrix_filter_is_prefix_causal_even_without_any_earlier_observation():
    import numpy as np
    from app.backtest.matrix import _apply_bound
    masks = []
    for x in (np.array([[np.nan], [np.nan]]), np.array([[np.nan], [1.]])):
        mask = np.ones((2, 1), dtype=bool)
        _apply_bound(mask, x, {"turnover_min": 0.5}, "turnover")
        masks.append(mask[:, 0].tolist())
    assert masks == [[False, False], [False, True]]
