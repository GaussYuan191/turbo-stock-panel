"""自动策略跟踪执行器 & 同日成交原语契约测试。"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.paper import router as paper_router
from app.market_time import CN_TZ
from app.strategy import paper, paper_auto, paper_strategy_runner
from app.strategy.engine import StrategyResult
from app.tickflow.repository import DataStore, KlineRepository

DAY1 = date(2026, 9, 24)
DAY2 = DAY1 + timedelta(days=1)


def _bars_df(symbols: list[str], rows_by_sym: dict[str, list[tuple[date, float, float]]]) -> pl.DataFrame:
    recs = []
    for sym in symbols:
        for d, o, c in rows_by_sym[sym]:
            recs.append({
                "symbol": sym,
                "date": d,
                "open": o,
                "high": max(o, c),
                "low": min(o, c),
                "close": c,
                "volume": 100000.0,
                "amount": c * 100000.0,
            })
    return pl.DataFrame(recs)


def _enriched_frame(day: date, items: list[tuple[str, float]]) -> pl.DataFrame:
    return pl.DataFrame({
        "symbol": [s for s, _ in items],
        "date": [day] * len(items),
        "open": [p for _, p in items],
        "high": [p for _, p in items],
        "low": [p for _, p in items],
        "close": [p for _, p in items],
        "raw_close": [p for _, p in items],
        "volume": [100000.0] * len(items),
        "amount": [p * 100000.0 for _, p in items],
    })


class _FakeStrategyEngine:
    def __init__(self, strategies: dict, results: dict[str, StrategyResult]):
        self._strategies = strategies
        self._results = results

    def list_strategies(self, *, include_research: bool = False):
        return [s.meta for s in self._strategies.values()]

    def get(self, sid: str):
        if sid not in self._strategies:
            raise ValueError(f"unknown strategy: {sid}")
        return self._strategies[sid]

    def run(self, sid: str, context, **kwargs):
        return self._results[sid]


class _FakeRepo:
    def __init__(self, data_dir: Path, latest: date, frames: dict[date, pl.DataFrame]):
        self.store = DataStore(data_dir)
        self._latest = latest
        self._frames = frames

    def latest_enriched_date(self, asset_type: str = "stock"):
        return self._latest

    def get_enriched_latest(self):
        return self._frames.get(self._latest, pl.DataFrame())

    def resolve_asset_type(self, symbol: str) -> str:
        return "stock"


def _make_strat(sid: str, name: str, *, tags=None, stop_loss=None, take_profit=None, max_hold_days=None):
    return SimpleNamespace(
        meta={
            "id": sid,
            "name": name,
            "description": name,
            "tags": tags or [],
            "timeframes": ["1d"],
            "asset_types": ["stock"],
        },
        stop_loss=stop_loss,
        take_profit=take_profit,
        trailing_stop=None,
        trailing_take_profit_activate=None,
        trailing_take_profit_drawdown=None,
        max_hold_days=max_hold_days,
    )


def _setup_daily(tmp_path: Path, symbols: list[str], rows_by_sym: dict[str, list[tuple[date, float, float]]]):
    repo = KlineRepository(DataStore(tmp_path))
    repo.append_daily(_bars_df(symbols, rows_by_sym))


def test_execute_order_on_day_respects_t1_and_shows_holding(tmp_path: Path):
    sym = "600519.SH"
    _setup_daily(tmp_path, [sym], {
        sym: [
            (DAY1 - timedelta(days=1), 10.0, 10.0),
            (DAY1, 10.0, 10.2),
            (DAY2, 10.3, 10.6),
        ],
    })
    paper.create_account(tmp_path, 1_000_000.0, account_id="acc_t1", name="T1测试")

    order, fill, err = paper.execute_order_on_day(
        tmp_path, sym, "buy", day=DAY1.isoformat(), raw_price=10.2,
        account_id="acc_t1", qty=1000, order_type="close", source="auto_sync:test",
    )
    assert err is None and fill is not None and order["status"] == "filled"
    assert fill["date"] == DAY1.isoformat()
    assert fill["price"] == pytest.approx(paper.apply_slippage(10.2, "buy", 5.0))

    # 当日立刻有持仓, 但 T+1 当日不可卖
    pos = paper.load_positions(tmp_path, "acc_t1")[sym]
    assert pos["qty"] == 1000
    assert paper._available_of(pos, DAY1.isoformat()) == 0
    _, sell_fill_same_day, sell_err = paper.execute_order_on_day(
        tmp_path, sym, "sell", day=DAY1.isoformat(), raw_price=10.2,
        account_id="acc_t1", qty=1000, order_type="close", source="auto_sync:test_s1",
    )
    assert sell_fill_same_day is None and "T+1" in (sell_err or "")

    # 次日可卖
    _, sell_fill_next, sell_err_next = paper.execute_order_on_day(
        tmp_path, sym, "sell", day=DAY2.isoformat(), raw_price=10.6,
        account_id="acc_t1", qty=1000, order_type="close", source="auto_sync:test_s2",
    )
    assert sell_err_next is None and sell_fill_next is not None
    assert paper.load_positions(tmp_path, "acc_t1").get(sym, {}).get("qty", 0) == 0


def test_run_for_date_handles_many_picks_without_batch_truncation_and_is_idempotent(tmp_path: Path, monkeypatch):
    # 12 只候选 (> 5 只, 旧 monitor.py 会折叠为 _batch 丢失信号)
    symbols = [f"6000{i:02d}.SH" for i in range(1, 13)]
    rows_by_sym = {
        s: [(DAY1 - timedelta(days=1), 10.0, 10.0), (DAY1, 10.0, 10.2)]
        for s in symbols
    }
    _setup_daily(tmp_path, symbols, rows_by_sym)

    paper.create_account(tmp_path, 1_000_000.0, account_id="strat_many", name="多候选")
    paper_auto.create_auto_rule(tmp_path, {
        "name": "策略·多候选", "match_kind": "strategy", "match_id": "many_strat",
        "side": "auto", "size_mode": "pct_equity", "size_value": 10.0,
        "order_type": "market", "cooldown_days": 5, "max_positions": 5,
        "enabled": True,
    }, account_id="strat_many")

    # 第 1 只模拟涨停 (prev=10.0, raw=11.0 买不进), 应跳过并顺延买后续高分票
    day1_prices = [(symbols[0], 11.0)] + [(s, 10.2) for s in symbols[1:]]
    day1_frame = _enriched_frame(DAY1, day1_prices)
    result = StrategyResult(
        as_of=DAY1,
        strategy_id="many_strat",
        rows=[{"symbol": s, "raw_close": px, "close": px, "score": 100 - idx} for idx, (s, px) in enumerate(day1_prices)],
        total=12,
        scores={},
    )
    engine = _FakeStrategyEngine({"many_strat": _make_strat("many_strat", "多候选")}, {"many_strat": result})
    repo = _FakeRepo(tmp_path, DAY1, {DAY1: day1_frame})

    monkeypatch.setattr(
        "app.services.screener.ScreenerService.build_strategy_context",
        lambda self, eng, d, sids, **kw: SimpleNamespace(current=day1_frame, as_of=d),
    )

    summary = paper_strategy_runner.run_for_date(tmp_path, repo, engine, DAY1, mode="close")
    assert summary["evaluated"] == 1
    assert summary["buys"] == 5

    positions = paper.load_positions(tmp_path, "strat_many")
    assert symbols[0] not in positions  # 涨停拒单
    assert len([p for p in positions.values() if p["qty"] > 0]) == 5
    # 当日定版净值已写入
    nav_rows = paper.load_nav(tmp_path, "strat_many")
    assert len(nav_rows) == 1 and nav_rows[0]["date"] == DAY1.isoformat()

    # 重复执行幂等, 不重复下单
    again = paper_strategy_runner.run_for_date(tmp_path, repo, engine, DAY1, mode="close", force=True)
    assert again["buys"] == 0 and again["sells"] == 0


def test_run_for_date_exits_on_stop_loss_take_profit_and_signal(tmp_path: Path, monkeypatch):
    s_sl, s_tp, s_sig = "600001.SH", "600002.SH", "600003.SH"
    _setup_daily(tmp_path, [s_sl, s_tp, s_sig], {
        s_sl: [(DAY1, 10.0, 10.0), (DAY2, 9.2, 9.2)],   # -8% 止损 (非跌停, 可卖出)
        s_tp: [(DAY1, 10.0, 10.0), (DAY2, 10.9, 10.9)], # +9% 止盈
        s_sig: [(DAY1, 10.0, 10.0), (DAY2, 10.1, 10.1)],# 卖点信号
    })
    paper.create_account(tmp_path, 1_000_000.0, account_id="strat_exit", name="出场测试")
    paper_auto.create_auto_rule(tmp_path, {
        "name": "策略·出场", "match_kind": "strategy", "match_id": "exit_strat",
        "side": "auto", "size_mode": "pct_equity", "size_value": 10.0,
        "order_type": "market", "cooldown_days": 5, "max_positions": 5,
        "enabled": True,
    }, account_id="strat_exit")

    for sym in (s_sl, s_tp, s_sig):
        _, fill, err = paper.execute_order_on_day(
            tmp_path, sym, "buy", day=DAY1.isoformat(), raw_price=10.0,
            account_id="strat_exit", qty=1000, order_type="close",
        )
        assert err is None and fill is not None

    day2_frame = _enriched_frame(DAY2, [(s_sl, 9.2), (s_tp, 10.9), (s_sig, 10.1)])
    result = StrategyResult(
        as_of=DAY2,
        strategy_id="exit_strat",
        rows=[],
        total=0,
        scores={},
        exit_signal_hits=[{"symbol": s_sig, "signals": ["signal_ma5_breakdown"]}],
    )
    engine = _FakeStrategyEngine(
        {"exit_strat": _make_strat("exit_strat", "出场", stop_loss=-0.05, take_profit=0.08)},
        {"exit_strat": result},
    )
    repo = _FakeRepo(tmp_path, DAY2, {DAY2: day2_frame})
    monkeypatch.setattr(
        "app.services.screener.ScreenerService.build_strategy_context",
        lambda self, eng, d, sids, **kw: SimpleNamespace(current=day2_frame, as_of=d),
    )

    summary = paper_strategy_runner.run_for_date(tmp_path, repo, engine, DAY2, mode="close")
    assert summary["sells"] == 3
    positions = paper.load_positions(tmp_path, "strat_exit")
    assert all(p["qty"] == 0 for p in positions.values())


def test_tail_strategy_waits_until_1430_and_fills_in_tail_session(tmp_path: Path, monkeypatch):
    sym = "600519.SH"
    _setup_daily(tmp_path, [sym], {
        sym: [(DAY1 - timedelta(days=1), 10.0, 10.0), (DAY1, 10.0, 10.2)],
    })
    paper.create_account(tmp_path, 1_000_000.0, account_id="strat_tail", name="尾盘战法")
    paper_auto.create_auto_rule(tmp_path, {
        "name": "策略·尾盘战法", "match_kind": "strategy", "match_id": "closing_flat_stabilize",
        "side": "auto", "size_mode": "pct_equity", "size_value": 10.0,
        "order_type": "market", "cooldown_days": 5, "max_positions": 5,
        "enabled": True,
    }, account_id="strat_tail")

    day1_frame = _enriched_frame(DAY1, [(sym, 10.2)])
    result = StrategyResult(
        as_of=DAY1,
        strategy_id="closing_flat_stabilize",
        rows=[{"symbol": sym, "raw_close": 10.2, "close": 10.2, "score": 99}],
        total=1,
        scores={},
    )
    tail_strat = _make_strat("closing_flat_stabilize", "尾盘战法", tags=["尾盘"])
    assert paper_strategy_runner.is_tail_strategy(tail_strat) is True
    engine = _FakeStrategyEngine({"closing_flat_stabilize": tail_strat}, {"closing_flat_stabilize": result})
    repo = _FakeRepo(tmp_path, DAY1, {DAY1: day1_frame})
    monkeypatch.setattr(
        "app.services.screener.ScreenerService.build_strategy_context",
        lambda self, eng, d, sids, **kw: SimpleNamespace(current=day1_frame, as_of=d),
    )

    # 13:30 盘中: 尾盘策略暂不建仓
    monkeypatch.setattr(paper_strategy_runner, "cn_now", lambda: datetime.combine(DAY1, time(13, 30), tzinfo=CN_TZ))
    early = paper_strategy_runner.run_for_date(tmp_path, repo, engine, DAY1, mode="intraday", live_df=day1_frame)
    assert early["buys"] == 0

    # 14:45 尾盘: 立即建仓, 当日持仓立即可见
    monkeypatch.setattr(paper_strategy_runner, "cn_now", lambda: datetime.combine(DAY1, time(14, 45), tzinfo=CN_TZ))
    tail = paper_strategy_runner.run_for_date(tmp_path, repo, engine, DAY1, mode="tail", live_df=day1_frame)
    assert tail["buys"] == 1
    assert paper.load_positions(tmp_path, "strat_tail")[sym]["qty"] > 0


def test_patch_rule_run_strategies_api_and_after_close_mtm(tmp_path: Path, monkeypatch):
    sym = "600519.SH"
    _setup_daily(tmp_path, [sym], {
        sym: [(DAY1 - timedelta(days=1), 10.0, 10.0), (DAY1, 10.0, 10.0), (DAY2, 10.0, 10.8)],
    })
    paper.create_account(tmp_path, 1_000_000.0, account_id="strat_api", name="API测试")
    rule = paper_auto.create_auto_rule(tmp_path, {
        "name": "策略·API", "match_kind": "strategy", "match_id": "s_api",
        "side": "auto", "size_mode": "pct_equity", "size_value": 10.0,
        "order_type": "next_open", "cooldown_days": 5, "max_positions": 5,
        "enabled": True,
    }, account_id="strat_api")

    day2_frame = _enriched_frame(DAY2, [(sym, 10.8)])
    result = StrategyResult(
        as_of=DAY2,
        strategy_id="s_api",
        rows=[{"symbol": sym, "raw_close": 10.8, "close": 10.8, "score": 88}],
        total=1,
        scores={},
    )
    engine = _FakeStrategyEngine({"s_api": _make_strat("s_api", "API测试")}, {"s_api": result})
    repo = _FakeRepo(tmp_path, DAY2, {DAY2: day2_frame})
    monkeypatch.setattr(
        "app.services.screener.ScreenerService.build_strategy_context",
        lambda self, eng, d, sids, **kw: SimpleNamespace(current=day2_frame, as_of=d),
    )

    app = FastAPI()
    app.include_router(paper_router)
    app.state.repo = repo
    app.state.strategy_engine = engine
    c = TestClient(app)

    # PATCH 切换成交时机
    pr = c.patch(f"/api/paper/auto_rules/{rule['id']}?account=strat_api", json={"order_type": "close"})
    assert pr.status_code == 200 and pr.json()["rule"]["order_type"] == "close"

    # 重置回 next_open, 测试 run_strategies 一键升级为 market 并立即执行
    c.patch(f"/api/paper/auto_rules/{rule['id']}?account=strat_api", json={"order_type": "next_open"})
    rr = c.post("/api/paper/run_strategies", json={
        "trade_date": DAY2.isoformat(),
        "account": "strat_api",
        "switch_next_open_to_market": True,
        "force": True,
    })
    assert rr.status_code == 200, rr.text
    assert rr.json()["buys"] == 1

    # 收盘后 overview 与 compare 按最新定版 raw_close 估值, estimating=False
    ov = c.get("/api/paper/overview?account=strat_api").json()
    assert ov["estimating"] is False
    assert ov["holdings"][0]["last_price"] == pytest.approx(10.8)
    assert ov["sync_state"]["last_buy_count"] == 1

    cmp_row = c.get("/api/paper/compare").json()["accounts"][0]
    assert cmp_row["estimating"] is False
    assert cmp_row["order_type"] == "market"
    assert cmp_row["sync_state"]["last_run_date"] == DAY2.isoformat()


def test_split_entry_exit_fill_regime_gate_and_risk_overrides(tmp_path: Path, monkeypatch):
    s_hold, s_new1, s_new2 = "600001.SH", "600002.SH", "600003.SH"
    _setup_daily(tmp_path, [s_hold, s_new1, s_new2], {
        s_hold: [(DAY1, 10.0, 10.0), (DAY2, 9.3, 9.3)],
        s_new1: [(DAY1, 10.0, 10.0), (DAY2, 10.0, 10.0)],
        s_new2: [(DAY1, 10.0, 10.0), (DAY2, 10.0, 10.0)],
    })
    paper.create_account(tmp_path, 1_000_000.0, account_id="strat_cond", name="条件测试")
    rule = paper_auto.create_auto_rule(tmp_path, {
        "name": "策略·条件", "match_kind": "strategy", "match_id": "s_cond",
        "side": "auto", "size_mode": "pct_equity", "size_value": 20.0,
        "position_sizing": "equal", "max_exposure_pct": 0.6,
        "order_type": "close", "entry_fill": "close_t", "exit_fill": "open_t+1",
        "cooldown_days": 5, "max_positions": 5, "match_regime_label": True,
        "stop_loss": -0.05, "enabled": True,
    }, account_id="strat_cond")

    # 预先持有 s_hold，DAY2 跌 7% 触发规则级止损 (-5% 覆盖策略默认 -15%)
    _, fill, err = paper.execute_order_on_day(
        tmp_path, s_hold, "buy", day=DAY1.isoformat(), raw_price=10.0,
        account_id="strat_cond", qty=1000, order_type="close",
    )
    assert err is None and fill is not None

    day2_frame = _enriched_frame(DAY2, [(s_hold, 9.3), (s_new1, 10.0), (s_new2, 10.0)])
    result = StrategyResult(
        as_of=DAY2,
        strategy_id="s_cond",
        rows=[
            {"symbol": s_new1, "raw_close": 10.0, "close": 10.0, "score": 90},
            {"symbol": s_new2, "raw_close": 10.0, "close": 10.0, "score": 80},
        ],
        total=2,
        scores={},
    )
    strat = _make_strat("s_cond", "条件测试", stop_loss=-0.15)
    strat.meta["regime_label"] = "牛市进攻"
    engine = _FakeStrategyEngine({"s_cond": strat}, {"s_cond": result})
    repo = _FakeRepo(tmp_path, DAY2, {DAY2: day2_frame})
    monkeypatch.setattr(
        "app.services.screener.ScreenerService.build_strategy_context",
        lambda self, eng, d, sids, **kw: SimpleNamespace(current=day2_frame, as_of=d),
    )

    # T-1 环境为 weak -> 阻止牛市进攻新开仓，但不拦截 s_hold 止损挂单 (open_t+1 -> pending)
    monkeypatch.setattr(paper_strategy_runner, "_load_prev_regime_state", lambda *_a, **_kw: "weak")
    blocked = paper_strategy_runner.run_for_date(tmp_path, repo, engine, DAY2, mode="close")
    assert blocked["buys"] == 0 and blocked["pending"] == 1
    orders = paper.load_orders(tmp_path, "strat_cond")
    assert any(o["symbol"] == s_hold and o["side"] == "sell" and o["order_type"] == "next_open" for o in orders)

    # 切为清空环境过滤 + 修改 max_positions=2 + 清空 stop_loss 覆盖
    updated = paper_auto.update_auto_rule(
        tmp_path,
        rule["id"],
        {"match_regime_label": False, "regime_filter": None, "max_positions": 2, "stop_loss": None},
        account_id="strat_cond",
    )
    assert updated["max_positions"] == 2 and updated["stop_loss"] is None and updated["match_regime_label"] is False
    opened = paper_strategy_runner.run_for_date(tmp_path, repo, engine, DAY2, mode="close", force=True)
    # 已有 1 持仓 + max_positions=2 -> 只补买 1 只 (s_new1)
    assert opened["buys"] == 1
    assert paper.load_positions(tmp_path, "strat_cond")[s_new1]["qty"] > 0
