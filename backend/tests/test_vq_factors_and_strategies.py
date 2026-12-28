"""Vibe-Quant 迁移因子与内置轮动策略回归测试。"""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl

from app.backtest.fundamentals import (
    attach_fundamental_factors,
    build_fundamental_matrices,
    load_fundamental_snapshot,
)
from app.backtest.matrix import (
    MatrixComputeCache,
    MatrixPipelineConfig,
    MatrixStrategyPipeline,
    build_market_data_matrix,
    matrix_feature,
)
from app.strategy.default_pool import DEFAULT_ACTIVE_STRATEGIES
from app.strategy.engine import StrategyDataContext, StrategyEngine
from app.strategy.scoring import materialize_scoring_columns

BUILTIN_DIR = Path(__file__).resolve().parents[1] / "app" / "strategy" / "builtin"
RESEARCH_DIR = Path(__file__).resolve().parents[1] / "app" / "strategy" / "research"

_NEW_VIRTUAL_FACTORS = (
    "pv_corr_60d",
    "turn_corr_20d",
    "turn_std_raw_20d",
    "turn_mean_250d",
    "turn_lag_7d",
    "vol_60d",
    "vol_120d",
    "vol_240d",
    "range_40d",
    "volume_mean_15d",
    "log_total_mv",
)


def _synthetic_daily_panel(days: int = 270) -> pl.DataFrame:
    rng = np.random.default_rng(42)
    start = date(2025, 1, 2)
    dates = []
    cur = start
    while len(dates) < days:
        if cur.weekday() < 5:
            dates.append(cur)
        cur += timedelta(days=1)

    rows = []
    for sym_idx, symbol in enumerate(("000001.SZ", "000002.SZ", "300001.SZ")):
        price = 10.0 + sym_idx * 3.0
        total_shares = (5.0 + sym_idx) * 1e8
        float_shares = (3.0 + sym_idx * 0.5) * 1e8
        for d in dates:
            ret = float(rng.normal(0.0005, 0.018))
            price = max(2.0, price * (1.0 + ret))
            high = price * (1.0 + abs(float(rng.normal(0.0, 0.01))))
            low = price * (1.0 - abs(float(rng.normal(0.0, 0.01))))
            volume = float(rng.uniform(5e5, 3e6))
            amount = price * volume * 100.0
            turn = float(rng.uniform(0.5, 6.0))
            rows.append({
                "symbol": symbol,
                "date": d,
                "open": price * 0.998,
                "high": high,
                "low": low,
                "close": price,
                "raw_close": price,
                "volume": volume,
                "amount": amount,
                "turnover_rate": turn,
                "total_shares": total_shares,
                "float_shares": float_shares,
            })
    return pl.DataFrame(rows).sort(["symbol", "date"])


def test_new_virtual_factors_polars_vs_matrix_parity():
    panel = _synthetic_daily_panel(days=265)
    polars_df = materialize_scoring_columns(panel, _NEW_VIRTUAL_FACTORS)
    market = build_market_data_matrix(
        panel,
        field_columns={"raw_close", "total_shares", "float_shares", "turnover_rate", "amount"},
    )
    dates = {d[:10]: i for i, d in enumerate(market.timestamp_labels)}
    syms = {s: i for i, s in enumerate(market.symbols)}
    tail_rows = polars_df.filter(pl.col("date") >= sorted(polars_df["date"].unique().to_list())[-5])

    for name in _NEW_VIRTUAL_FACTORS:
        mat = matrix_feature(market, name)
        non_null_count = 0
        for row in tail_rows.iter_rows(named=True):
            expected = row[name]
            actual = mat[dates[str(row["date"])], syms[row["symbol"]]]
            if expected is None:
                assert np.isnan(actual), f"{name} mismatch at {row['symbol']} {row['date']}"
            else:
                non_null_count += 1
                np.testing.assert_allclose(actual, expected, rtol=2e-4, atol=2e-4, err_msg=name)
        assert non_null_count > 0, f"{name} unexpectedly all-null"


def _write_four_table_financials(data_dir: Path) -> None:
    fin = data_dir / "financials"
    for sub in ("metrics", "income", "balance_sheet", "cash_flow"):
        (fin / sub).mkdir(parents=True, exist_ok=True)

    # 故意包含同一公告日 (2026-04-20) 的比较期 2025-03-31 与当期 2026-03-31
    metrics = pl.DataFrame({
        "symbol": ["000001.SZ"] * 5,
        "period_end": ["2024-12-31", "2025-03-31", "2025-12-31", "2025-03-31", "2026-03-31"],
        "announce_date": ["2025-03-10", "2025-04-20", "2026-03-10", "2026-04-20", "2026-04-20"],
        "eps_basic": [1.0, 0.25, 1.2, 0.25, 0.4],
        "bps": [5.0, 5.1, 5.5, 5.1, 5.8],
        "roe": [10.0, 3.0, 12.0, 3.0, 5.0],
        "gross_margin": [30.0, 31.0, 32.0, 31.0, 35.0],
        "net_margin": [10.0, 11.0, 12.0, 11.0, 14.0],
        "debt_to_asset_ratio": [40.0, 41.0, 38.0, 41.0, 36.0],
        "inventory_turnover": [2.0] * 5,
        "revenue_yoy": [5.0, 8.0, 10.0, 8.0, 20.0],
        "net_income_yoy": [6.0, 10.0, 12.0, 10.0, 60.0],
    })
    income = pl.DataFrame({
        "symbol": ["000001.SZ"] * 6,
        "period_end": ["2024-03-31", "2024-12-31", "2025-03-31", "2025-12-31", "2025-03-31", "2026-03-31"],
        "announce_date": ["2024-04-20", "2025-03-10", "2025-04-20", "2026-03-10", "2026-04-20", "2026-04-20"],
        "revenue": [200.0, 1000.0, 200.0, 1200.0, 200.0, 300.0],
        "net_income_attributable": [20.0, 100.0, 20.0, 120.0, 20.0, 40.0],
    })
    balance_sheet = pl.DataFrame({
        "symbol": ["000001.SZ"] * 2,
        "period_end": ["2025-12-31", "2026-03-31"],
        "announce_date": ["2026-03-10", "2026-04-20"],
        "total_assets": [2000.0, 2500.0],
        "total_liabilities": [800.0, 900.0],
        "total_equity": [1200.0, 1600.0],
    })
    cash_flow = pl.DataFrame({
        "symbol": ["000001.SZ"] * 5,
        "period_end": ["2024-03-31", "2024-12-31", "2025-03-31", "2025-12-31", "2026-03-31"],
        "announce_date": ["2024-04-20", "2025-03-10", "2025-04-20", "2026-03-10", "2026-04-20"],
        "net_operating_cash_flow": [30.0, 150.0, 30.0, 180.0, 50.0],
    })
    metrics.write_parquet(fin / "metrics" / "part.parquet")
    income.write_parquet(fin / "income" / "part.parquet")
    balance_sheet.write_parquet(fin / "balance_sheet" / "part.parquet")
    cash_flow.write_parquet(fin / "cash_flow" / "part.parquet")


def test_pit_three_statement_ttm_growth_and_parity(tmp_path):
    _write_four_table_financials(tmp_path)
    snapshot = load_fundamental_snapshot(tmp_path)
    assert snapshot is not None

    # 2026-04-20 合并比较期后仍应取当期 2026Q1:
    # rev_ttm = 300 + 1200 - 200 = 1300
    # profit_ttm = 40 + 120 - 20 = 140
    # ocf_ttm = 50 + 180 - 30 = 200
    # q_sales_yoy = (300 - 200) / 200 * 100 = 50.0
    # q_profit_yoy = (40 - 20) / 20 * 100 = 100.0
    row_apr = snapshot.filter(pl.col("announce_date") == "2026-04-20").to_dicts()[0]
    assert row_apr["revenue_ttm"] == 1300.0
    assert row_apr["profit_ttm"] == 140.0
    assert row_apr["ocf_ttm"] == 200.0
    assert row_apr["q_sales_yoy"] == 50.0
    assert row_apr["q_profit_yoy"] == 100.0
    assert abs(row_apr["ocf_margin_ttm"] - (200.0 / 1300.0)) < 1e-12
    assert abs(row_apr["roa_ttm"] - (140.0 / 2500.0)) < 1e-12
    assert abs(row_apr["ocf_assets_ttm"] - (200.0 / 2500.0)) < 1e-12
    assert row_apr["bps"] == 5.8  # 比较期 5.1 不得覆盖当期 5.8

    # 构造 320 个交易日面板以验证 242 日成长与双路径一致
    start = date(2025, 3, 1)
    dates = []
    cur = start
    while len(dates) < 320:
        if cur.weekday() < 5:
            dates.append(cur)
        cur += timedelta(days=1)
    panel = pl.DataFrame({
        "symbol": ["000001.SZ"] * len(dates),
        "date": dates,
        "open": [10.0] * len(dates),
        "high": [10.5] * len(dates),
        "low": [9.5] * len(dates),
        "close": [10.0] * len(dates),
        "raw_close": [10.0] * len(dates),
        "volume": [1000.0] * len(dates),
        "total_shares": [100.0] * len(dates),  # mcap = 1000.0
    })
    factors = [
        "pe_ttm", "ep_ttm", "ps_ttm", "pcf_ttm", "cash_yield_ttm",
        "ocf_margin_ttm", "roa_ttm", "ocf_assets_ttm",
        "q_sales_yoy", "q_profit_yoy",
        "sales_growth_242d", "profit_growth_242d", "ocf_growth_242d",
    ]
    attached = attach_fundamental_factors(panel, snapshot, factors)
    market = build_market_data_matrix(panel, field_columns={"raw_close", "total_shares"})
    matrices = build_fundamental_matrices(market, snapshot, factors)

    last = attached.tail(1).to_dicts()[0]
    np.testing.assert_allclose(last["pe_ttm"], 1000.0 / 140.0, rtol=1e-6)
    np.testing.assert_allclose(last["ep_ttm"], 140.0 / 1000.0, rtol=1e-6)
    np.testing.assert_allclose(last["ps_ttm"], 1000.0 / 1300.0, rtol=1e-6)
    np.testing.assert_allclose(last["pcf_ttm"], 1000.0 / 200.0, rtol=1e-6)
    np.testing.assert_allclose(last["cash_yield_ttm"], 200.0 / 1000.0, rtol=1e-6)
    np.testing.assert_allclose(last["sales_growth_242d"], (1300.0 - 1000.0) / 1000.0 * 100.0, rtol=1e-5)
    np.testing.assert_allclose(last["profit_growth_242d"], (140.0 - 100.0) / 100.0 * 100.0, rtol=1e-5)
    np.testing.assert_allclose(last["ocf_growth_242d"], (200.0 - 150.0) / 150.0 * 100.0, rtol=1e-5)

    for name in factors:
        mat = matrices[name]
        for idx, val in enumerate(attached[name].to_list()):
            if val is None:
                assert np.isnan(mat[idx, 0]), (name, idx, mat[idx, 0])
            else:
                np.testing.assert_allclose(mat[idx, 0], val, rtol=1e-5, err_msg=f"{name}[{idx}]")

    # 严格门控: 公告日 2026-04-20 当日不得生效新值 (仍为 2025-12-31 的 rev=1200)
    apr20 = attached.filter(pl.col("date") == date(2026, 4, 20)).to_dicts()[0]
    apr21 = attached.filter(pl.col("date") == date(2026, 4, 21)).to_dicts()[0]
    np.testing.assert_allclose(apr20["ps_ttm"], 1000.0 / 1200.0, rtol=1e-6)
    np.testing.assert_allclose(apr21["ps_ttm"], 1000.0 / 1300.0, rtol=1e-6)


def test_rank_rotation_helper_shortlist_and_rebalance_buffering():
    if str(BUILTIN_DIR) not in sys.path:
        sys.path.insert(0, str(BUILTIN_DIR))
    import _rank_rotation as rr

    labels = ("2026-01-02", "2026-01-05", "2026-01-06", "2026-02-02")
    assert rr.rebalance_dates_mask(labels, "monthly").tolist() == [True, False, False, True]
    assert rr.rebalance_dates_mask(labels, "weekly").tolist() == [True, True, False, True]
    assert rr.rebalance_dates_mask(labels, "every_n", 2).tolist() == [True, False, True, False]

    elig = np.ones((1, 4), dtype=bool)
    vals = np.array([[40.0, 10.0, 30.0, 20.0]])
    shortlist = rr.apply_shortlist_mask(elig, vals, -1, 2)
    assert shortlist[0].tolist() == [False, True, False, True]

    pct = rr.cross_section_percentile(np.array([[10.0, 10.0, 30.0]]), np.ones((1, 3), dtype=bool), 1)
    np.testing.assert_allclose(pct[0], [0.5, 0.5, 1.0])


def test_all_vq_strategies_load_and_screener_attaches_fundamentals(tmp_path):
    _write_four_table_financials(tmp_path)
    custom_dir = tmp_path / "strategies" / "custom"
    custom_dir.mkdir(parents=True)
    engine = StrategyEngine(strategy_dirs=[BUILTIN_DIR, RESEARCH_DIR, custom_dir])
    assert engine.load_errors() == []
    vq_ids = sorted(s["id"] for s in engine.list_strategies() if s["id"].startswith("vq_"))
    assert len(vq_ids) == 23

    panel = _synthetic_daily_panel(days=30).filter(pl.col("symbol") == "000001.SZ")
    max_d = panel["date"].max()
    shift_days = (date(2026, 5, 15) - max_d).days
    panel = panel.with_columns((pl.col("date") + timedelta(days=shift_days)).alias("date"))
    as_of = panel["date"].max()
    ctx = StrategyDataContext(
        asset_type="stock",
        timeframe="1d",
        as_of=as_of,
        current=panel.filter(pl.col("date") == as_of),
        history=panel,
    )
    res_pb = engine.run("vq_positive_roe_low_pb", ctx, overrides={"params": {"rebalance_mode": "daily"}})
    assert res_pb.total == 1
    res_ep = engine.run("vq_value_ep_bp", ctx, overrides={"params": {"min_amount_20d_yi": 0.0, "rebalance_only_entry": False}})
    assert res_ep.total == 1


def test_vq_small_cap_excludes_st_and_bj_before_top_n(tmp_path):
    custom_dir = tmp_path / "strategies" / "custom"
    custom_dir.mkdir(parents=True)
    engine = StrategyEngine(strategy_dirs=[BUILTIN_DIR, RESEARCH_DIR, custom_dir])
    assert engine.load_errors() == []

    start = date(2026, 10, 1)
    dates = []
    cur = start
    while len(dates) < 30:
        if cur.weekday() < 5:
            dates.append(cur)
        cur += timedelta(days=1)

    # ST 股和北交所股故意设置更小总市值 (2亿/3亿), 验证不会挤占有效小盘股 (5亿/6亿) 的 top_n 名额;
    # 且有效小盘股均低于引擎 DEFAULT_BASIC_FILTER 的 10亿/3元 默认门槛。
    specs = [
        ("000001.SZ", "*ST小盘", 2.0, 1.0e8),
        ("830001.BJ", "北交微盘", 2.5, 1.2e8),
        ("000002.SZ", "正常小甲", 2.0, 2.5e8),
        ("000003.SZ", "正常小乙", 2.0, 3.0e8),
        ("000004.SZ", "正常大盘", 10.0, 5.0e8),
    ]
    rows = []
    for sym, name, price, shares in specs:
        for d in dates:
            rows.append({
                "symbol": sym,
                "name": name,
                "date": d,
                "open": price,
                "high": price * 1.01,
                "low": price * 0.99,
                "close": price,
                "raw_close": price,
                "volume": 1e5,
                "amount": price * 1e5 * 100.0,
                "turnover_rate": 1.5,
                "total_shares": shares,
                "float_shares": shares,
            })
    panel = pl.DataFrame(rows).sort(["symbol", "date"])
    as_of = dates[-1]
    ctx = StrategyDataContext(
        asset_type="stock",
        timeframe="1d",
        as_of=as_of,
        current=panel.filter(pl.col("date") == as_of),
        history=panel,
    )
    res = engine.run(
        "vq_small_cap_rotation",
        ctx,
        overrides={"params": {"top_n": 2, "keep_n": 2, "rebalance_mode": "daily"}},
    )
    assert res.total == 2
    assert {row["symbol"] for row in res.rows} == {"000002.SZ", "000003.SZ"}


def test_vq_filters_before_entry_and_retention_ranks_with_effective_overrides():
    engine = StrategyEngine(strategy_dirs=[BUILTIN_DIR])
    strategy = engine.get("vq_small_cap_rotation")
    days = [date(2026, 3, 2), date(2026, 3, 3)]
    panel = pl.DataFrame({
        "symbol": ["000001.SZ", "000002.SZ", "000003.SZ"] * 2,
        "date": [day for day in days for _ in range(3)],
        "listing_date": [date(2026, 2, 24), date(2025, 1, 2), date(2024, 1, 2)] * 2,
        **{key: [10.] * 6 for key in ("open", "high", "low", "close", "raw_close", "volume")},
        "total_shares": [1e8, 2e8, 3e8] * 2,
    })
    market = build_market_data_matrix(panel, field_columns={"total_shares", "raw_close"})
    params = {"top_n": 1, "keep_n": 1}
    pipeline = MatrixStrategyPipeline()

    def run(**overrides):
        config = MatrixPipelineConfig(
            basic_filter={**strategy.basic_filter, **overrides},
            scoring={}, order_by="score", descending=True,
        )
        return pipeline.run(strategy.matrix_strategy, market, params, config)

    with MatrixComputeCache().activate(market):
        baseline = run()
        # Newly listed smallest stock must not displace the eligible holding.
        assert baseline.entry.tolist() == [[0, 1, 0], [0, 0, 0]]
        assert baseline.exit.tolist() == [[1, 0, 1], [0, 0, 0]]
        assert baseline.score[0].tolist() == [0., 100., 0.]
        assert run(exclude_new_days=0).entry[0].tolist() == [1, 0, 0]
        assert run(enabled=False).entry[0].tolist() == [1, 0, 0]
        assert run(market_cap_min=2.5e9).entry[0].tolist() == [0, 0, 1]
        np.testing.assert_array_equal(run().entry, baseline.entry)

    context = StrategyDataContext(
        asset_type="stock", timeframe="1d", as_of=days[0],
        current=panel.filter(pl.col("date") == days[0]), history=panel,
    )
    result = engine.run("vq_small_cap_rotation", context, params=params)
    assert [row["symbol"] for row in result.rows] == ["000002.SZ"]
    restricted = engine.run("vq_small_cap_rotation", context, params=params, pool=["000003.SZ"])
    assert [row["symbol"] for row in restricted.rows] == ["000003.SZ"]


def test_active_vq_rankings_use_their_own_listing_age_and_fail_closed_on_unknown():
    engine = StrategyEngine(strategy_dirs=[BUILTIN_DIR])
    day = date(2026, 3, 2)
    # Best raw score belongs to an unknown listing. The second stock is old
    # enough for the 60-day rules but not for the 120-day value strategy.
    ordered = [1., 2., 3.]
    panel = pl.DataFrame({
        "symbol": ["000001.SZ", "000002.SZ", "000003.SZ"],
        "date": [day] * 3,
        "listing_date": [None, day - timedelta(days=60), day - timedelta(days=120)],
        **{key: [10.] * 3 for key in ("open", "high", "low", "close", "raw_close", "volume")},
        "total_shares": [1e8, 2e8, 3e8], "float_shares": [1e8, 2e8, 3e8],
        "amount_mean_20d": [1.] * 3, "turnover_mean_20d": ordered,
        "turn_corr_20d": [-0.5, 0., 0.5], "log_float_mv": ordered,
        "pe_ttm": ordered, "ep_ttm": [1., 0.5, 1. / 3.],
        "pb_latest": ordered, "roe_latest": ordered,
    })
    market = build_market_data_matrix(panel, field_columns=set(panel.columns))
    for strategy_id in (
        "vq_low_turnover_20d",
        "vq_small_cap_low_price",
        "vq_price_turn_divergence",
        "vq_small_cap_rotation",
        "vq_small_cap_profitable",
        "vq_value_ep_bp",
        "vq_positive_roe_low_pb",
    ):
        strategy = engine.get(strategy_id)
        params = {"top_n": 1, "keep_n": 1}
        expected = [0, 0, 1] if strategy_id == "vq_value_ep_bp" else [0, 1, 0]
        config = MatrixPipelineConfig(
            basic_filter=strategy.basic_filter, scoring={}, order_by="score", descending=True,
        )
        result = MatrixStrategyPipeline().run(strategy.matrix_strategy, market, params, config)
        assert result.entry[0].tolist() == expected, strategy_id
        assert result.exit[0].tolist() == [1 - value for value in expected], strategy_id
        direct = strategy.matrix_strategy.compute_signals(market, params)
        np.testing.assert_array_equal(direct.entry, result.entry)


def test_pit_dividend_yield_ttm_staleness_and_parity(tmp_path):
    """验证分红 PIT 窗口去重、450天过期清零、公告日T+1门控与双路径一致。"""
    _write_four_table_financials(tmp_path)
    div_dir = tmp_path / "financials" / "dividends"
    div_dir.mkdir(parents=True, exist_ok=True)
    # 2022年报 -> 2023-06-15 (1.0)
    # 2023年报 -> 2024-06-13 (1.2, 仅隔364天, 按4季报告期窗口不应与2022年报重复累加)
    # 2024中报 -> 2024-10-15 (0.5, 与2023年报累加为1.7)
    # 2024-10-15 之后无分红, 满450天 (2026-01-08) 后应在次日 (2026-01-09) 清零
    pl.DataFrame({
        "symbol": ["000001.SZ"] * 3,
        "period_end": ["2022-12-31", "2023-12-31", "2024-06-30"],
        "announce_date": ["2023-06-15", "2024-06-13", "2024-10-15"],
        "cash_div_per_share": [1.0, 1.2, 0.5],
    }).write_parquet(div_dir / "part.parquet")

    snapshot = load_fundamental_snapshot(tmp_path)
    assert snapshot is not None
    r_2024_06 = snapshot.filter(pl.col("announce_date") == "2024-06-13").to_dicts()[0]
    assert abs(r_2024_06["dps_ttm"] - 1.2) < 1e-12
    assert r_2024_06["div_years_3y"] == 2.0
    r_2024_10 = snapshot.filter(pl.col("announce_date") == "2024-10-15").to_dicts()[0]
    assert abs(r_2024_10["dps_ttm"] - 1.7) < 1e-12
    assert r_2024_10["div_years_3y"] == 3.0
    r_stale = snapshot.filter(pl.col("announce_date") == "2026-01-08").to_dicts()[0]
    assert r_stale["dps_ttm"] == 0.0
    assert r_stale["div_years_3y"] == 0.0

    dates = [
        date(2024, 6, 13), date(2024, 6, 14),
        date(2024, 10, 15), date(2024, 10, 16),
        date(2026, 1, 8), date(2026, 1, 9),
    ]
    panel = pl.DataFrame({
        "symbol": ["000001.SZ"] * len(dates),
        "date": dates,
        "open": [20.0] * len(dates),
        "high": [20.5] * len(dates),
        "low": [19.5] * len(dates),
        "close": [20.0] * len(dates),
        "raw_close": [20.0] * len(dates),
        "volume": [1000.0] * len(dates),
    })
    factors = ["dividend_yield_ttm", "dividend_years_3y"]
    attached = attach_fundamental_factors(panel, snapshot, factors)
    market = build_market_data_matrix(panel, field_columns={"raw_close"})
    matrices = build_fundamental_matrices(market, snapshot, factors)

    expected_yields = [1.0 / 20.0 * 100.0, 1.2 / 20.0 * 100.0, 1.2 / 20.0 * 100.0, 1.7 / 20.0 * 100.0, 1.7 / 20.0 * 100.0, 0.0]
    expected_years = [1.0, 2.0, 2.0, 3.0, 3.0, 0.0]
    for i in range(len(dates)):
        np.testing.assert_allclose(attached["dividend_yield_ttm"][i], expected_yields[i], rtol=1e-5)
        np.testing.assert_allclose(matrices["dividend_yield_ttm"][i, 0], expected_yields[i], rtol=1e-5)
        np.testing.assert_allclose(attached["dividend_years_3y"][i], expected_years[i], rtol=1e-5)
        np.testing.assert_allclose(matrices["dividend_years_3y"][i, 0], expected_years[i], rtol=1e-5)



def test_new_schedule_only_enters_on_rebalance_days_unless_requested():
    if str(BUILTIN_DIR) not in sys.path:
        sys.path.insert(0, str(BUILTIN_DIR))
    from types import SimpleNamespace
    import _rank_rotation as rr
    labels = ("2025-01-02", "2025-01-03", "2025-01-06", "2025-02-03")
    market = SimpleNamespace(shape=(4, 2), timestamp_labels=labels)
    score = np.array([[9, 1], [1, 9], [9, 1], [1, 9]], dtype=float)
    def signals(strict):
        return rr.build_rotation_signal_matrix(market, np.ones_like(score, dtype=bool), score,
            top_n=1, keep_n=1, rebalance_only_entry=strict, rebalance_mode="monthly",
            entry_signal_id="in", exit_signal_id="out")
    assert signals(True).entry.tolist() == [[1, 0], [0, 0], [0, 0], [0, 1]]
    assert signals(False).entry.tolist() == [[1, 0], [0, 1], [1, 0], [0, 1]]
