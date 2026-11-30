"""测试级发行版数据源白名单。

app.data_providers.capabilities.enabled_sources() 默认只放行 A 股公开源
(发行版策略)。大量契约测试模拟「多源 / 第三方源路由」的自定义发行版,
因此这里默认放开白名单; 断言发行版默认白名单的用例自行 delenv 收窄。

名单取插件目录名 + 测试内构造的自定义源名; 多写的名字不影响行为。
"""
from __future__ import annotations

import pytest

_TEST_ENABLED_SOURCES = (
    "public_cn",
    "tickflow",
    "fuyao",
    "tdxquant",
    "desk",
    "dividends",
    "customsrc",
    "example_archive",
    "demo_source",
    "other",
    "example",
    "eltdx",
    "fixture_plugin",
    "fixture_yaml",
)


@pytest.fixture(autouse=True)
def _open_distribution_whitelist(monkeypatch):
    monkeypatch.setenv("TSP_ENABLED_SOURCES", ",".join(_TEST_ENABLED_SOURCES))
