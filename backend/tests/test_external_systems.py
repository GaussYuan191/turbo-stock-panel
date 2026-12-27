"""外部系统服务与 API 测试。

覆盖:
- Git 维护的内置清单加载（鳄鱼罗盘、韭圈投研、投资实验室）
- 按 ID 增量种子 (`seeded_builtin_ids`)：删除后不再自动复活；存量用户自动迁移同 URL 的旧临时内置 ID（不重复）
- reset-builtins 仅补回缺失默认内置站点，不影响自定义与已修改项
- 权限边界：禁止通过 POST 新增 builtin，禁止通过 PUT 篡改 source 类型
- CRUD 正常路径、排序与非法 URL 校验（400/422）
- SSRF 防护（同步与异步缓存版）：拦截 localhost / 127.0.0.1 / 169.254.169.254 / 192.168.1.1 / ::1 / 198.18.2.69；对域名放行 fake-IP DNS
- HMAC 代理令牌签发与校验
- HTML 页签接管注入：`<base href>`、`data-tsp-bridge="1"`、CSP meta 剥离与无 X-Frame-Options
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import external_systems as api_mod
from app.config import settings
from app.services import external_systems as svc


@pytest.fixture()
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    return tmp_path


@pytest.fixture()
def client(isolated_data_dir: Path) -> TestClient:
    app = FastAPI()
    app.include_router(api_mod.router)
    return TestClient(app)


def test_seed_once_and_delete_stays_deleted(isolated_data_dir: Path) -> None:
    items = svc.list_items()
    urls = {x["url"] for x in items}
    assert "https://www.eypai.net/index-v9.html" in urls
    assert "https://jiucaishuo.com/strategy" in urls
    assert "https://invest.coderli.com/tools" in urls
    assert len(items) == 3
    assert all(x["source"] == "builtin" for x in items)

    # 删除默认内置项后，再次加载不得自动补回
    assert svc.delete_item("builtin_eypai") is True
    after_delete = svc.list_items()
    assert [x["id"] for x in after_delete] == ["builtin_jiucaishuo", "builtin_coderli_invest"]

    stored = json.loads(
        (isolated_data_dir / "user_data" / "external_systems.json").read_text(encoding="utf-8")
    )
    assert stored["seeded"] is True
    assert "builtin_eypai" in stored["seeded_builtin_ids"]

    # 删除全部默认项后仍保持为空
    assert svc.delete_item("builtin_jiucaishuo") is True
    assert svc.delete_item("builtin_coderli_invest") is True
    assert svc.list_items() == []

    # 添加一条自定义站点，再执行 reset-builtins 仅补回默认内置，不丢自定义
    custom = svc.create_item({
        "title": "我的投研",
        "url": "https://example.com/research",
        "source": "custom",
        "category": "资讯舆情",
    })
    restored = svc.reset_default_builtins()
    restored_ids = {x["id"] for x in restored}
    assert {"builtin_eypai", "builtin_jiucaishuo", "builtin_coderli_invest"}.issubset(restored_ids)
    assert custom["id"] in restored_ids


def test_legacy_incremental_seed_and_url_migration(isolated_data_dir: Path) -> None:
    user_dir = isolated_data_dir / "user_data"
    user_dir.mkdir(parents=True, exist_ok=True)
    # 模拟存量用户：曾删掉 builtin_eypai，保留 builtin_jiucaishuo，并手工加过临时内置 invest.coderli.com/tools
    legacy_payload = {
        "version": 1,
        "seeded": True,
        "items": [
            {
                "id": "builtin_jiucaishuo",
                "title": "韭圈投研",
                "url": "https://jiucaishuo.com/strategy",
                "source": "builtin",
                "category": "策略投研",
                "description": "",
                "embed_mode": "direct",
                "icon_url": "",
                "order": 0,
                "enabled": True,
            },
            {
                "id": "builtin_b5ace84d12",
                "title": "invest.coderli.com",
                "url": "https://invest.coderli.com/tools",
                "source": "builtin",
                "category": "其他",
                "description": "",
                "embed_mode": "direct",
                "icon_url": "",
                "order": 1,
                "enabled": True,
            },
        ],
    }
    (user_dir / "external_systems.json").write_text(
        json.dumps(legacy_payload, ensure_ascii=False),
        encoding="utf-8",
    )

    items = svc.list_items()
    ids = [x["id"] for x in items]
    # 不复活已删除的 builtin_eypai；临时 ID 就地升级为 builtin_coderli_invest 且无重复
    assert "builtin_eypai" not in ids
    assert "builtin_b5ace84d12" not in ids
    assert ids == ["builtin_jiucaishuo", "builtin_coderli_invest"]
    migrated = next(x for x in items if x["id"] == "builtin_coderli_invest")
    assert migrated["title"] == "投资实验室"
    assert migrated["category"] == "工具箱"
    assert migrated["description"]


def test_empty_seeded_ids_self_heals_when_catalog_available(isolated_data_dir: Path) -> None:
    user_dir = isolated_data_dir / "user_data"
    user_dir.mkdir(parents=True, exist_ok=True)
    # 模拟旧版打包 EXE 缺少 external_systems_builtins.json 时写入的空记录
    (user_dir / "external_systems.json").write_text(
        json.dumps({"version": 1, "seeded": True, "seeded_builtin_ids": [], "items": []}),
        encoding="utf-8",
    )

    items = svc.list_items()
    ids = {x["id"] for x in items}
    assert ids == {"builtin_eypai", "builtin_jiucaishuo", "builtin_coderli_invest"}

    stored = json.loads((user_dir / "external_systems.json").read_text(encoding="utf-8"))
    assert set(stored["seeded_builtin_ids"]) == ids


def test_crud_reorder_and_validation_api(client: TestClient) -> None:
    res = client.get("/api/external-systems")
    assert res.status_code == 200
    body = res.json()
    assert len(body["items"]) == 3
    assert "盘面看板" in body["categories"]

    # 禁止通过 API 新增 builtin
    builtin_res = client.post(
        "/api/external-systems",
        json={"title": "伪造内置", "url": "https://example.com/builtin", "source": "builtin"},
    )
    assert builtin_res.status_code == 400

    # 新增非法 URL 应被拒绝（空串 Pydantic 422；非法协议/凭据 400）
    assert client.post("/api/external-systems", json={"title": "bad", "url": ""}).status_code in (400, 422)
    for bad_url in ("javascript:alert(1)", "ftp://example.com/a", "https://user:pass@example.com/"):
        bad_res = client.post("/api/external-systems", json={"title": "bad", "url": bad_url})
        assert bad_res.status_code == 400, f"expected 400 for {bad_url}"

    # 新增自定义网站
    create_res = client.post(
        "/api/external-systems",
        json={
            "title": "东方财富",
            "url": "https://www.eastmoney.com/",
            "source": "custom",
            "category": "行情数据",
            "embed_mode": "proxy",
        },
    )
    assert create_res.status_code == 200
    created = create_res.json()["item"]
    assert created["source"] == "custom"
    assert created["embed_mode"] == "proxy"

    # 禁止修改 source 类型（custom -> builtin）
    promote_res = client.put(
        f"/api/external-systems/{created['id']}",
        json={"source": "builtin"},
    )
    assert promote_res.status_code == 400

    # 编辑内置站点（名称、分类等允许编辑）
    upd_res = client.put(
        "/api/external-systems/builtin_jiucaishuo",
        json={"title": "韭圈策略Pro", "category": "盘面看板"},
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["item"]["title"] == "韭圈策略Pro"

    # 重排顺序
    new_order = [created["id"], "builtin_coderli_invest", "builtin_jiucaishuo", "builtin_eypai"]
    reorder_res = client.post("/api/external-systems/reorder", json={"ids": new_order})
    assert reorder_res.status_code == 200
    assert [x["id"] for x in reorder_res.json()["items"]] == new_order

    # 删除默认内置与自定义站点
    assert client.delete("/api/external-systems/builtin_eypai").status_code == 200
    assert client.delete("/api/external-systems/nonexistent").status_code == 404
    assert client.delete(f"/api/external-systems/{created['id']}").status_code == 200


@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1:3018/",
        "http://localhost/api/settings",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.1.1/",
        "http://[::1]:3018/health",
        "http://198.18.2.69/",
    ],
)
def test_ssrf_guard_blocks_internal_hosts(blocked_url: str) -> None:
    with pytest.raises(ValueError):
        svc.validate_public_host(blocked_url)
    with pytest.raises(ValueError):
        asyncio.run(svc.validate_public_host_async(blocked_url))


def test_ssrf_guard_allows_fake_ip_dns_for_domain_with_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    svc._DNS_ALLOW_CACHE.clear()
    calls = 0

    def fake_getaddrinfo(host, port, *args, **kwargs):
        nonlocal calls
        calls += 1
        return [
            (svc.socket.AF_INET, 0, 0, "", ("198.18.2.69", port)),
            (svc.socket.AF_INET6, 0, 0, "", ("fdfe:dcba:9876::23d", port, 0, 0)),
        ]

    monkeypatch.setattr(svc.socket, "getaddrinfo", fake_getaddrinfo)
    svc.validate_public_host("https://www.eypai.net/index-v9.html")
    # 异步版连续两次调用应命中 DNS 缓存
    asyncio.run(svc.validate_public_host_async("https://www.eypai.net/index-v9.html"))
    asyncio.run(svc.validate_public_host_async("https://www.eypai.net/index-v9.html"))
    assert calls == 2


def test_proxy_token_and_html_bridge_injection(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    # 无令牌 / 错误令牌均返回 401
    r_missing = client.get("/api/external-systems/proxy", params={"url": "https://example.com"})
    assert r_missing.status_code == 401
    r_bad = client.get("/api/external-systems/proxy", params={"url": "https://example.com", "t": "123.bad"})
    assert r_bad.status_code == 401

    tok_res = client.get("/api/external-systems/proxy-token")
    assert tok_res.status_code == 200
    token = tok_res.json()["token"]
    assert svc.verify_proxy_token(token) is True

    # SSRF 在代理端点拦截为 400
    r_ssrf = client.get(
        "/api/external-systems/proxy",
        params={"url": "http://127.0.0.1:3018/health", "t": token},
    )
    assert r_ssrf.status_code == 400

    # Mock 上游 HTML 响应验证注入与响应头
    sample_html = (
        "<!doctype html><html><head>"
        '<meta http-equiv="Content-Security-Policy" content="default-src \'self\'">'
        "<title>Demo</title></head>"
        '<body><a href="/sub" target="_blank">子页面</a></body></html>'
    ).encode()
    mock_fetch = AsyncMock(
        return_value=(
            200,
            sample_html,
            httpx.Headers({
                "content-type": "text/html; charset=utf-8",
                "x-frame-options": "DENY",
            }),
            "https://www.eypai.net/index-v9.html",
        )
    )
    monkeypatch.setattr(svc, "_fetch_with_safe_redirects", mock_fetch)

    proxy_res = client.get(
        "/api/external-systems/proxy",
        params={"url": "https://www.eypai.net/index-v9.html", "t": token, "tab": "tab_1"},
    )
    assert proxy_res.status_code == 200
    assert "x-frame-options" not in {k.lower() for k in proxy_res.headers}
    text = proxy_res.text
    assert '<base href="https://www.eypai.net/index-v9.html">' in text
    assert 'data-tsp-bridge="1"' in text
    assert "__tspExt" in text
    assert "open-tab" in text
    assert "window.open" in text
    assert 'http-equiv="Content-Security-Policy"' not in text
