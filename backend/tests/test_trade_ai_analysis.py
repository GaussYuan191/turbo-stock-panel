"""Unit tests for app.custom.trade_ai_analysis extension."""
from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import polars as pl
import pytest

from app.custom.trade_ai_analysis import analyzer, parser, service, store
from app.custom.trade_ai_analysis.schemas import (
    GenerateStrategyRequest,
    PairedTrade,
    ParseTradesRequest,
    TradingProfile,
)


def test_fifo_pair_partial_and_unmatched_sell():
    rows = [
        {"row": 1, "date": "2026-10-08", "symbol": "600519.SH", "name": "贵州茅台", "side": "buy", "qty": 200, "price": 1500.0, "fees": 10.0},
        {"row": 2, "date": "2026-10-12", "symbol": "600519.SH", "name": "贵州茅台", "side": "sell", "qty": 100, "price": 1560.0, "fees": 8.0},
        {"row": 3, "date": "2026-10-15", "symbol": "600519.SH", "name": "贵州茅台", "side": "sell", "qty": 150, "price": 1530.0, "fees": 12.0},
    ]
    paired, open_lots, unmatched = parser.fifo_pair_rows(rows)
    assert len(paired) == 2
    assert len(open_lots) == 0
    # 50 shares unmatched sell: never fabricate buy_price or realized_pnl
    assert len(unmatched) == 1
    assert unmatched[0].qty == 50.0
    assert unmatched[0].sell_price == 1530.0

    # Newest sell first
    assert paired[0].sell_date == "2026-10-15"
    assert paired[0].qty == 100.0
    assert paired[0].realized_pnl_pct == pytest.approx((3000 - 13) / 150000 * 100)

    assert paired[1].sell_date == "2026-10-12"
    assert paired[1].qty == 100.0
    assert paired[1].realized_pnl_pct == pytest.approx((6000 - 13) / 150000 * 100)


def test_parse_broker_csv_sandbox_gbk_and_skip_non_trades(tmp_path: Path):
    csv_content = (
        "成交日期,证券代码,证券名称,操作,成交数量,成交均价,手续费\n"
        "20261008,000001,平安银行,证券买入,1000,10.00,5.00\n"
        "20261009,204001,GC001,逆回购,1000,2.00,0.00\n"
        "20261014,000001,平安银行,证券卖出,1000,10.80,15.00\n"
    )
    res = parser.parse_trades_sandbox(
        ParseTradesRequest(source="csv", content_text=csv_content),
        tmp_path,
    )
    assert len(res.paired_trades) == 1
    assert res.skipped_count == 1
    t = res.paired_trades[0]
    assert t.symbol == "000001.SZ"
    assert t.realized_pnl == 780.0
    assert t.realized_pnl_pct == pytest.approx(7.8)


def test_privacy_sanitizer_strict_mode_strips_pii_and_yuan():
    diagnosis = {
        "summary": {"total_realized_pnl": 12345.0, "total_fees": 88.0, "win_rate_pct": 60.0},
        "top_wins": [
            {
                "symbol": "600519.SH",
                "name": "贵州茅台",
                "account": "资金账号1234567890",
                "realized_pnl": 8888.0,
                "realized_pnl_pct": 12.5,
                "fees": 20.0,
                "qty": 100,
                "buy_price": 1500.0,
                "sell_price": 1687.5,
                "note": "手机号13812345678",
            }
        ],
        "top_losses": [],
        "monthly_breakdown": [{"month": "2026-10", "total_pnl": 12345.0, "win_rate_pct": 60.0}],
    }
    profile = {"id": "pf_x", "initial_capital": 500000.0, "notes": "资金账号:9988776655"}
    d_out, p_out = parser.sanitize_for_llm(diagnosis, profile, privacy_mode="strict")

    assert "total_realized_pnl" not in d_out["summary"]
    assert "total_fees" not in d_out["summary"]
    assert d_out["summary"]["win_rate_pct"] == 60.0
    assert d_out["top_wins"][0]["symbol"] == "STOCK_01"
    assert "600519" not in str(d_out)
    assert "8888" not in str(d_out)
    assert "13812345678" not in str(d_out)
    assert "initial_capital" not in p_out
    assert "9988776655" not in p_out["notes"]


def test_analyzer_units_mfe_mae_and_post_exit(tmp_path: Path):
    bars = pl.DataFrame({
        "symbol": ["000001.SZ"] * 8,
        "date": [
            date(2026, 10, 8), date(2026, 10, 9), date(2026, 10, 12), date(2026, 10, 13),
            date(2026, 10, 14), date(2026, 10, 15), date(2026, 10, 16), date(2026, 10, 19),
        ],
        "open": [10.0, 10.1, 10.5, 10.8, 11.0, 11.2, 11.5, 12.0],
        "high": [10.2, 10.6, 11.2, 11.0, 11.4, 11.6, 12.1, 12.3],
        "low": [9.6, 9.9, 10.2, 10.6, 10.9, 11.0, 11.2, 11.8],
        "close": [10.0, 10.5, 10.8, 10.9, 11.1, 11.4, 11.8, 12.1],
        "raw_high": [10.2, 10.6, 11.2, 11.0, 11.4, 11.6, 12.1, 12.3],
        "raw_low": [9.6, 9.9, 10.2, 10.6, 10.9, 11.0, 11.2, 11.8],
        "raw_close": [10.0, 10.5, 10.8, 10.9, 11.1, 11.4, 11.8, 12.1],
        # change_pct is decimal ratio (0.0366 == 3.66%)
        "change_pct": [0.0366, 0.05, 0.028, 0.009, 0.018, 0.027, 0.035, 0.025],
        "amplitude": [0.06, 0.07, 0.09, 0.04, 0.04, 0.05, 0.08, 0.04],
        "ma20": [9.5, 9.6, 9.7, 9.8, 9.9, 10.0, 10.1, 10.2],
        "vol_ratio_5d": [1.5, 1.8, 1.2, 1.0, 1.1, 1.2, 1.3, 1.4],
        # turnover_rate in enriched is ALREADY percentage (5.0 == 5%)
        "turnover_rate": [5.0, 6.2, 4.1, 3.5, 3.2, 4.0, 5.1, 4.8],
        "rsi_14": [55.0, 60.0, 62.0, 63.0, 65.0, 68.0, 70.0, 72.0],
        "consecutive_limit_ups": [0, 0, 0, 0, 0, 0, 0, 0],
    })
    fake_repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        resolve_asset_type=lambda _sym: "stock",
        get_enriched_range=lambda *_a, **_kw: bars,
    )
    trade = PairedTrade(
        id="pt_1",
        symbol="000001.SZ",
        name="平安银行",
        buy_date="2026-10-08",
        sell_date="2026-10-12",
        buy_price=10.0,
        sell_price=10.8,
        qty=1000,
        fees=10.0,
        realized_pnl=790.0,
        realized_pnl_pct=8.0,
    )
    report = analyzer.diagnose_trades(fake_repo, [trade])
    assert report["coverage"]["aligned_count"] == 1
    at = report["aligned_trades"][0]
    assert at["buy_change_pct"] == 3.66
    assert at["buy_turnover_rate_pct"] == 5.0  # NOT multiplied by 100
    assert at["hold_trading_days"] == 2
    assert at["mfe_pct"] == 12.0  # (11.2 / 10.0 - 1) * 100
    assert at["mae_pct"] == -4.0  # (9.6 / 10.0 - 1) * 100
    # sell_date idx=2 (close=10.8); +3d idx=5 (11.4), +5d idx=7 (12.1)
    assert at["post_3d_return_pct"] == round((11.4 / 10.8 - 1) * 100, 2)
    assert at["post_5d_return_pct"] == round((12.1 / 10.8 - 1) * 100, 2)
    assert report["post_exit_stats"]["sold_too_early_rate_pct"] == 100.0


def test_analyzer_missing_market_data_never_fabricates_zero(tmp_path: Path):
    fake_repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        resolve_asset_type=lambda _sym: "stock",
        get_enriched_range=lambda *_a, **_kw: pl.DataFrame(),
        get_persisted_enriched_range=lambda *_a, **_kw: None,
    )
    trade = PairedTrade(
        id="pt_2",
        symbol="999999.SH",
        buy_date="2026-10-08",
        sell_date="2026-10-12",
        buy_price=10.0,
        sell_price=9.5,
        qty=100,
        realized_pnl=-50.0,
        realized_pnl_pct=-5.0,
    )
    report = analyzer.diagnose_trades(fake_repo, [trade])
    assert report["coverage"]["aligned_count"] == 0
    assert report["mfe_mae_stats"]["loss_mae_avg_pct"] is None
    assert report["post_exit_stats"]["post_5d_avg_pct"] is None


def test_store_path_traversal_rejected(tmp_path: Path):
    with pytest.raises(ValueError):
        store.get_session(tmp_path, "../evil")
    with pytest.raises(ValueError):
        store.save_session(tmp_path, {"id": "../evil", "title": "bad"})


def test_generate_strategy_auto_repair_retry(tmp_path: Path):
    bad_reply = "```python\nimport os\nMETA = {'id': 'ai_ta_test'}\n```"
    good_reply = '''```python
import polars as pl

META = {
    "id": "ai_ta_test12",
    "name": "测试回踩策略",
    "description": "测试策略",
    "tags": ["回踩"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": {"price_min": 5, "exclude_st": True},
    "params": [],
    "scoring": {"vol_ratio_5d": 1.0},
    "order_by": "score",
    "descending": True,
    "limit": 50,
}
EXECUTION_BACKEND = "polars_expr"
ENTRY_SIGNALS = []
EXIT_SIGNALS = []
STOP_LOSS = -0.06
MAX_HOLD_DAYS = 10

RULES = """
1. 收盘价站上 MA20
2. 量比大于 1
3. 止损 -6%
"""

def filter(df: pl.DataFrame, params: dict) -> pl.Expr:
    return (pl.col("close") > pl.col("ma20")) & (pl.col("vol_ratio_5d") > 1.0)
```
```json
{"name": "测试回踩策略", "description": "测试", "quantified_rules": ["close > ma20"], "manual_notes": []}
```'''

    req = GenerateStrategyRequest(
        profile=TradingProfile(),
        diagnosis={"summary": {"total_paired": 5}},
        strategy_id="ai_ta_test12",
        mode="optimized",
    )

    async def _run():
        events = []
        with patch.object(service.ai_provider, "ai_configured", return_value=True), patch.object(
            service.ai_provider,
            "generate_ai_text",
            new=AsyncMock(side_effect=[bad_reply, good_reply]),
        ):
            async for evt in service.generate_strategy_stream(req, tmp_path):
                events.append(evt)
        return events

    events = asyncio.run(_run())
    validations = [e for e in events if e["type"] == "validation"]
    assert len(validations) == 2
    assert validations[0]["valid"] is False
    assert validations[1]["valid"] is True
    result_evt = next(e for e in events if e["type"] == "result")
    assert result_evt["valid"] is True
    assert result_evt["risk_summary"]["stop_loss"] == -0.06
    assert result_evt["risk_summary"]["max_hold_days"] == 10


def test_parse_broker_statement_tsv_and_whitespace(tmp_path: Path):
    tsv_text = (
        "成交日期\t成交时间\t证券代码\t证券名称\t操作\t成交均价\t成交数量\t成交金额\t佣金\t印花税\t过户费\t发生金额\n"
        "2026-10-14\t09:42:18\t600036\t招商银行\t买入\t43.20\t600\t25920.00\t6.48\t0.00\t0.26\t-25926.74\n"
        "2026-11-05\t10:18:45\t000333\t美的集团\t买入\t74.50\t400\t29800.00\t7.45\t0.00\t0.00\t-29807.45\n"
        "2026-11-19\t14:06:11\t601088\t中国神华\t买入\t49.80\t500\t24900.00\t6.23\t0.00\t0.25\t-24906.48\n"
        "2026-12-03\t11:04:29\t000063\t中兴通讯\t买入\t26.80\t700\t18760.00\t5.00\t0.00\t0.00\t-18765.00\n"
        "2026-12-15\t13:52:37\t600036\t招商银行\t卖出\t44.60\t600\t26760.00\t6.69\t13.38\t0.27\t26739.66\n"
        "2026-12-22\t10:33:50\t000063\t中兴通讯\t买入\t27.10\t900\t24390.00\t6.10\t0.00\t0.00\t-24396.10"
    )
    space_text = tsv_text.replace("\t", "  ")

    for content in (tsv_text, space_text):
        res = parser.parse_trades_sandbox(
            ParseTradesRequest(source="csv", content_text=content),
            tmp_path,
        )
        assert len(res.paired_trades) == 1
        assert len(res.open_lots) == 4
        assert len(res.unmatched_sells) == 0
        pt = res.paired_trades[0]
        assert pt.symbol == "600036.SH"
        assert pt.realized_pnl == 812.92
        assert pt.realized_pnl_pct == pytest.approx(812.92 / 25920 * 100)
        open_syms = [o.symbol for o in res.open_lots]
        assert open_syms.count("000333.SZ") == 1
        assert open_syms.count("601088.SH") == 1
        assert open_syms.count("000063.SZ") == 2


def test_fill_boundaries_and_close_baseline_are_not_execution_efficiency(tmp_path):
    days = [date(2026, 10, d) for d in (8, 9, 12, 13, 14, 15, 16)]
    closes = [10.0, 10.90, 10.94, 11.0, 11.02, 11.09, 11.20]
    bars = pl.DataFrame({
        "symbol": ["000001.SZ"] * 7, "date": days,
        "raw_close": closes, "close": closes,
        "raw_low": [9.0, 10.10, *closes[2:]], "raw_high": [10.30, 11.40, *closes[2:]],
    })
    repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path),
        resolve_asset_type=lambda _: "stock", get_enriched_range=lambda *a, **kw: bars)
    trade = PairedTrade(id="synthetic", symbol="000001.SZ", buy_date=str(days[0]),
        sell_date=str(days[1]), buy_price=10.0, sell_price=10.20, qty=100, realized_pnl_pct=2)
    d = analyzer.diagnose_trades(repo, [trade])
    t = d["aligned_trades"][0]
    assert (t["mfe_pct"], t["mae_pct"]) == (14.0, -10.0)  # bounds, including pre/post execution
    assert d["mfe_mae_stats"]["basis"] == "daily_envelope_not_holding_extrema"
    assert d["mfe_mae_stats"]["avg_profit_capture_pct"] is None
    assert round((11.20 / 10.20 - 1) * 100, 2) == 9.80
    assert t["post_5d_return_pct"] == 2.75
    assert d["post_exit_stats"]["sold_too_early_rate_pct"] == 0
    assert d["post_exit_stats"]["basis"] == "adjusted_sell_session_close_to_future_close"
    missing = analyzer.diagnose_trades(repo, [trade.model_copy(update={"sell_date":"2026-10-10"})])
    assert missing["coverage"]["aligned_count"] == 0
    assert missing["aligned_trades"][0]["post_5d_return_pct"] is None


@pytest.mark.parametrize("mode,expect", [("optimized", True), ("faithful", False)])
def test_only_explicitly_selected_suggestions_reach_generator(tmp_path, mode, expect):
    req = GenerateStrategyRequest(profile=TradingProfile(), diagnosis={}, mode=mode,
        accepted_suggestions=[{"id": "keep", "title": "KEEP_SELECTED"}],
        ai_report_summary="SKIP_REJECTED")
    captured = []
    async def collect(messages, *_):
        captured.append(messages[-1]["content"])
        yield {"type":"done"}
    async def run():
        with patch.object(service.ai_provider, "ai_configured", return_value=True), patch.object(
            service, "_run_code_generation_with_repair", collect):
            return [e async for e in service.generate_strategy_stream(req, tmp_path)]
    asyncio.run(run())
    assert ("KEEP_SELECTED" in captured[0]) == expect
    assert "SKIP_REJECTED" not in captured[0]


def test_save_and_regime_backtest_use_real_contracts(tmp_path, monkeypatch):
    from app.backtest import worker
    from app.custom.trade_ai_analysis import ab_backtest as ab
    from app.custom.trade_ai_analysis.schemas import SaveStrategyRequest
    from app.services.regime_builder import regime_path

    assert SaveStrategyRequest(strategy_id="ai_fixture", code="x").research_only
    path = regime_path(tmp_path)
    path.parent.mkdir()
    pl.DataFrame({"date": [date(2026, 10, 8)], "state":["lean_strong"]}).write_parquet(path)
    assert ab._load_regime_map(tmp_path) == {"2026-10-08":"strong"}
    tasks = []
    def recv(task):
        tasks.append(task)
        return {"stats": {}, "trades":[{"entry_date":"2026-10-08", "pnl_pct":3.5, "pnl_amount":350}]}
    monkeypatch.setattr(worker, "run_worker_task", recv)
    report = ab.run_ab_regime_backtest(tmp_path, faithful_strategy_id="ai_f", optimized_strategy_id="ai_o",
        start="2026-10-08", end="2026-12-01", initial_capital=123456)
    assert [x["config"]["initial_capital"] for x in tasks] == [123456, 123456]
    assert report["optimized"]["by_regime"]["strong"]["avg_pnl_pct"] == 350.0
    assert report["optimized"]["top3_profit_share_pct"] == 100.0
    no_regime = ab.analyze_strategy_backtest_result(recv(tasks[0]), {})
    assert no_regime["by_regime"]["neutral"]["n_trades"] == 0
    assert any("缺少入场日" in w for w in no_regime["overfit_warnings"])


def test_fee_reverses_gross_winner_across_import_and_saved_history(tmp_path, monkeypatch):
    trade = parser._build_paired_trade(symbol="600000.SH", name="", account="", buy_date="2026-10-08",
        sell_date="2026-10-09", buy_price=10, sell_price=10.01, qty=100, fees=10, source="manual")
    assert trade.realized_pnl == -9
    assert trade.realized_pnl_pct == pytest.approx(-0.9)
    ledger_row = dict(trade.model_dump(), realized_pnl_pct=0.1)
    monkeypatch.setattr(parser.lots_domain, "load_closed_trades", lambda _: [ledger_row])
    imported = parser.parse_trades_sandbox(ParseTradesRequest(source="closed_trades"), tmp_path).paired_trades[0]
    assert ledger_row["realized_pnl_pct"] == 0.1  # original ledger not modified
    assert imported.realized_pnl_pct == pytest.approx(-0.9)
    repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path), resolve_asset_type=lambda _: "stock",
        get_enriched_range=lambda *a, **k: pl.DataFrame(), get_persisted_enriched_range=lambda *a, **k: None)
    report = analyzer.diagnose_trades(repo, [imported])
    assert report["summary"]["win_count"] == 0 and report["summary"]["loss_count"] == 1
    assert report["summary"]["win_rate_pct"] == 0
    assert not report["top_wins"] and report["top_losses"][0]["realized_pnl"] == -9


def test_ab_provider_receives_only_research_metrics_and_no_client_private_text(monkeypatch):
    from app.custom.trade_ai_analysis.schemas import AICritiqueABRequest
    captured = []
    async def stream(messages, **kwargs):
        captured.append(messages[-1]["content"])
        yield "fixture completed"
    monkeypatch.setattr(service.ai_provider, "ai_configured", lambda: False)
    monkeypatch.setattr(service.ai_router, "resolve_profile_override", lambda task: {
        "provider": "openai", "model": "reasoning-fixture", "api_key": "SYNTHETIC-SECRET"})
    assert service.task_ai_status("trade_ai.ab_critique") == {
        "ai_configured": True, "ai_provider": "openai", "ai_model": "reasoning-fixture"}
    monkeypatch.setattr(service.ai_provider, "stream_ai_text", stream)
    profile = TradingProfile(id="PRIVATE-IDENTIFIER", name="PRIVATE-NAME",
                             notes="PRIVATE-NOTE", initial_capital=246813.57)
    req = AICritiqueABRequest(profile=profile, ab_result={
        "faithful_strategy_id":"PRIVATE-STRATEGY", "faithful":{"stats":{"total_return":0.147856,
        "avg_pnl":123456.78, "raw_fills":"PRIVATE-TRADES"}}, "optimized":{},
        "deltas":{"win_rate":0.123}, "extra":"PRIVATE-EXTRA"})
    async def collect():
        return [e async for e in service.critique_ab_stream(req)]
    assert [event["type"] for event in asyncio.run(collect())][-2:] == ["parsed", "done"]
    assert "0.147856" in captured[0] and "0.123" in captured[0]
    for forbidden in ("PRIVATE", "initial_capital", "246813.57", "123456.78", "SYNTHETIC-SECRET"):
        assert forbidden not in captured[0]


def test_unknown_market_state_is_not_counted_as_range():
    from app.custom.trade_ai_analysis.ab_backtest import _bucket_regime
    assert _bucket_regime("range") == "neutral"
    assert _bucket_regime("unavailable") == "unknown"

def test_bearer_session_listing_is_aggregate_only_without_changing_local_ui(tmp_path, monkeypatch):
    from app.custom.trade_ai_analysis import list_sessions
    data = {"id":"local-id", "title":"private review title", "saved_strategies":[{"name":"private name"}],
            "created_at":"2026-10-08", "updated_at":"2026-10-09", "paired_count":1, "win_rate_pct":0,
            "payoff_ratio":None}
    monkeypatch.setattr(store, "list_sessions", lambda *_a, **_kw: [data])
    app = SimpleNamespace(state=SimpleNamespace(repo=SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))))
    req = SimpleNamespace(app=app, headers={"authorization":"Bearer synthetic-test-only"})
    result = list_sessions(req, limit=5)["sessions"][0]
    assert set(result) == {"created_at", "updated_at", "paired_count", "win_rate_pct", "payoff_ratio"}
    assert result["paired_count"] == 1 and result["win_rate_pct"] == 0
    assert list_sessions(SimpleNamespace(app=app, headers={}), limit=5)["sessions"] == [data]


def test_strategy_guide_context_uses_resolved_compiled_signal_columns(tmp_path: Path):
    from app.strategy import custom_signals

    custom_signals.save_one(tmp_path, {
        "id": "ma5_breakdown",
        "name": "跌破MA5",
        "kind": "both",
        "enabled": True,
        "column": "signal_ma5_breakdown",
        "conditions": [
            {"left": "close", "op": "<", "right": "field:ma5", "leftDays": 0, "rightDays": 0},
        ],
    })
    custom_signals.save_one(tmp_path, {
        "id": "my_custom_sig",
        "name": "我的自定义信号",
        "kind": "entry",
        "enabled": True,
        "conditions": [
            {"left": "close", "op": ">", "right": "10", "leftDays": 0, "rightDays": 0},
        ],
    })
    custom_signals.save_one(tmp_path, {
        "id": "disabled_sig",
        "name": "已禁用信号",
        "kind": "entry",
        "enabled": False,
        "conditions": [
            {"left": "close", "op": ">", "right": "10", "leftDays": 0, "rightDays": 0},
        ],
    })

    guide = service._build_strategy_guide_context(tmp_path)
    assert "`signal_ma5_breakdown`" in guide
    assert "`csg_my_custom_sig`" in guide
    assert "`csg_ma5_breakdown`" not in guide
    assert "`csg_disabled_sig`" not in guide


def test_generate_strategy_rejects_wrong_signal_prefix_and_repairs(tmp_path: Path):
    from app.strategy import custom_signals

    custom_signals.save_one(tmp_path, {
        "id": "ma5_breakdown",
        "name": "跌破MA5",
        "kind": "both",
        "enabled": True,
        "column": "signal_ma5_breakdown",
        "conditions": [
            {"left": "close", "op": "<", "right": "field:ma5", "leftDays": 0, "rightDays": 0},
        ],
    })

    def _strategy_code(exit_signal: str, extra: str = "") -> str:
        return f'''import polars as pl

META = {{
    "id": "ai_ta_sigfix",
    "name": "测试信号修复策略",
    "description": "测试",
    "tags": ["测试"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": {{"price_min": 5, "exclude_st": True}},
    "params": [],
    "scoring": {{}},
    "order_by": "score",
    "descending": True,
    "limit": 50,
}}
EXECUTION_BACKEND = "polars_expr"
ENTRY_SIGNALS = []
EXIT_SIGNALS = ["{exit_signal}"]
{extra}
STOP_LOSS = -0.06
MAX_HOLD_DAYS = 10

RULES = """
1. 测试规则
"""

def filter(df: pl.DataFrame, params: dict) -> pl.Expr:
    return pl.col("close") > pl.col("ma5")
'''

    valid, err, _norm, _meta = service._validate_generated_code(
        _strategy_code("csg_ma5_breakdown"), "ai_ta_sigfix", tmp_path
    )
    assert valid is False
    assert err is not None and "csg_ma5_breakdown" in err

    valid_req, err_req, _norm_req, _meta_req = service._validate_generated_code(
        _strategy_code("signal_ma5_breakdown", 'REQUIRED_FEATURES = {"csg_ma5_breakdown"}\n'),
        "ai_ta_sigfix",
        tmp_path,
    )
    assert valid_req is False
    assert err_req is not None and "csg_ma5_breakdown" in err_req

    bad_reply = (
        f"```python\n{_strategy_code('csg_ma5_breakdown')}```\n"
        '```json\n{"name": "测试", "description": "坏信号", "quantified_rules": [], "manual_notes": []}\n```'
    )
    good_reply = (
        f"```python\n{_strategy_code('signal_ma5_breakdown')}```\n"
        '```json\n{"name": "测试", "description": "好信号", "quantified_rules": [], "manual_notes": []}\n```'
    )
    req = GenerateStrategyRequest(
        profile=TradingProfile(),
        diagnosis={"summary": {"total_paired": 5}},
        strategy_id="ai_ta_sigfix",
        mode="optimized",
    )

    async def _run():
        events = []
        with patch.object(service.ai_provider, "ai_configured", return_value=True), patch.object(
            service.ai_provider,
            "generate_ai_text",
            new=AsyncMock(side_effect=[bad_reply, good_reply]),
        ):
            async for evt in service.generate_strategy_stream(req, tmp_path):
                events.append(evt)
        return events

    events = asyncio.run(_run())
    validations = [e for e in events if e["type"] == "validation"]
    assert len(validations) == 2
    assert validations[0]["valid"] is False
    assert "csg_ma5_breakdown" in validations[0]["error"]
    assert validations[1]["valid"] is True
    result_evt = next(e for e in events if e["type"] == "result")
    assert result_evt["valid"] is True
    assert "signal_ma5_breakdown" in result_evt["code"]


def test_ab_backtest_computes_dsr_and_pair_orthogonality(tmp_path: Path, monkeypatch):
    from datetime import timedelta

    import numpy as np

    from app.backtest import worker
    from app.custom.trade_ai_analysis import ab_backtest as ab

    base = date(2025, 1, 1)
    rng = np.random.default_rng(77)
    r = rng.normal(0.0005, 0.01, size=60)
    vals = 100000.0 * np.cumprod(1.0 + r)
    eq = [
        {"date": (base + timedelta(days=i)).isoformat(), "value": float(v)}
        for i, v in enumerate(vals)
    ]

    def fake_worker(task):
        return {
            "stats": {"sharpe": 0.6, "total_return": 0.05, "max_drawdown": -0.04, "n_trades": 25},
            "equity_curve": eq,
            "trades": [{"entry_date": "2025-01-05", "symbol": "600000.SH", "pnl_pct": 0.02, "pnl_amount": 200}],
        }

    monkeypatch.setattr(worker, "run_worker_task", fake_worker)
    # Run twice with different configs so distinct n_trials == 2 and DSR is evaluated
    ab.run_ab_regime_backtest(
        tmp_path,
        faithful_strategy_id="ai_f_dsr",
        optimized_strategy_id="ai_o_dsr",
        start="2025-01-01",
        end="2025-03-01",
        max_positions=5,
    )
    report = ab.run_ab_regime_backtest(
        tmp_path,
        faithful_strategy_id="ai_f_dsr",
        optimized_strategy_id="ai_o_dsr",
        start="2025-01-01",
        end="2025-03-01",
        max_positions=8,
    )
    assert report["pair_orthogonality"] is not None
    assert report["pair_orthogonality"]["pearson_corr"] == 1.0
    assert report["optimized"]["dsr"] is not None
    assert report["optimized"]["dsr"]["n_trials"] == 2
    assert any("高度同质" in w for w in report["optimized"]["overfit_warnings"])
    assert any("DSR" in w for w in report["optimized"]["overfit_warnings"])
