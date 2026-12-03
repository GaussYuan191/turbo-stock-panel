import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.data import router

REPO = "GaussYuan191/turbo-stock-panel"
RELEASES_URL = f"https://github.com/{REPO}/releases"
MANIFEST_URL = f"{RELEASES_URL}/latest/download/latest.json"
ASSET_URL = "https://release-assets.githubusercontent.com/latest.json"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"


@pytest.fixture
def app_client():
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        yield client


def mock_github(monkeypatch, handler):
    async_client = httpx.AsyncClient

    def build_client(**kwargs):
        return async_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", build_client)


def test_latest_version_reads_redirected_manifest_without_cors_headers(app_client, monkeypatch):
    requested = []

    def github(request):
        requested.append(str(request.url))
        if request.url == MANIFEST_URL:
            return httpx.Response(302, headers={"Location": ASSET_URL})
        assert request.url == ASSET_URL
        return httpx.Response(200, json={"tag": "v0.6.0", "prerelease": False})

    mock_github(monkeypatch, github)
    response = app_client.get("/api/data/version/latest")

    assert response.status_code == 200
    assert response.json() == {"latest": "v0.6.0", "url": f"{RELEASES_URL}/tag/v0.6.0"}
    assert requested == [MANIFEST_URL, ASSET_URL]


@pytest.mark.parametrize("manifest", [None, {"tag": "invalid"}, {"tag": "v0.8.0", "prerelease": True}])
def test_latest_version_falls_back_to_release_api(app_client, monkeypatch, manifest):
    def github(request):
        if request.url == MANIFEST_URL:
            if manifest is None:
                return httpx.Response(404)
            return httpx.Response(200, json=manifest)
        assert request.url == API_URL
        return httpx.Response(200, json={"tag_name": "v0.7.0"})

    mock_github(monkeypatch, github)
    response = app_client.get("/api/data/version/latest")

    assert response.status_code == 200
    assert response.json() == {"latest": "v0.7.0", "url": f"{RELEASES_URL}/tag/v0.7.0"}


def test_latest_version_reports_unavailable_when_both_sources_fail(app_client, monkeypatch):
    def github(request):
        if request.url == MANIFEST_URL:
            raise httpx.ConnectError("offline", request=request)
        assert request.url == API_URL
        return httpx.Response(403)

    mock_github(monkeypatch, github)
    response = app_client.get("/api/data/version/latest")

    assert response.status_code == 502
