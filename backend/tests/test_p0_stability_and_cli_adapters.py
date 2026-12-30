"""Tests for P0-1 (realtime matrix listing_date stability + REALTIME_POLLING_ENABLED)
and P0-2 (pluggable Claude Code CLI & Gemini CLI adapters).
"""
from __future__ import annotations

import asyncio
import json
from datetime import date
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import secrets_store
from app.api import settings as settings_api
from app.backtest.matrix import RealtimeMarketDataMatrix
from app.config import settings
from app.custom.assistant import chat_service
from app.services import ai_cli_adapters, ai_codex_tools, ai_provider, preferences
from app.services.quote_service import QuoteService
from app.strategy.listing_filter import LISTING_ORDINAL_FIELD


def _history_panel(*, with_listing_date: bool = True) -> pl.DataFrame:
    data = {
        "date": [date(2026, 12, 28), date(2026, 12, 29)],
        "symbol": ["600036.SH", "600036.SH"],
        "open": [40.0, 41.0],
        "high": [41.5, 42.0],
        "low": [39.5, 40.5],
        "close": [41.0, 41.8],
        "volume": [1000.0, 1200.0],
    }
    if with_listing_date:
        data["listing_date"] = [date(2002, 4, 9), date(2002, 4, 9)]
    return pl.DataFrame(data)


def _live_panel(day: date, close: float, *, with_listing_date: bool = False) -> pl.DataFrame:
    data = {
        "date": [day],
        "symbol": ["600036.SH"],
        "open": [close - 0.5],
        "high": [close + 0.5],
        "low": [close - 1.0],
        "close": [close],
        "volume": [1500.0],
    }
    if with_listing_date:
        data["listing_date"] = [date(2002, 4, 9)]
    return pl.DataFrame(data)


def test_realtime_matrix_preserves_listing_date_when_live_bar_omits_it():
    buf = RealtimeMarketDataMatrix(_history_panel(with_listing_date=True), field_columns=set())
    expected_ordinal = float(buf.market.fields[LISTING_ORDINAL_FIELD][0, 0])
    assert np.isfinite(expected_ordinal)

    # Same-day overwrite without listing_date must not raise or erase ordinal
    buf.update(_live_panel(date(2026, 12, 29), 42.2, with_listing_date=False))
    assert float(buf.market.fields[LISTING_ORDINAL_FIELD][-1, 0]) == expected_ordinal
    assert float(buf.market.close[-1, 0]) == pytest.approx(42.2)

    # Next-day append without listing_date must carry forward static ordinal
    buf.update(_live_panel(date(2026, 12, 30), 43.0, with_listing_date=False))
    assert buf.market.close.shape[0] == 3
    assert float(buf.market.fields[LISTING_ORDINAL_FIELD][-1, 0]) == expected_ordinal


def test_realtime_matrix_rebuilds_when_listing_date_newly_appears():
    buf = RealtimeMarketDataMatrix(_history_panel(with_listing_date=False), field_columns=set())
    assert LISTING_ORDINAL_FIELD not in buf.market.fields

    with pytest.raises(ValueError, match="listing-date metadata changed"):
        buf.update(_live_panel(date(2026, 12, 29), 42.2, with_listing_date=True))


def test_realtime_polling_env_disabled_preserves_preferences_and_blocks_enable(monkeypatch):
    saved = {"realtime_quotes_enabled": True, "realtime_data_provider": "fuyao"}
    monkeypatch.setattr(preferences, "load", lambda: saved.copy())
    monkeypatch.setattr(preferences, "save", lambda updates: saved.update(updates))
    monkeypatch.setattr(settings, "realtime_polling_enabled", False)

    qs = QuoteService()
    started = {"called": False}
    monkeypatch.setattr(qs, "start", lambda: started.__setitem__("called", True))
    monkeypatch.setattr(qs, "is_realtime_allowed", lambda: True)

    qs.boot_check()
    assert started["called"] is False
    assert saved["realtime_quotes_enabled"] is True  # preferences not mutated
    assert qs.enable() is False

    app = FastAPI()
    app.include_router(settings_api.router)
    app.state.quote_service = qs
    app.state.depth_service = None
    with TestClient(app) as client:
        prefs_resp = client.get("/api/settings/preferences")
        assert prefs_resp.status_code == 200
        body = prefs_resp.json()
        assert body["realtime_polling_env_disabled"] is True
        assert body["realtime_quotes_enabled"] is False

        put_resp = client.put(
            "/api/settings/preferences/realtime-quotes",
            json={"realtime_quotes_enabled": True},
        )
        assert put_resp.status_code == 409
        assert "REALTIME_POLLING_ENABLED=false" in put_resp.json()["detail"]


def test_quote_service_evaluate_monitors_attaches_listing_date(monkeypatch):
    qs = QuoteService()
    today = date(2026, 12, 30)
    enriched_today = _live_panel(today, 43.0, with_listing_date=False)
    instruments = pl.DataFrame({"symbol": ["600036.SH"], "name": ["招商银行"], "listing_date": [date(2002, 4, 9)]})
    captured: dict = {}

    class DummyEngine:
        rule_count = 1

        def set_name_map(self, _name_map):
            pass

        def has_rule_type(self, _rule_type):
            return False

        def evaluate(self, df, asset_type="stock"):
            captured["columns"] = list(df.columns)
            captured["asset_type"] = asset_type
            return []

        def consume_strategy_result_updates(self):
            return False

    repo = SimpleNamespace(
        get_instruments_asset=lambda _asset: instruments,
        get_name_map=lambda: {"600036.SH": "招商银行"},
    )
    qs.set_repo(repo)
    qs.set_app_state(SimpleNamespace(repo=repo, monitor_engine=DummyEngine()))
    monkeypatch.setattr(qs, "_is_continuous_trading", lambda: True)
    monkeypatch.setattr(qs, "get_enriched_today", lambda: (enriched_today, today))
    monkeypatch.setattr("app.services.quote_service.cn_today", lambda: today)
    monkeypatch.setattr("app.custom.research_flow.limits.schedule", lambda *_a, **_k: None)

    qs._evaluate_monitors(enriched_today, None)
    assert "listing_date" in captured["columns"]


def test_cli_env_allowlist_isolates_provider_secrets(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test")
    monkeypatch.setenv("UNRELATED_SECRET", "must-not-leak")

    claude_env = ai_cli_adapters._cli_process_env(ai_cli_adapters.CLAUDE_CLI_PROVIDER)
    assert claude_env["ANTHROPIC_API_KEY"] == "sk-ant-test"
    assert "GEMINI_API_KEY" not in claude_env
    assert "UNRELATED_SECRET" not in claude_env
    assert claude_env["NO_COLOR"] == "1"

    gemini_env = ai_cli_adapters._cli_process_env(ai_cli_adapters.GEMINI_CLI_PROVIDER)
    assert gemini_env["GEMINI_API_KEY"] == "AIza-test"
    assert "ANTHROPIC_API_KEY" not in gemini_env
    assert "UNRELATED_SECRET" not in gemini_env


def test_cli_command_normalization_rejects_custom_paths():
    assert ai_cli_adapters.normalize_claude_command("") == "claude"
    assert ai_cli_adapters.normalize_gemini_command("gemini") == "gemini"
    with pytest.raises(ValueError, match="不支持自定义可执行路径"):
        ai_cli_adapters.normalize_claude_command("/usr/local/bin/evil-claude")
    with pytest.raises(ValueError, match="不支持自定义可执行路径"):
        ai_cli_adapters.normalize_gemini_command("C:\\tools\\gemini.exe")


def test_claude_and_gemini_cli_text_and_structured_outputs(monkeypatch):
    async def _run():
        captured: list[tuple[list[str], str]] = []

        def fake_run(args, prompt, env, cwd, timeout, provider_label):
            captured.append((list(args), prompt))
            assert cwd.is_dir()
            if provider_label == "Claude Code":
                payload = (
                    {"is_error": False, "structured_output": {"content": "ok", "tool_calls": []}}
                    if "--json-schema" in args
                    else {"is_error": False, "result": "claude answer"}
                )
                return 0, json.dumps(payload).encode("utf-8"), b""
            payload = {
                "response": '```json\n{"content":"gemini ok","tool_calls":[]}\n```'
                if "JSON Schema" in prompt
                else "gemini answer"
            }
            return 0, json.dumps(payload).encode("utf-8"), b""

        monkeypatch.setattr(ai_cli_adapters, "_base_command", lambda p: [p.replace("_cli", "")])
        monkeypatch.setattr(ai_cli_adapters, "_run_subprocess", fake_run)
        monkeypatch.setattr(ai_cli_adapters, "_sweep_stale_run_dirs", lambda _p: None)
        monkeypatch.setattr(ai_cli_adapters, "cli_available", lambda _p: True)

        monkeypatch.setattr(ai_provider, "current_ai_provider", lambda: ai_cli_adapters.CLAUDE_CLI_PROVIDER)
        text = await ai_provider.generate_ai_text([{"role": "user", "content": "hi"}])
        assert text == "claude answer"
        assert "--tools" in captured[-1][0] and "--no-session-persistence" in captured[-1][0]

        msg = await ai_codex_tools.run_message_once(
            [{"role": "user", "content": "list"}],
            [{"type": "function", "function": {"name": "list_strategies", "parameters": {"type": "object"}}}],
        )
        assert msg.content == "ok" and msg.tool_calls == []
        assert "--json-schema" in captured[-1][0]

        monkeypatch.setattr(ai_provider, "current_ai_provider", lambda: ai_cli_adapters.GEMINI_CLI_PROVIDER)
        gtext = await ai_provider.generate_ai_text([{"role": "user", "content": "hi"}])
        assert gtext == "gemini answer"

        gmsg = await ai_codex_tools.run_message_once(
            [{"role": "user", "content": "list"}],
            [{"type": "function", "function": {"name": "list_strategies", "parameters": {"type": "object"}}}],
        )
        assert gmsg.content == "gemini ok" and gmsg.tool_calls == []

    asyncio.run(_run())


def test_cli_auth_error_and_timeout_classification():
    with pytest.raises(RuntimeError, match="claude login"):
        ai_cli_adapters._parse_claude_output(
            json.dumps({"is_error": True, "result": "401 Unauthorized"}), "", 1, structured=False,
        )
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        ai_cli_adapters._parse_gemini_output(
            json.dumps({"error": "401 login required"}), "", 1, structured=False,
        )
    evt = chat_service._classify_exception(RuntimeError("Claude Code CLI 调用超时(600 秒)"))
    assert evt["kind"] == "timeout"


def test_settings_api_saves_and_clears_claude_and_gemini_cli(monkeypatch, tmp_path):
    monkeypatch.setattr(secrets_store, "_path", lambda: tmp_path / "secrets.json")
    monkeypatch.setattr(secrets_store, "_cache", None)
    monkeypatch.setattr(secrets_store, "_cache_sig", None)
    monkeypatch.setattr(ai_cli_adapters, "cli_available", lambda _p: True)

    app = FastAPI()
    app.include_router(settings_api.router)
    with TestClient(app) as client:
        resp = client.post("/api/settings/ai", json={"provider": "claude_cli", "model": "claude-sonnet-4-6"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["ai_provider"] == "claude_cli"
        assert data["ai_claude_model"] == "claude-sonnet-4-6"
        assert data["ai_claude_command"] == "claude"
        assert data["ai_configured"] is True

        resp = client.post("/api/settings/ai", json={"provider": "gemini_cli", "model": "gemini-2.5-pro"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["ai_provider"] == "gemini_cli"
        assert data["ai_gemini_model"] == "gemini-2.5-pro"
        assert data["ai_gemini_command"] == "gemini"

        bad = client.post(
            "/api/settings/ai",
            json={"provider": "claude_cli", "claude_command": "/bin/custom"},
        )
        assert bad.status_code == 400

        clr = client.delete("/api/settings/ai")
        assert clr.status_code == 200
        assert secrets_store.load().get("ai_claude_model") is None
        assert secrets_store.load().get("ai_gemini_model") is None
