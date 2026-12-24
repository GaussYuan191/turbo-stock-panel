from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import polars as pl

from app.backtest.minute_replay import MinuteSignalReplayer
from app.services.screener import ScreenerService
from app.strategy.ai_generator import AIStrategyGenerator
from app.strategy.engine import StrategyDataContext, StrategyEngine


def _trading_days(n: int, end: date = date(2026, 12, 8)) -> list[date]:
    days: list[date] = []
    cur = end
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur)
        cur -= timedelta(days=1)
    return list(reversed(days))


def _build_synthetic_daily_and_30m() -> tuple[pl.DataFrame, pl.DataFrame]:
    """构造 140 天日线 + 15 天 30 分钟 K 线，精准触发模式 A + 30m 底背离 (S 级)。"""
    days = _trading_days(140)
    daily_rows: list[dict] = []
    for idx, d in enumerate(days):
        if idx < 110:
            close = 10.0 + idx * 0.02
        elif idx < 125:
            # 近 20 日冲高到 ~13.8
            close = 12.2 + (idx - 110) * 0.11
        elif idx < 136:
            # 温和回调至 MA20/MA60 附近 (~11.7)，回撤 ~15%
            close = 13.8 - (idx - 125) * 0.19
        else:
            # 近 4 日在支撑位企稳，today 小阳线 +0.8%, 成交额 3.5 亿
            close = 11.62 + (idx - 136) * 0.035

        op = close * (0.994 if idx == 139 else 1.002)
        hi = max(op, close) * 1.005
        lo = min(op, close) * 0.996
        daily_rows.append({
            "symbol": "000001.SZ",
            "date": d,
            "open": round(op, 4),
            "high": round(hi, 4),
            "low": round(lo, 4),
            "close": round(close, 4),
            "volume": 300000.0,
            "amount": 3.5e8,
            "raw_close": round(close, 4),
            "raw_high": round(hi, 4),
            "raw_low": round(lo, 4),
            "consecutive_limit_ups": 0,
            "consecutive_limit_downs": 0,
            "name": "平安银行",
            "total_shares": 1e10,
            "float_shares": 1e10,
        })

    # 额外加 2 只上涨股票使大盘 up_ratio > 40% (L1)
    for sym in ("600000.SH", "600036.SH"):
        for idx, d in enumerate(days[-5:]):
            c = 20.0 + idx * 0.2
            daily_rows.append({
                "symbol": sym,
                "date": d,
                "open": c * 0.995,
                "high": c * 1.005,
                "low": c * 0.992,
                "close": c,
                "volume": 100000.0,
                "amount": 2.0e8,
                "raw_close": c,
                "raw_high": c * 1.005,
                "raw_low": c * 0.992,
                "consecutive_limit_ups": 0,
                "consecutive_limit_downs": 0,
                "name": sym,
                "total_shares": 1e10,
                "float_shares": 1e10,
            })

    daily_df = pl.DataFrame(daily_rows)

    # 构造近 15 天 30m K 线 (每天 8 根, 共 120 根):
    # 前段先下行形成第一个更深的 MACD 绿柱谷，随后反弹再回踩新低但跌幅更浅 (真底背离)，最后 3 根企稳放量上攻
    m_days = days[-15:]
    bar_times = [
        time(10, 0), time(10, 30), time(11, 0), time(11, 30),
        time(13, 30), time(14, 0), time(14, 30), time(15, 0),
    ]
    closes_30m: list[float] = []
    # 120 根: 0..59 平稳 -> 60..85 急跌 (深绿柱) -> 86..97 反弹 -> 98..115 缓跌新低 (浅绿柱, 形成底背离) -> 116..118 (第5..7根) 企稳走强 -> 119 (第8根) 保持
    for i in range(120):
        if i < 60:
            closes_30m.append(12.8 - i * 0.005)
        elif i < 86:
            closes_30m.append(12.5 - (i - 60) * 0.032)  # 急跌至 11.67
        elif i < 98:
            closes_30m.append(11.67 + (i - 86) * 0.025)  # 反弹至 11.97
        elif i < 116:
            closes_30m.append(11.97 - (i - 98) * 0.016)  # 缓跌新低至 11.682
        elif i == 116:
            closes_30m.append(11.685)  # bar 5
        elif i == 117:
            closes_30m.append(11.70)  # bar 6
        elif i == 118:
            closes_30m.append(11.71)  # bar 7 (14:30) 站上 MA5
        else:
            closes_30m.append(11.72)  # bar 8 (15:00)

    m_rows: list[dict] = []
    idx = 0
    for d in m_days:
        for bt in bar_times:
            c = closes_30m[idx]
            # bar 7 (idx == 118) 放量 1.6x, 其余温和
            vol = 16000.0 if idx == 118 else 10000.0
            op = c - 0.02 if idx >= 116 else c + 0.005
            lo = min(op, c) - (0.002 if idx >= 117 else 0.01)
            hi = max(op, c) + 0.005
            m_rows.append({
                "symbol": "000001.SZ",
                "datetime": datetime.combine(d, bt),
                "open": round(op, 4),
                "high": round(hi, 4),
                "low": round(lo, 4),
                "close": round(c, 4),
                "volume": vol,
                "amount": vol * c * 100.0,
            })
            idx += 1

    return daily_df, pl.DataFrame(m_rows)


def test_aggregate_1m_to_30m_bucketing():
    d = date(2026, 12, 8)
    rows = [
        {"symbol": "000001.SZ", "datetime": datetime.combine(d, time(9, 31)), "open": 10.0, "high": 10.5, "low": 9.9, "close": 10.2, "volume": 100.0, "amount": 1e5},
        {"symbol": "000001.SZ", "datetime": datetime.combine(d, time(10, 0)), "open": 10.2, "high": 10.6, "low": 10.1, "close": 10.4, "volume": 200.0, "amount": 2e5},
        {"symbol": "000001.SZ", "datetime": datetime.combine(d, time(14, 15)), "open": 10.3, "high": 10.5, "low": 10.2, "close": 10.45, "volume": 150.0, "amount": 1.5e5},
        {"symbol": "000001.SZ", "datetime": datetime.combine(d, time(14, 30)), "open": 10.45, "high": 10.7, "low": 10.4, "close": 10.6, "volume": 250.0, "amount": 2.5e5},
    ]
    out = ScreenerService._aggregate_1m_to_30m(pl.DataFrame(rows))
    assert out.height == 2
    assert out["datetime"].dt.time().to_list() == [time(10, 0), time(14, 30)]
    assert out["open"].to_list() == [10.0, 10.3]
    assert out["high"].to_list() == [10.6, 10.7]
    assert out["low"].to_list() == [9.9, 10.2]
    assert out["close"].to_list() == [10.4, 10.6]
    assert out["volume"].to_list() == [300.0, 400.0]


def test_custom_30m_reversal_scanner_safety_load_and_pick():
    strat_path = Path(__file__).resolve().parents[1] / "app" / "strategy" / "builtin" / "custom_30m_reversal_scanner.py"
    code = strat_path.read_text(encoding="utf-8")
    AIStrategyGenerator._validate_safety(code)

    engine = StrategyEngine(strategy_dirs=[strat_path.parent])
    assert engine.has("custom_30m_reversal_scanner")
    sdef = engine.get("custom_30m_reversal_scanner")
    assert sdef.execution_backend == "minute_filter"
    assert sdef.minute_freq == "30m"
    assert sdef.minute_history_days == 15
    assert sdef.minute_daily_bars == 140
    assert callable(sdef.preselect_symbols_fn)

    daily_df, m30_df = _build_synthetic_daily_and_30m()
    preselected = engine.minute_preselect_symbols(["custom_30m_reversal_scanner"], daily_df, freq="30m")
    assert preselected == ["000001.SZ"]

    current = daily_df.filter(pl.col("date") == date(2026, 12, 8))
    ctx = StrategyDataContext(
        asset_type="stock",
        timeframe="1m",
        as_of=date(2026, 12, 8),
        current=current,
        history=pl.DataFrame(),
        daily_history=daily_df,
        minute_30m_history=m30_df,
    )
    res = engine.run("custom_30m_reversal_scanner", ctx)
    assert len(res.rows) == 1
    hit = res.rows[0]
    assert hit["symbol"] == "000001.SZ"
    assert hit["mode"] == "A"
    assert hit["stop_loss"] < hit["close"]
    assert hit["rr_ratio"] >= 1.5
    assert hit["tp1"] > hit["close"]

    # 验证第8根 (15:00) 尾盘跳水 > 1.5% 时直接拒绝建仓
    plunge_df = m30_df.with_columns(
        pl.when(pl.col("datetime") == datetime(2026, 12, 8, 15, 0))
        .then(pl.col("close") * 0.97)
        .otherwise(pl.col("close"))
        .alias("close")
    )
    ctx_plunge = StrategyDataContext(
        asset_type="stock",
        timeframe="1m",
        as_of=date(2026, 12, 8),
        current=current,
        history=pl.DataFrame(),
        daily_history=daily_df,
        minute_30m_history=plunge_df,
    )
    res_plunge = engine.run("custom_30m_reversal_scanner", ctx_plunge)
    assert res_plunge.rows == []


def test_30m_scan_requires_confirmation_on_the_requested_day():
    strat_path = Path(__file__).resolve().parents[1] / "app" / "strategy" / "builtin" / "custom_30m_reversal_scanner.py"
    engine = StrategyEngine(strategy_dirs=[strat_path.parent])
    daily, bars = _build_synthetic_daily_and_30m()
    target = date(2026, 12, 8)
    current = daily.filter(pl.col("date") == target)
    missing_bar_sets = [
        bars.filter(pl.col("datetime").dt.date() < target),
        bars.filter(pl.col("datetime") != datetime.combine(target, time(14, 30))),
    ]
    for incomplete_bars in missing_bar_sets:
        ctx = StrategyDataContext(
            asset_type="stock", timeframe="1m", as_of=target, current=current,
            history=pl.DataFrame(), daily_history=daily, minute_30m_history=incomplete_bars,
        )
        assert engine.run("custom_30m_reversal_scanner", ctx).rows == []


def test_30m_replay_uses_prior_daily_window_and_completed_beijing_bars():
    strat_path = Path(__file__).resolve().parents[1] / "app" / "strategy" / "builtin" / "custom_30m_reversal_scanner.py"
    engine = StrategyEngine(strategy_dirs=[strat_path.parent])
    strategy = engine.get("custom_30m_reversal_scanner")
    daily, bars = _build_synthetic_daily_and_30m()
    offset = date(2024, 12, 10) - daily["date"].max()
    daily = daily.with_columns((pl.col("date") + offset).alias("date"))
    bars = bars.with_columns((pl.col("datetime") + offset).alias("datetime"))
    previous = daily["date"].max()
    target = previous + timedelta(days=1)
    target_rows = daily.filter(pl.col("date") == previous).with_columns(pl.lit(target).alias("date"))
    panel = pl.concat([daily, target_rows])
    minute_rows = []
    for bar in bars.to_dicts():
        end = bar["datetime"] + timedelta(days=bar["datetime"].date() == previous)
        for minute in range(29, -1, -1):
            minute_rows.append({
                **bar, "datetime": end - timedelta(minutes=minute), "volume": bar["volume"] / 30,
            })
    history = pl.DataFrame(minute_rows)
    available_dates = sorted(history["datetime"].dt.date().unique().to_list())
    repo = SimpleNamespace(
        list_minute_dates=lambda start, end, _: [day for day in available_dates if start <= day <= end],
        get_minute_by_dates=lambda _, days, __: history.filter(pl.col("datetime").dt.date().is_in(days)),
    )

    def check_minute(raw, result, evaluate):
        assert [row["symbol"] for row in result.rows] == ["000001.SZ"]
        cutoff = datetime.combine(target, time(14, 29))
        assert evaluate(raw.filter(pl.col("datetime") <= cutoff)).rows == []

    evidence = SimpleNamespace(
        minute_sample_days=set, record_frame=lambda *args: None, check_minute=check_minute,
    )
    result = MinuteSignalReplayer(SimpleNamespace(repo=repo), engine).replay(
        strategy, panel=panel, start=target, end=target, params={}, overrides={}, evidence=evidence,
    )
    assert [(hit.trade_date, hit.symbol, hit.trigger_time) for hit in result.hits] == [
        (target, "000001.SZ", "15:00"),
    ]


def test_market_level_excludes_st_limit_downs():
    import importlib.util

    strat_path = Path(__file__).resolve().parents[1] / "app" / "strategy" / "builtin" / "custom_30m_reversal_scanner.py"
    spec = importlib.util.spec_from_file_location("custom_30m_reversal_scanner", strat_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    d = date(2026, 12, 8)
    rows: list[dict] = []
    # 50 rising normal stocks -> up_ratio > 0.40
    for i in range(50):
        rows.append({
            "symbol": f"600{i:03d}.SH",
            "date": d,
            "close": 10.2,
            "prev_close": 10.0,
            "change_pct": 0.02,
            "consecutive_limit_downs": 0,
            "name": f"正常上涨{i}",
        })
    # 23 non-ST limit downs (< 25)
    for i in range(23):
        rows.append({
            "symbol": f"000{i:03d}.SZ",
            "date": d,
            "close": 9.0,
            "prev_close": 10.0,
            "change_pct": -0.10,
            "consecutive_limit_downs": 1,
            "name": f"普通跌停{i}",
        })
    # 6 ST/退 limit downs (must be excluded from limit_down_cnt)
    for i, st_name in enumerate(["*ST风险", "ST样本", "退市整理", "*ST测试A", "ST测试B", "退市示例"]):
        rows.append({
            "symbol": f"300{i:03d}.SZ",
            "date": d,
            "close": 4.75,
            "prev_close": 5.0,
            "change_pct": -0.05,
            "consecutive_limit_downs": 1,
            "name": st_name,
        })

    lv, up_ratio, ld_cnt = mod._compute_market_level(pl.DataFrame(rows))
    assert up_ratio > 0.40
    assert ld_cnt == 23
    assert lv == 1

    # Add 2 more non-ST limit downs -> 25 non-ST limit downs triggers L3
    extra = pl.DataFrame([
        {
            "symbol": "001001.SZ",
            "date": d,
            "close": 9.0,
            "prev_close": 10.0,
            "change_pct": -0.10,
            "consecutive_limit_downs": 1,
            "name": "新增跌停1",
        },
        {
            "symbol": "001002.SZ",
            "date": d,
            "close": 9.0,
            "prev_close": 10.0,
            "change_pct": -0.10,
            "consecutive_limit_downs": 1,
            "name": "新增跌停2",
        },
    ])
    lv3, _, ld_cnt3 = mod._compute_market_level(pl.concat([pl.DataFrame(rows), extra]))
    assert ld_cnt3 == 25
    assert lv3 == 3


def test_mode_a_tp1_cap_and_retr20_params():
    strat_path = Path(__file__).resolve().parents[1] / "app" / "strategy" / "builtin" / "custom_30m_reversal_scanner.py"
    engine = StrategyEngine(strategy_dirs=[strat_path.parent])
    daily_df, m30_df = _build_synthetic_daily_and_30m()
    current = daily_df.filter(pl.col("date") == date(2026, 12, 8))

    ctx = StrategyDataContext(
        asset_type="stock",
        timeframe="1m",
        as_of=date(2026, 12, 8),
        current=current,
        history=pl.DataFrame(),
        daily_history=daily_df,
        minute_30m_history=m30_df,
    )

    # Default tp1_cap_a_pct = 4.5 allows tp1 up to +4.5%
    res_default = engine.run("custom_30m_reversal_scanner", ctx)
    assert len(res_default.rows) == 1
    hit_default = res_default.rows[0]
    assert hit_default["tp1"] > round(hit_default["close"] * 1.025, 4)
    assert hit_default["tp1"] <= round(hit_default["close"] * 1.045, 4) + 1e-4

    # Tightening tp1_cap_a_pct to 2.5 caps tp1 at +2.5%
    res_cap25 = engine.run("custom_30m_reversal_scanner", ctx, params={"tp1_cap_a_pct": 2.5})
    assert len(res_cap25.rows) == 1
    hit_cap25 = res_cap25.rows[0]
    assert hit_cap25["tp1"] <= round(hit_cap25["close"] * 1.025, 4) + 1e-4

    # When 0.382 drop retracement is strictly between +2.5% and +4.5%, tp1 equals entry + 0.382*(high20 - entry)
    peak_high = round(11.72 * 1.09, 4)
    daily_mid = daily_df.with_columns(
        pl.when(pl.col("symbol") == "000001.SZ")
        .then(pl.min_horizontal(pl.col("high"), pl.lit(peak_high)))
        .otherwise(pl.col("high"))
        .alias("high")
    )
    ctx_mid = StrategyDataContext(
        asset_type="stock",
        timeframe="1m",
        as_of=date(2026, 12, 8),
        current=daily_mid.filter(pl.col("date") == date(2026, 12, 8)),
        history=pl.DataFrame(),
        daily_history=daily_mid,
        minute_30m_history=m30_df,
    )
    res_mid = engine.run("custom_30m_reversal_scanner", ctx_mid)
    assert len(res_mid.rows) == 1
    hit_mid = res_mid.rows[0]
    expected_tp1 = round(hit_mid["close"] + 0.382 * (peak_high - hit_mid["close"]), 4)
    assert abs(hit_mid["tp1"] - expected_tp1) <= 1e-4

    # Raising retr20_min_pct above ~15% excludes 000001.SZ
    pre_narrow = engine.minute_preselect_symbols(
        ["custom_30m_reversal_scanner"],
        daily_df,
        params_map={"custom_30m_reversal_scanner": {"retr20_min_pct": 20.0, "retr20_max_pct": 25.0}},
        freq="30m",
    )
    assert pre_narrow == []


def test_select_options_are_strings_and_preselect_respects_basic_filter():
    strat_path = Path(__file__).resolve().parents[1] / "app" / "strategy" / "builtin" / "custom_30m_reversal_scanner.py"
    engine = StrategyEngine(strategy_dirs=[strat_path.parent])
    sdef = engine.get("custom_30m_reversal_scanner")

    assert sdef.basic_filter["amount_min"] is None
    amount_rule = next(p for p in sdef.meta["params"] if p["id"] == "min_amount_yi")
    assert amount_rule["default"] == 2.0
    for p in sdef.meta["params"]:
        if p.get("type") == "select":
            opts = p.get("options") or []
            assert all(isinstance(o, str) for o in opts)
            assert p.get("default") in opts

    daily_df, _ = _build_synthetic_daily_and_30m()
    # 000001.SZ has amount = 3.5e8 -> excluded when basic_filter amount_min is raised to 5e8
    pre_high_amt = engine.minute_preselect_symbols(
        ["custom_30m_reversal_scanner"],
        daily_df,
        overrides_map={"custom_30m_reversal_scanner": {"basic_filter": {"amount_min": 5e8}}},
        freq="30m",
    )
    assert pre_high_amt == []

    # Restored when amount_min is lowered to 1e8 or basic_filter disabled
    pre_low_amt = engine.minute_preselect_symbols(
        ["custom_30m_reversal_scanner"],
        daily_df,
        overrides_map={"custom_30m_reversal_scanner": {"basic_filter": {"amount_min": 1e8}}},
        freq="30m",
    )
    assert pre_low_amt == ["000001.SZ"]
    pre_disabled = engine.minute_preselect_symbols(
        ["custom_30m_reversal_scanner"],
        daily_df,
        overrides_map={"custom_30m_reversal_scanner": {"basic_filter": {"enabled": False}}},
        freq="30m",
    )
    assert pre_disabled == ["000001.SZ"]


def test_30m_daily_liquidity_uses_raw_price_lower_bound_when_amount_is_missing():
    strat_path = Path(__file__).resolve().parents[1] / "app" / "strategy" / "builtin" / "custom_30m_reversal_scanner.py"
    engine = StrategyEngine(strategy_dirs=[strat_path.parent])
    daily, bars = _build_synthetic_daily_and_30m()
    sid = "custom_30m_reversal_scanner"
    target = date(2026, 12, 8)
    day_row = (pl.col("symbol") == "000001.SZ") & (pl.col("date") == target)
    no_amount = daily.with_columns(
        pl.when(day_row).then(None).otherwise(pl.col("amount")).alias("amount")
    )
    assert engine.minute_preselect_symbols([sid], no_amount, freq="30m") == ["000001.SZ"]
    ctx = StrategyDataContext(
        asset_type="stock", timeframe="1m", as_of=target,
        current=no_amount.filter(pl.col("date") == target),
        history=pl.DataFrame(), daily_history=no_amount, minute_30m_history=bars,
    )
    row = engine.run(sid, ctx).rows[0]
    assert row["symbol"] == "000001.SZ"
    assert row["amount"] is None

    illiquid = no_amount.with_columns(
        pl.when(day_row).then(5.0).otherwise(pl.col("raw_low")).alias("raw_low")
    )
    assert engine.minute_preselect_symbols([sid], illiquid, freq="30m") == []
    known_low = daily.with_columns(
        pl.when(day_row).then(1e8).otherwise(pl.col("amount")).alias("amount")
    )
    assert engine.minute_preselect_symbols([sid], known_low, freq="30m") == []


