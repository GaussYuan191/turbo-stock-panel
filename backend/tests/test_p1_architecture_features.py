"""Tests for P1-1 (AI routing + usage ledger), P1-2 (global trader profile, guardrails,
guardian decay attribution, A/B regime backtest), and P1-3 (read:trading scope,
ephemeral read-only MCP bridge, thin tsp CLI).
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import secrets_store
from app.api import cockpit as cockpit_api
from app.api import guardian as guardian_api
from app.api import settings as settings_api
from app.config import settings
from app.custom.trade_ai_analysis import ab_backtest
from app.services import (
    ai_cli_adapters,
    ai_provider,
    ai_router,
    api_gateway,
    api_tokens,
    trader_profile,
)


def _isolate_secrets(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(secrets_store, "_path", lambda: tmp_path / "secrets.json")
    monkeypatch.setattr(secrets_store, "_cache", None)
    monkeypatch.setattr(secrets_store, "_cache_sig", None)
    monkeypatch.setattr(settings, "data_dir", tmp_path)


# ── P1-1: AI Routing & Usage Ledger ──────────────────────────────────────────

def test_ai_router_fallback_save_and_usage_ledger(monkeypatch, tmp_path: Path):
    _isolate_secrets(monkeypatch, tmp_path)

    # Default unconfigured returns None
    assert ai_router.resolve_profile_override("trade_ai.diagnose") is None
    assert ai_router.resolve_profile_override("unknown_task") is None

    # Save reasoning profile with key
    saved = ai_router.save_routing_config({
        "reasoning": {
            "enabled": True,
            "provider": "openai_compat",
            "base_url": "https://api.example.com/v1",
            "model": "reasoner-v1",
            "api_key": "sk-secret-key-1234",
        }
    })
    assert saved["profiles"]["reasoning"]["has_api_key"] is True
    assert "sk-secret-key-1234" not in saved["profiles"]["reasoning"]["api_key_masked"]

    override = ai_router.resolve_profile_override("trade_ai.diagnose")
    assert override is not None
    assert override["profile"] == "reasoning"
    assert override["model"] == "reasoner-v1"
    assert override["api_key"] == "sk-secret-key-1234"

    # Re-saving same origin without api_key preserves saved key
    ai_router.save_routing_config({
        "reasoning": {
            "enabled": True,
            "provider": "openai_compat",
            "base_url": "https://api.example.com/v1",
            "model": "reasoner-v2",
        }
    })
    assert ai_router.resolve_profile_override("trade_ai.diagnose")["api_key"] == "sk-secret-key-1234"

    # Usage ledger stores metadata only (no secrets/prompts) and computes summary
    empty_summary = ai_router.summarize_ai_usage(days=7, data_dir=tmp_path)
    assert empty_summary["total_calls"] == 0
    assert empty_summary["success_rate_pct"] is None
    assert empty_summary["avg_elapsed_ms"] is None

    ai_router.record_ai_usage(
        task="trade_ai.diagnose",
        profile="reasoning",
        provider="openai_compat",
        model="reasoner-v2",
        elapsed_ms=1200,
        est_input_tokens=500,
        est_output_tokens=300,
        ok=True,
        data_dir=tmp_path,
    )
    ai_router.record_ai_usage(
        task="stock.analyze",
        profile="reasoning",
        provider="openai_compat",
        model="reasoner-v2",
        elapsed_ms=800,
        est_input_tokens=400,
        est_output_tokens=0,
        ok=False,
        error_kind="TimeoutError",
        data_dir=tmp_path,
    )
    summary = ai_router.summarize_ai_usage(days=7, data_dir=tmp_path)
    assert summary["total_calls"] == 2
    assert summary["success_rate_pct"] == 50.0
    assert summary["avg_elapsed_ms"] == 1000.0
    assert summary["total_est_input_tokens"] == 900
    assert len(summary["recent_errors"]) == 1

    # Settings API endpoints
    app = FastAPI()
    app.include_router(settings_api.router)
    with TestClient(app) as client:
        r = client.get("/api/settings/ai/routing")
        assert r.status_code == 200
        assert r.json()["usage_7d"]["total_calls"] == 2
        u = client.get("/api/settings/ai/usage?days=7")
        assert u.status_code == 200
        assert u.json()["failure_count"] == 1


# ── P1-2: Global Trader Profile, Guardrails, Guardian AI, A/B Backtest ──────

def test_trader_profile_guardrails_and_scorecard(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(
        trader_profile.lots_domain,
        "load_closed_trades",
        lambda _dd: [
            {"sell_date": "2026-12-20", "realized_pnl": -1200.0, "realized_pnl_pct": -5.0, "behavior_tags": ["追高"]},
            {"sell_date": "2026-12-22", "realized_pnl": -800.0, "realized_pnl_pct": -3.2, "behavior_tags": ["追高", "扛单"]},
            {"sell_date": "2026-12-25", "realized_pnl": 1500.0, "realized_pnl_pct": 6.0, "behavior_tags": []},
        ],
    )
    monkeypatch.setattr(
        trader_profile.journal_svc,
        "list_entries",
        lambda limit=60: [
            {
                "trade_date": "2026-12-24",
                "tomorrow_plans": [
                    {"status": "followed"},
                    {"status": "violated"},
                ],
            }
        ],
    )

    saved = trader_profile.save_global_profile(
        tmp_path,
        {
            "name": "短线纪律",
            "holding_style": "短线波段",
            "stop_loss_pct": 6.0,
            "forbidden_rules": "不追高>6%，不做ST",
        },
    )
    assert saved["frequent_mistake_tags"][0]["tag"] == "追高"
    assert trader_profile.load_global_profile(tmp_path)["name"] == "短线纪律"

    prompt_block = trader_profile.format_profile_prompt_block(saved)
    assert "止损 -6%" in prompt_block
    assert "追高" in prompt_block

    warnings = trader_profile.check_plan_against_profile(
        {"target": "*ST演示", "condition_type": "pct_above", "trigger_value": 8.0, "stop_price": None},
        saved,
        regime="weak",
    )
    rules = {w["rule"] for w in warnings}
    assert {"regime_weak", "missing_stop_price", "chase_high", "forbidden_st"}.issubset(rules)

    card = trader_profile.compute_discipline_scorecard(tmp_path, days=30)
    assert card["closed_count"] == 3
    assert card["tagged_mistake_count"] == 2
    assert card["discipline_cost_yuan"] == -2000.0
    assert card["plan_execution_rate_pct"] == 50.0

    assert trader_profile.clear_global_profile(tmp_path) is True
    assert trader_profile.load_global_profile(tmp_path) is None


def test_cockpit_quick_plan_returns_guardrail_warnings(monkeypatch, tmp_path: Path):
    trader_profile.save_global_profile(
        tmp_path,
        {"name": "测试", "stop_loss_pct": 5.0, "forbidden_rules": "不追高"},
        merge_mistake_tags=False,
    )
    monkeypatch.setattr(
        cockpit_api.journal_svc,
        "append_tomorrow_plan",
        lambda _day, payload: ({**payload, "id": "p1"}, {"trade_date": "2026-12-30", "tomorrow_plans": []}),
    )
    monkeypatch.setattr(
        "app.services.regime_builder.load_regime_history",
        lambda _dd: [{"date": "2026-12-30", "state": "weak"}],
    )

    app = FastAPI()
    app.include_router(cockpit_api.router)
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    with TestClient(app) as client:
        resp = client.post(
            "/api/cockpit/quick-plan",
            json={"target": "600036.SH", "condition_type": "pct_above", "trigger_value": 7.5},
        )
        assert resp.status_code == 200
        rules = {w["rule"] for w in resp.json()["guardrail_warnings"]}
        assert {"regime_weak", "missing_stop_price", "chase_high"}.issubset(rules)


def test_guardian_ai_attribute_deterministic_and_missing(monkeypatch, tmp_path: Path):
    store = guardian_api.GuardianStore(tmp_path)
    store._write({
        "strategy_id": "s_watch",
        "status": "watch",
        "checks": [{"checked_at": "2026-12-29T16:00:00", "verdict": "watch", "degradation_pct": -0.35}],
    })
    monkeypatch.setattr(
        "app.services.regime_builder.load_regime_history",
        lambda _dd: [{"date": f"2026-11-{d:02d}", "state": "weak"} for d in range(1, 21)],
    )
    monkeypatch.setattr(ai_provider, "ai_configured", lambda: False)

    app = FastAPI()
    app.include_router(guardian_api.router)
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    with TestClient(app) as client:
        miss = client.post("/api/backtest/guardian/nonexistent/ai-attribute")
        assert miss.status_code == 404

        resp = client.post("/api/backtest/guardian/s_watch/ai-attribute")
        assert resp.status_code == 200
        body = resp.json()
        assert body["verdict"] == "style_headwind"
        assert body["ai_used"] is False


def test_ab_backtest_regime_bucketing_and_overfit_warnings():
    regime_map = {
        "2026-01-05": "strong",
        "2026-01-10": "weak",
        "2026-01-15": "neutral",
        "2026-01-20": "weak",
    }
    raw = {
        "stats": {"total_return": 0.12, "sharpe": 1.1, "max_drawdown": -0.08, "win_rate": 0.5, "n_trades": 4},
        "trades": [
            {"entry_date": "2026-01-05", "pnl": 900.0, "pnl_pct": 0.09},
            {"entry_date": "2026-01-10", "pnl": 50.0, "pnl_pct": 0.01},
            {"entry_date": "2026-01-15", "pnl": 50.0, "pnl_pct": 0.01},
            {"entry_date": "2026-01-20", "pnl": -300.0, "pnl_pct": -0.03},
        ],
    }
    res = ab_backtest.analyze_strategy_backtest_result(raw, regime_map)
    assert res["by_regime"]["strong"]["n_trades"] == 1
    assert res["by_regime"]["weak"]["n_trades"] == 2
    assert res["top3_profit_share_pct"] == 100.0
    assert any("样本" in w for w in res["overfit_warnings"])
    assert any("集中" in w for w in res["overfit_warnings"])
    assert any("过拟合" in w for w in res["overfit_warnings"])


# ── P1-3: read:trading Scope, Ephemeral Tokens, MCP Bridge & Thin CLI ────────

def test_read_trading_gateway_rules_are_get_only():
    f = api_gateway.required_scope
    assert f("GET", "/api/watchlist") == "read:trading"
    assert f("GET", "/api/lots") == "read:trading"
    assert f("GET", "/api/lots/closed") == "read:trading"
    assert f("GET", "/api/journal/entries") == "read:trading"
    assert f("GET", "/api/cockpit/snapshot") == "read:trading"
    assert f("GET", "/api/backtest/guardian/overview") == "read:trading"
    assert f("GET", "/api/custom/trade-ai-analysis/sessions") == "read:trading"
    # Mutating methods must NOT be opened
    assert f("POST", "/api/watchlist") is None
    assert f("DELETE", "/api/lots/123") is None
    assert f("PUT", "/api/journal/entries/2026-12-30") is None
    assert f("POST", "/api/cockpit/quick-plan") is None


def test_ephemeral_token_rejects_write_scopes_and_revokes(tmp_path: Path):
    with pytest.raises(ValueError, match="仅允许只读 scope"):
        api_tokens.mint_ephemeral_token(["read:market", "paper:trade"])
    with pytest.raises(ValueError, match="仅允许只读 scope"):
        api_tokens.mint_ephemeral_token(["write:ext"])
    with pytest.raises(ValueError, match="仅允许只读 scope"):
        api_tokens.mint_ephemeral_token(["run:backtest"])

    tok = api_tokens.mint_ephemeral_token(["read:market", "read:trading"], ttl_seconds=60.0)
    assert tok.startswith(api_tokens.EPHEMERAL_PREFIX)
    rec = api_tokens.verify_token(tmp_path, tok)
    assert rec is not None and rec["ephemeral"] is True
    assert api_tokens.revoke_ephemeral_token(tok) is True
    assert api_tokens.verify_token(tmp_path, tok) is None


def test_claude_cli_mcp_readonly_writes_temp_config_and_revokes_token(monkeypatch):
    seen: dict = {}

    def fake_run(args, prompt, env, cwd, timeout, provider_label):
        seen["args"] = list(args)
        idx = args.index("--mcp-config") + 1
        cfg = json.loads(Path(args[idx]).read_text(encoding="utf-8"))
        seen["token"] = cfg["mcpServers"]["turbo-stock-panel"]["env"]["TSP_TOKEN"]
        assert api_tokens.verify_token(Path("."), seen["token"]) is not None
        return 0, json.dumps({"is_error": False, "result": "done"}).encode("utf-8"), b""

    monkeypatch.setattr(ai_cli_adapters, "_base_command", lambda _p: ["claude"])
    monkeypatch.setattr(ai_cli_adapters, "_run_subprocess", fake_run)
    monkeypatch.setattr(ai_cli_adapters, "_sweep_stale_run_dirs", lambda _p: None)

    out = asyncio.run(
        ai_cli_adapters.run_cli_provider(
            ai_cli_adapters.CLAUDE_CLI_PROVIDER,
            [{"role": "user", "content": "overview"}],
            mcp_readonly=True,
            tsp_base_url="http://127.0.0.1:3028",
        )
    )
    assert out == "done"
    assert "--mcp-config" in seen["args"]
    assert "--disallowedTools" in seen["args"]
    # Ephemeral token must be revoked unconditionally after exit
    assert api_tokens.verify_token(Path("."), seen["token"]) is None


def test_thin_cli_dispatch_and_main(monkeypatch, capsys):
    cli_path = Path(__file__).resolve().parents[2] / "cli" / "tsp_cli.py"
    spec = importlib.util.spec_from_file_location("tsp_cli", cli_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    captured: dict = {}

    def fake_request(method, path, *, base, token, params=None, body=None, timeout=60.0):
        captured.update(method=method, path=path, base=base, token=token, params=params, body=body)
        return {"ok": True}

    monkeypatch.setattr(mod, "_request_json", fake_request)
    rc = mod.main(["--base", "http://127.0.0.1:3028", "--token", "tsp_test", "cockpit", "--json"])
    assert rc == 0
    assert captured["method"] == "GET"
    assert captured["path"] == "/api/cockpit/snapshot"
    assert json.loads(capsys.readouterr().out) == {"ok": True}
