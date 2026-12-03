import httpx
import pytest

from app import secrets_store
from app.api import settings as settings_api
from app.data_providers import custom as custom_sources
from app.data_providers.custom import loader


@pytest.mark.parametrize("verify", [True, False])
def test_tushare_saves_locally_even_when_older_clients_request_verification(monkeypatch, tmp_path, verify):
    monkeypatch.setattr(secrets_store, "_path", lambda: tmp_path / "secrets.json")
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    monkeypatch.setattr(loader, "_PLUGIN_STATUS", {})
    monkeypatch.setattr(loader, "_PROVIDERS", {})
    monkeypatch.setattr(httpx.Client, "send", lambda *_args, **_kwargs: pytest.fail("unexpected HTTP call"))

    loader.load_bundled_manifest("tushare")
    assert not settings_api.list_data_sources()["plugins"][0]["available"]
    assert loader.probe_plugin_key("tushare", "example-token") == (False, "该插件只保存本地凭据")
    monkeypatch.setattr(custom_sources, "probe_plugin_key", lambda *_args: pytest.fail("unexpected provider probe"))

    token = "example-token-for-tushare"
    params = settings_api.PluginKeyIn(plugin="tushare", api_key=token, verify=verify)
    saved = settings_api.save_plugin_key(params)
    assert saved["ok"] and saved["plugin_available"] and saved["api_key_masked"]
    assert token not in repr(saved)
    assert saved["plugin"]["credential_only"]
    assert saved["plugin"]["datasets"] == []
    assert "tushare" not in loader._PROVIDERS
    assert secrets_store.load() == {"tushare_api_key": token}

    # Clearing the UI copy also retires historical verification metadata.
    secrets_store.save({"tushare_api_key_verified": True})
    monkeypatch.setenv("TUSHARE_TOKEN", "environment-token")
    assert settings_api.clear_plugin_key("tushare")["plugin_available"]
    assert secrets_store.load() == {}
