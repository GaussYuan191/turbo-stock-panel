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
EXPECTED_BUILTIN_COUNT = 58


def _build_engine() -> StrategyEngine:
    return StrategyEngine(strategy_dirs=[BUILTIN_DIR, RESEARCH_DIR])


def test_builtin_backtest_defaults_are_on_original_strategies():
    engine = _build_engine()
    groups = {
        ("strong", "lean_strong"): {
            "volume_price_surge", "composite_trend_pullback", "bullish_alignment",
            "long_lower_shadow_reversal", "ma_convergence_breakout", "platform_consolidation_breakout",
            "vq_four_factor_quality_value", "vq_low_ps_value",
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
    }
    for comp in composites:
        spec = engine.get(comp["id"]).composite
        assert spec is not None and len(spec.children) == 3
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
