"""Tests for P2-1 (SQLite research index), P2-2 (XLSX parser, T+0 detection,
corporate action warnings, portfolio risk), and P2-3 (Polars spawn worker isolation).
"""
from __future__ import annotations

import base64
import importlib.util
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import cockpit as cockpit_api
from app.api import settings as settings_api
from app.config import settings
from app.custom.assistant import tools as assistant_tools
from app.custom.trade_ai_analysis import parser as trade_parser
from app.custom.trade_ai_analysis.schemas import ParseTradesRequest
from app.services import api_gateway, polars_worker, portfolio_risk, research_index
from app.services.screener import ScreenerService


def _build_minimal_xlsx(rows: list[list[str]]) -> bytes:
    """Build a valid minimal .xlsx workbook with sharedStrings + sheet1 using stdlib only."""
    shared: list[str] = []
    shared_idx: dict[str, int] = {}

    def _ss_index(text: str) -> int:
        if text not in shared_idx:
            shared_idx[text] = len(shared)
            shared.append(text)
        return shared_idx[text]

    def _col_letter(idx: int) -> str:
        return chr(ord("A") + idx)

    row_xml_parts: list[str] = []
    for r_i, row in enumerate(rows, start=1):
        cells: list[str] = []
        for c_i, val in enumerate(row):
            ref = f"{_col_letter(c_i)}{r_i}"
            idx = _ss_index(val)
            cells.append(f'<c r="{ref}" t="s"><v>{idx}</v></c>')
        row_xml_parts.append(f'<row r="{r_i}">{"".join(cells)}</row>')

    ss_items = "".join(f"<si><t>{s}</t></si>" for s in shared)
    shared_xml = f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{ss_items}</sst>'
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_xml_parts)}</sheetData></worksheet>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/sharedStrings.xml", shared_xml.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml.encode("utf-8"))
    return buf.getvalue()


# ── P2-1: SQLite Research Index & Assistant Tool ─────────────────────────────

def test_research_index_rebuild_and_cross_module_search(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(
        research_index.lots_domain,
        "load_closed_trades",
        lambda _dd: [
            {
                "id": "t1",
                "symbol": "600036.SH",
                "name": "招商银行",
                "buy_date": "2026-12-01",
                "sell_date": "2026-12-05",
                "realized_pnl": -800.0,
                "realized_pnl_pct": -3.5,
                "behavior_tags": ["追高"],
                "note": "早盘冲高追入",
            },
            {
                "id": "t2",
                "symbol": "000333.SZ",
                "name": "美的集团",
                "buy_date": "2026-12-10",
                "sell_date": "2026-12-15",
                "realized_pnl": 1200.0,
                "realized_pnl_pct": 5.0,
                "behavior_tags": ["回踩低吸"],
                "note": "按计划执行",
            },
        ],
    )
    monkeypatch.setattr(
        research_index.journal_svc,
        "list_entries",
        lambda limit=500: [
            {
                "trade_date": "2026-12-01",
                "mood": "焦躁",
                "discipline_score": 55.0,
                "summary": "弱势追高亏损复盘",
                "tomorrow_plans": [{"target": "600036.SH", "condition": "回踩10日线", "action": "低吸"}],
            }
        ],
    )
    monkeypatch.setattr(
        research_index.regime_builder,
        "load_regime_history",
        lambda _dd: [
            {"date": "2026-12-01", "state": "weak"},
            {"date": "2026-12-10", "state": "strong"},
        ],
    )

    stats = research_index.rebuild_index(tmp_path)
    assert stats["closed_trades"] == 2
    assert stats["journal_entries"] == 1
    assert research_index.index_db_path(tmp_path).is_file()

    # Cross-module filter: weak regime + 追高 tag
    res = research_index.search_trading_memory(tmp_path, regime="weak", tag="追高")
    assert len(res["trades"]) == 1
    assert res["trades"][0]["symbol"] == "600036.SH"
    assert len(res["journal_entries"]) == 1
    assert res["journal_entries"][0]["trade_date"] == "2026-12-01"

    # Assistant tool integration
    ctx = assistant_tools.ToolContext(repo=None, engine=None, data_dir=tmp_path)
    tool_res = assistant_tools._search_trading_memory({"query": "招商银行", "regime": "weak"}, ctx)
    assert tool_res["total_hits"] >= 1
    summary = assistant_tools.summarize_tool_result("search_trading_memory", {"ok": True, "result": tool_res})
    assert "命中" in summary

    # Cockpit API + gateway read:trading check
    assert api_gateway.required_scope("GET", "/api/cockpit/memory/search") == "read:trading"
    assert api_gateway.required_scope("POST", "/api/cockpit/memory/rebuild") is None
    app = FastAPI()
    app.include_router(cockpit_api.router)
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    with TestClient(app) as client:
        r = client.get("/api/cockpit/memory/search?regime=weak&tag=追高")
        assert r.status_code == 200
        assert len(r.json()["trades"]) == 1
        rb = client.post("/api/cockpit/memory/rebuild")
        assert rb.status_code == 200 and rb.json()["ok"] is True


# ── P2-2: XLSX Parsing, T+0 Detection, Corp Action Warnings, Portfolio Risk ─

def test_xlsx_broker_upload_and_t0_and_corporate_action_warnings(tmp_path: Path):
    xlsx_bytes = _build_minimal_xlsx([
        ["成交日期", "证券代码", "证券名称", "操作", "成交均价", "成交数量", "佣金"],
        ["2026-12-10", "600036", "招商银行", "买入", "40.00", "500", "5.00"],
        ["2026-12-10", "600036", "招商银行", "卖出", "41.00", "500", "15.00"],
        ["2026-12-11", "000333", "美的集团", "买入", "80.00", "100", "5.00"],
        ["2026-12-25", "000333", "美的集团", "卖出", "40.00", "100", "10.00"],
    ])
    req = ParseTradesRequest(
        source="csv",
        content_base64=base64.b64encode(xlsx_bytes).decode("ascii"),
        pair_mode="round_trip",
    )
    resp = trade_parser.parse_trades_sandbox(req, tmp_path)
    assert resp.encoding == "xlsx"
    assert len(resp.paired_trades) == 2
    assert len(resp.t0_trades) == 1
    t0 = resp.t0_trades[0]
    assert t0.t0_type == "forward_t"
    assert t0.t0_pnl == pytest.approx(480.0)
    assert t0.cost_reduction_per_share == pytest.approx(0.96)
    # 80 -> 40 across >5 days triggers ex-rights/split warning
    assert any("除权" in w or "拆股" in w for w in resp.corporate_action_warnings)


def test_portfolio_risk_sector_regime_and_drawdown_breaker(monkeypatch, tmp_path: Path):
    instruments = pl.DataFrame({
        "symbol": ["600036.SH", "601398.SH", "300750.SZ"],
        "industry": ["银行", "银行", "新能源"],
    })
    repo = SimpleNamespace(get_instruments_asset=lambda _asset: instruments)
    monkeypatch.setattr(
        portfolio_risk.lots_domain,
        "load_closed_trades",
        lambda _dd: [{"sell_date": portfolio_risk.cn_today().isoformat(), "realized_pnl": -4000.0}],
    )
    report = portfolio_risk.build_portfolio_risk_report(
        tmp_path,
        holdings=[
            {"symbol": "600036.SH", "market_value": 25_000.0},
            {"symbol": "601398.SH", "market_value": 20_000.0},
            {"symbol": "300750.SZ", "market_value": 25_000.0},
        ],
        total_market_value=70_000.0,
        total_equity=100_000.0,
        position_pct=70.0,
        today_pnl_yuan=-2_500.0,
        regime_state="weak",
        repo=repo,
    )
    assert report["sector_exposure"][0]["sector"] == "银行"
    assert report["sector_exposure"][0]["over_limit"] is True
    assert any(w["type"] == "single_sector" for w in report["sector_warnings"])
    assert any(w["type"] == "top2_sectors" for w in report["sector_warnings"])
    assert report["regime_cap"]["over_cap"] is True
    assert report["regime_cap"]["recommended_cap_pct"] == 30.0
    assert report["drawdown_breaker"]["status"] == "halt"
    assert len(report["drawdown_breaker"]["alerts"]) == 2
    assert api_gateway.required_scope("GET", "/api/cockpit/portfolio-risk") == "read:trading"


# ── P2-3: Polars Spawn Subprocess Isolation ──────────────────────────────────

def test_polars_worker_ipc_roundtrip_and_crash_recovery():
    df = polars_worker.run_isolated_dataframe_task(
        "selftest_echo",
        {"rows": [{"symbol": "600036.SH", "close": 42.5}, {"symbol": "000333.SZ", "close": 74.0}]},
        timeout_s=30.0,
    )
    assert df.height == 2
    assert df["symbol"].to_list() == ["600036.SH", "000333.SZ"]

    before_crashes = polars_worker.get_worker_status()["crash_recoveries"]
    with pytest.raises(polars_worker.PolarsWorkerError) as exc_info:
        polars_worker.run_isolated_dataframe_task("selftest_crash", {"exit_code": 139}, timeout_s=30.0)
    assert exc_info.value.code == "WORKER_CRASHED"
    assert exc_info.value.exit_code == 139
    assert polars_worker.get_worker_status()["crash_recoveries"] == before_crashes + 1

    app = FastAPI()
    app.include_router(settings_api.router)
    with TestClient(app) as client:
        r = client.get("/api/settings/polars-worker/status")
        assert r.status_code == 200
        assert r.json()["crash_recoveries"] >= before_crashes + 1


def test_screener_delegates_to_polars_worker_when_enabled(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(settings, "polars_subprocess_isolation", True)
    called: dict = {}

    def fake_worker(task_kind, payload, timeout_s=None):
        called.update(task_kind=task_kind, payload=payload)
        return pl.DataFrame({"symbol": ["600036.SH"], "close": [42.0]})

    monkeypatch.setattr(polars_worker, "run_isolated_dataframe_task", fake_worker)
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        get_enriched_history=lambda *_a, **_k: None,
    )
    svc = ScreenerService(repo, asset_type="stock")
    monkeypatch.setattr(svc, "_assert_integrity", lambda *_a, **_k: None)

    from datetime import date

    out = svc._load_enriched_history(date(2026, 12, 30), 120)
    assert called["task_kind"] == "load_enriched_history"
    assert called["payload"]["lookback_days"] == 120
    assert out.height == 1


def test_thin_cli_p2_commands(monkeypatch, capsys):
    cli_path = Path(__file__).resolve().parents[2] / "cli" / "tsp_cli.py"
    spec = importlib.util.spec_from_file_location("tsp_cli_p2", cli_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    seen: dict = {}
    monkeypatch.setattr(
        mod,
        "_request_json",
        lambda method, path, **kw: seen.update(method=method, path=path, params=kw.get("params")) or {"ok": True},
    )
    assert mod.main(["--token", "t", "memory", "search", "--regime", "weak", "--tag", "追高", "--json"]) == 0
    assert seen["path"] == "/api/cockpit/memory/search"
    assert seen["params"]["regime"] == "weak"
    assert mod.main(["--token", "t", "risk", "--json"]) == 0
    assert seen["path"] == "/api/cockpit/portfolio-risk"
    assert json.loads(capsys.readouterr().out.splitlines()[0]) == {"ok": True}
