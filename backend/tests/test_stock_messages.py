from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.data_providers.base import ProviderRequestError
from app.plugins.public_cn.stock_messages import fetch_stock_messages


def test_announcements_filter_and_empty():
    response = httpx.Response(200, json={"success": 1, "data": {"list": [
        {"art_code": "AN123", "title": "<b>公司公告</b>", "notice_date": "2026-11-27 00:00:00", "codes": [{"stock_code": "600000"}]},
        {"art_code": "AN456", "title": "其他公司", "codes": [{"stock_code": "000001"}]},
    ]}})
    result = fetch_stock_messages(lambda *args: response, "600000.SH", "announcements")
    assert len(result) == 1 and result[0]["title"] == "公司公告"
    assert result[0]["url"] == "https://data.eastmoney.com/notices/detail/600000/AN123.html"
    response = httpx.Response(200, json={"success": True, "data": {"list": []}})
    assert fetch_stock_messages(lambda *args: response, "600000.SH", "announcements") == []


def test_news_normalization_and_failure():
    response = httpx.Response(200, text='jQuery({"code":0,"result":{"cmsArticleWebOld":[{"code":"A1","title":"<em>新闻</em>","date":"2026-11-27","url":"javascript:alert(1)"}]}})')
    item = fetch_stock_messages(lambda *args: response, "600000.SH", "news", "浦发银行")[0]
    assert item["title"] == "新闻" and item["url"] == ""
    with pytest.raises(ProviderRequestError):
        fetch_stock_messages(lambda *args: httpx.Response(200, text="bad"), "600000.SH", "news")
    with pytest.raises(ValueError):
        fetch_stock_messages(lambda *args: response, "bad", "news")


def test_api_routes_each_type_and_rejects_non_stock(monkeypatch):
    from app.api.stock_analysis import router
    from app.services import stock_messages

    app = FastAPI()
    app.include_router(router)
    app.state.repo = SimpleNamespace(resolve_asset_type=lambda symbol: "etf" if symbol == "510300.SH" else "stock")
    monkeypatch.setattr(stock_messages, "get_stock_messages", lambda symbol, kind, name: [{"id": symbol, "kind": kind}])
    client = TestClient(app)
    response = client.get("/api/stock-analysis/messages", params={"symbol": "600000.SH", "kind": "news"})
    assert response.json()["items"][0]["kind"] == "news"
    assert client.get("/api/stock-analysis/messages", params={"symbol": "510300.SH", "kind": "news"}).status_code == 400
    assert client.get("/api/stock-analysis/messages", params={"symbol": "600000.SH", "kind": "other"}).status_code == 400
