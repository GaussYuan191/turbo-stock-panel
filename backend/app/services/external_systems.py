"""外部系统（外部网站导航与多页签浏览器）服务层。

职责:
- 内置目录: `backend/app/services/external_systems_builtins.json`（随 Git 仓库维护）
- 持久化配置: `data/user_data/external_systems.json`（动态读取 `settings.data_dir`）
- 按 ID 增量种子 (`seeded_builtin_ids`):
  - 新增入库到 Git 内置目录的站点会为存量用户自动补齐一次（按规范化 URL 去重与迁移）；
  - 用户在设置中删除过的内置站点会保留在 `seeded_builtin_ids` 中，重启不会自动复活；
  - 设置页提供「恢复默认内置」仅补回缺失的内置站点。
- 权限边界: 仅允许通过 API 新增 `custom`（用户自定义）站点，禁止新增 `builtin` 或切换来源类型。
- 性能与安全:
  - 共享按事件循环隔离的 `httpx.AsyncClient` 连接池；
  - SSRF 防护支持异步线程池 DNS 解析 + 60 秒结果缓存（对域名放行本地 TUN fake-IP 段，拒绝直接访问 IP 字面量）；
  - 短期 HMAC 代理令牌（默认 12 小时）鉴权 opaque-origin 沙箱 iframe。
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import re
import secrets
import socket
import threading
import time
import uuid
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from app.services.fs_utils import atomic_write_text

logger = logging.getLogger(__name__)

STORE_FILENAME = "external_systems.json"
BUILTINS_CATALOG_PATH = Path(__file__).with_name("external_systems_builtins.json")
SCHEMA_VERSION = 1
MAX_ITEMS = 100
MAX_REDIRECTS = 5
MAX_META_BYTES = 256 * 1024
MAX_PROXY_BYTES = 8 * 1024 * 1024
META_TIMEOUT_SECONDS = 8.0
PROXY_TIMEOUT_SECONDS = 12.0
DNS_CACHE_TTL_SECONDS = 60.0
DNS_CACHE_MAX_SIZE = 256

VALID_SOURCES = ("builtin", "custom")
VALID_EMBED_MODES = ("direct", "proxy")
_LEGACY_SEEDED_BUILTIN_IDS = ("builtin_eypai", "builtin_jiucaishuo")

PRESET_CATEGORIES: tuple[str, ...] = (
    "盘面看板",
    "策略投研",
    "行情数据",
    "资讯舆情",
    "工具箱",
    "其他",
)

_LOCK = threading.RLock()
_DNS_LOCK = threading.Lock()
_DNS_ALLOW_CACHE: dict[tuple[str, int], float] = {}
_HTTP_CLIENTS: dict[int, httpx.AsyncClient] = {}
_PROXY_SECRET = secrets.token_bytes(32)
_DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)
_BLOCKED_HOST_SUFFIXES = (".local", ".internal", ".localhost")
# TUN / fake-IP DNS 网段（仅对域名 DNS 解析结果放行，直接访问 IP 字面量仍被拒绝）
_FAKE_IP_NETWORKS = (
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("fdfe:dcba:9876::/48"),
)
_META_CSP_RE = re.compile(
    r"<meta\b[^>]*http-equiv\s*=\s*['\"]?content-security-policy['\"]?[^>]*>",
    re.IGNORECASE,
)
_HEAD_OPEN_RE = re.compile(r"<head(?:\s[^>]*)?>", re.IGNORECASE)
_HTML_OPEN_RE = re.compile(r"<html(?:\s[^>]*)?>", re.IGNORECASE)
_CHARSET_RE = re.compile(r"charset\s*=\s*['\"]?([a-zA-Z0-9._-]+)", re.IGNORECASE)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _canonical_url_key(url: str) -> str:
    """规范化 URL 用于内置项去重/迁移（忽略协议大小写、域名大小写与末尾斜杠）。"""
    parsed = urlparse((url or "").strip())
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/") or "/"
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{scheme}://{netloc}{path}{query}"


def _store_path() -> Path:
    from app.config import settings

    path = settings.data_dir / "user_data" / STORE_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def load_builtin_catalog() -> list[dict[str, Any]]:
    """从随 Git 仓库维护的 JSON 文件加载内置外部系统清单。"""
    try:
        raw = json.loads(BUILTINS_CATALOG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("内置外部系统清单读取失败 (%s): %s", BUILTINS_CATALOG_PATH, exc)
        return []
    if not isinstance(raw, list):
        return []
    catalog: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(raw):
        if not isinstance(entry, dict):
            continue
        item_id = str(entry.get("id") or "").strip()
        if not item_id or item_id in seen_ids:
            continue
        try:
            url = validate_external_url(str(entry.get("url") or ""))
        except ValueError:
            continue
        seen_ids.add(item_id)
        host = urlparse(url).hostname or url
        embed_mode = entry.get("embed_mode") if entry.get("embed_mode") in VALID_EMBED_MODES else "direct"
        try:
            icon_url = _normalize_icon_url(str(entry.get("icon_url") or ""))
        except ValueError:
            icon_url = ""
        order_raw = entry.get("order", idx)
        order = int(order_raw) if isinstance(order_raw, (int, float)) else idx
        catalog.append({
            "id": item_id,
            "title": str(entry.get("title") or "").strip()[:40] or host,
            "url": url,
            "source": "builtin",
            "category": _normalize_category(str(entry.get("category") or "")),
            "description": str(entry.get("description") or "").strip()[:200],
            "embed_mode": embed_mode,
            "icon_url": icon_url,
            "order": order,
            "enabled": bool(entry.get("enabled", True)),
        })
    return catalog


def get_builtin_catalog() -> list[dict[str, Any]]:
    """返回当前生效的内置清单（每次返回副本）。"""
    return [dict(item) for item in DEFAULT_BUILTIN_ITEMS]


def _build_default_record(template: dict[str, Any], now: str | None = None) -> dict[str, Any]:
    ts = now or _now_iso()
    return {
        "id": template["id"],
        "title": template["title"],
        "url": template["url"],
        "source": "builtin",
        "category": template["category"],
        "description": template.get("description", ""),
        "embed_mode": template.get("embed_mode", "direct"),
        "icon_url": template.get("icon_url", ""),
        "order": int(template.get("order", 0)),
        "enabled": bool(template.get("enabled", True)),
        "created_at": ts,
        "updated_at": ts,
    }


def _normalize_category(raw: str | None) -> str:
    cat = (raw or "").strip()
    if not cat:
        return "其他"
    return cat[:20]


def _normalize_source(raw: str | None) -> str:
    src = (raw or "custom").strip().lower()
    if src not in VALID_SOURCES:
        raise ValueError(f"来源类型仅支持: {', '.join(VALID_SOURCES)}")
    return src


def _normalize_embed_mode(raw: str | None) -> str:
    mode = (raw or "direct").strip().lower()
    if mode not in VALID_EMBED_MODES:
        raise ValueError(f"加载模式仅支持: {', '.join(VALID_EMBED_MODES)}")
    return mode


def _normalize_icon_url(raw: str | None) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    return validate_external_url(text)


def _normalize_item(raw: dict[str, Any], fallback_order: int = 0) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    item_id = str(raw.get("id") or "").strip()
    if not item_id:
        return None
    try:
        url = validate_external_url(str(raw.get("url") or ""))
    except ValueError:
        return None
    host = urlparse(url).hostname or url
    title = str(raw.get("title") or "").strip()[:40] or host
    source = raw.get("source") if raw.get("source") in VALID_SOURCES else "custom"
    embed_mode = raw.get("embed_mode") if raw.get("embed_mode") in VALID_EMBED_MODES else "direct"
    try:
        icon_url = _normalize_icon_url(str(raw.get("icon_url") or ""))
    except ValueError:
        icon_url = ""
    order_raw = raw.get("order", fallback_order)
    order = int(order_raw) if isinstance(order_raw, (int, float)) else fallback_order
    now = _now_iso()
    return {
        "id": item_id,
        "title": title,
        "url": url,
        "source": source,
        "category": _normalize_category(str(raw.get("category") or "")),
        "description": str(raw.get("description") or "").strip()[:200],
        "embed_mode": embed_mode,
        "icon_url": icon_url,
        "order": order,
        "enabled": bool(raw.get("enabled", True)),
        "created_at": str(raw.get("created_at") or now),
        "updated_at": str(raw.get("updated_at") or now),
    }


def _sort_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(items, key=lambda x: (int(x.get("order", 0)), str(x.get("created_at", "")), x["id"]))


def _save_state_unlocked(state: dict[str, Any]) -> None:
    path = _store_path()
    atomic_write_text(path, json.dumps(state, ensure_ascii=False, indent=2))


def _sync_catalog_unlocked(
    items: list[dict[str, Any]],
    seeded_ids: set[str],
    catalog: list[dict[str, Any]],
) -> bool:
    """按 ID 增量同步 Git 内置清单，避免重复且绝不复活已删除的旧内置项。"""
    changed = False
    now = _now_iso()
    by_id = {x["id"]: x for x in items}
    by_url = {_canonical_url_key(x["url"]): x for x in items}
    next_order = max((int(x.get("order", 0)) for x in items), default=-1) + 1

    for tpl in catalog:
        tpl_id = tpl["id"]
        if tpl_id in seeded_ids:
            continue

        seeded_ids.add(tpl_id)
        changed = True

        if tpl_id in by_id:
            continue

        url_key = _canonical_url_key(tpl["url"])
        existing = by_url.get(url_key)
        if existing is not None:
            # 将本地手工临时创建的同 URL 内置记录就地迁移为规范 Git ID
            if existing.get("source") == "builtin" and existing["id"] != tpl_id:
                old_id = existing["id"]
                existing_host = (urlparse(existing["url"]).hostname or "").lower()
                if not existing.get("title") or existing["title"].lower() == existing_host:
                    existing["title"] = tpl["title"]
                if not existing.get("category") or existing["category"] == "其他":
                    existing["category"] = tpl["category"]
                if not existing.get("description") and tpl.get("description"):
                    existing["description"] = tpl["description"]
                if not existing.get("icon_url") and tpl.get("icon_url"):
                    existing["icon_url"] = tpl["icon_url"]
                existing["id"] = tpl_id
                existing["updated_at"] = now
                by_id.pop(old_id, None)
                by_id[tpl_id] = existing
                seeded_ids.add(old_id)
            continue

        record = _build_default_record(tpl, now)
        record["order"] = next_order
        next_order += 1
        items.append(record)
        by_id[tpl_id] = record
        by_url[url_key] = record

    return changed


def _load_state_unlocked() -> dict[str, Any]:
    path = _store_path()
    catalog = get_builtin_catalog()

    if not path.exists():
        now = _now_iso()
        items = [_build_default_record(t, now) for t in catalog]
        state = {
            "version": SCHEMA_VERSION,
            "seeded": True,
            "seeded_builtin_ids": [t["id"] for t in catalog],
            "items": _sort_items(items),
        }
        _save_state_unlocked(state)
        return state

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("external_systems.json 读取失败，保留空配置避免覆盖: %s", exc)
        return {"version": SCHEMA_VERSION, "seeded": True, "seeded_builtin_ids": [], "items": []}

    if not isinstance(raw, dict):
        return {"version": SCHEMA_VERSION, "seeded": True, "seeded_builtin_ids": [], "items": []}

    seeded = bool(raw.get("seeded", False))
    raw_items = raw.get("items")
    if not seeded and not raw_items:
        now = _now_iso()
        items = [_build_default_record(t, now) for t in catalog]
        state = {
            "version": SCHEMA_VERSION,
            "seeded": True,
            "seeded_builtin_ids": [t["id"] for t in catalog],
            "items": _sort_items(items),
        }
        _save_state_unlocked(state)
        return state

    items: list[dict[str, Any]] = []
    if isinstance(raw_items, list):
        for idx, entry in enumerate(raw_items):
            norm = _normalize_item(entry, fallback_order=idx)
            if norm is not None:
                items.append(norm)

    raw_seeded_ids = raw.get("seeded_builtin_ids")
    needs_save = False
    if isinstance(raw_seeded_ids, list):
        seeded_ids = {str(x).strip() for x in raw_seeded_ids if str(x).strip()}
    else:
        # 兼容旧版仅含 `seeded: true` 的配置: 将旧默认 ID 视为已种入，避免复活已删项
        seeded_ids = set(_LEGACY_SEEDED_BUILTIN_IDS) if seeded else set()
        for item in items:
            if item.get("source") == "builtin":
                seeded_ids.add(item["id"])
        needs_save = True

    if _sync_catalog_unlocked(items, seeded_ids, catalog):
        needs_save = True

    state = {
        "version": SCHEMA_VERSION,
        "seeded": True,
        "seeded_builtin_ids": sorted(seeded_ids),
        "items": _sort_items(items),
    }
    if needs_save:
        _save_state_unlocked(state)
    return state


def validate_external_url(raw: str) -> str:
    """校验外部网址：仅允许 http/https，禁止控制字符与内嵌凭据。"""
    text = (raw or "").strip()
    if not text:
        raise ValueError("网址不能为空")
    if len(text) > 1000:
        raise ValueError("网址长度不能超过 1000 个字符")
    if _CONTROL_CHAR_RE.search(text):
        raise ValueError("网址包含非法控制字符")
    parsed = urlparse(text)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError("仅支持 http 或 https 网址")
    if not parsed.netloc or not parsed.hostname:
        raise ValueError("网址格式无效，缺少域名")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("不支持包含用户名或密码的网址")
    return text


DEFAULT_BUILTIN_ITEMS: tuple[dict[str, Any], ...] = tuple(load_builtin_catalog())


def _is_disallowed_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_fake_ip: bool = False,
) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    if allow_fake_ip and any(ip_obj in net for net in _FAKE_IP_NETWORKS):
        return False
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def _check_host_fast(url: str) -> tuple[str, int] | None:
    """同步快速校验主机名与 IP 字面量。返回 None 表示 IP 字面量已通过校验。"""
    parsed = urlparse(url)
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("网址格式无效，缺少域名")
    if host == "localhost" or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise ValueError("不允许访问本机或内网地址")

    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_disallowed_ip(ip_literal):
            raise ValueError("不允许访问本机或内网地址")
        return None

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    return host, port


def _validate_resolved_infos(infos: list[Any]) -> None:
    if not infos:
        raise ValueError("无法解析域名")
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        addr_str = sockaddr[0]
        try:
            ip_obj = ipaddress.ip_address(addr_str)
        except ValueError:
            continue
        if _is_disallowed_ip(ip_obj, allow_fake_ip=True):
            raise ValueError("不允许访问本机或内网地址")


def validate_public_host(url: str) -> None:
    """SSRF 防护（同步版）：拒绝本机、内网域名及解析到私有/保留网段的地址。"""
    target = _check_host_fast(url)
    if target is None:
        return
    host, port = target
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"无法解析域名: {host}") from exc
    _validate_resolved_infos(infos)


async def validate_public_host_async(url: str) -> None:
    """SSRF 防护（异步非阻塞版 + 60s DNS 缓存）。"""
    target = _check_host_fast(url)
    if target is None:
        return
    host, port = target
    now = time.monotonic()
    with _DNS_LOCK:
        expiry = _DNS_ALLOW_CACHE.get((host, port))
        if expiry is not None and now < expiry:
            return
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, host, port, 0, socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"无法解析域名: {host}") from exc
    _validate_resolved_infos(infos)
    with _DNS_LOCK:
        if len(_DNS_ALLOW_CACHE) >= DNS_CACHE_MAX_SIZE:
            expired_keys = [k for k, exp in _DNS_ALLOW_CACHE.items() if now >= exp]
            for k in expired_keys:
                _DNS_ALLOW_CACHE.pop(k, None)
            if len(_DNS_ALLOW_CACHE) >= DNS_CACHE_MAX_SIZE:
                _DNS_ALLOW_CACHE.clear()
        _DNS_ALLOW_CACHE[(host, port)] = now + DNS_CACHE_TTL_SECONDS


# ===== 共享连接池（按事件循环隔离，兼容多循环测试） =====

def _get_http_client() -> httpx.AsyncClient:
    loop_id = id(asyncio.get_running_loop())
    client = _HTTP_CLIENTS.get(loop_id)
    if client is None or client.is_closed:
        if len(_HTTP_CLIENTS) > 8:
            stale = [k for k, c in _HTTP_CLIENTS.items() if c.is_closed]
            for k in stale:
                _HTTP_CLIENTS.pop(k, None)
        client = httpx.AsyncClient(
            follow_redirects=False,
            limits=httpx.Limits(
                max_connections=40,
                max_keepalive_connections=16,
                keepalive_expiry=30.0,
            ),
        )
        _HTTP_CLIENTS[loop_id] = client
    return client


async def close_http_client() -> None:
    loop_id = id(asyncio.get_running_loop())
    client = _HTTP_CLIENTS.pop(loop_id, None)
    if client is not None and not client.is_closed:
        await client.aclose()


# ===== CRUD =====

def list_items(source: str | None = None, include_disabled: bool = True) -> list[dict[str, Any]]:
    with _LOCK:
        state = _load_state_unlocked()
        items = list(state["items"])
    if source in VALID_SOURCES:
        items = [x for x in items if x.get("source") == source]
    if not include_disabled:
        items = [x for x in items if x.get("enabled", True)]
    return _sort_items(items)


def get_item(item_id: str) -> dict[str, Any] | None:
    with _LOCK:
        state = _load_state_unlocked()
        for item in state["items"]:
            if item["id"] == item_id:
                return dict(item)
    return None


def create_item(payload: dict[str, Any]) -> dict[str, Any]:
    url = validate_external_url(str(payload.get("url") or ""))
    source = _normalize_source(payload.get("source"))
    if source == "builtin":
        raise ValueError("内置链接由代码仓库统一维护，仅支持新增自定义网站")
    embed_mode = _normalize_embed_mode(payload.get("embed_mode"))
    category = _normalize_category(payload.get("category"))
    icon_url = _normalize_icon_url(payload.get("icon_url"))
    host = urlparse(url).hostname or url
    title = str(payload.get("title") or "").strip()[:40] or host
    description = str(payload.get("description") or "").strip()[:200]
    enabled = bool(payload.get("enabled", True))
    now = _now_iso()

    with _LOCK:
        state = _load_state_unlocked()
        items = list(state["items"])
        if len(items) >= MAX_ITEMS:
            raise ValueError(f"外部系统数量已达上限 ({MAX_ITEMS})")
        max_order = max((int(x.get("order", 0)) for x in items), default=-1)
        new_item: dict[str, Any] = {
            "id": f"ext_{uuid.uuid4().hex[:10]}",
            "title": title,
            "url": url,
            "source": "custom",
            "category": category,
            "description": description,
            "embed_mode": embed_mode,
            "icon_url": icon_url,
            "order": max_order + 1,
            "enabled": enabled,
            "created_at": now,
            "updated_at": now,
        }
        items.append(new_item)
        state["items"] = _sort_items(items)
        state["seeded"] = True
        _save_state_unlocked(state)
    return dict(new_item)


def update_item(item_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    with _LOCK:
        state = _load_state_unlocked()
        items = list(state["items"])
        idx = next((i for i, x in enumerate(items) if x["id"] == item_id), -1)
        if idx < 0:
            return None
        current = dict(items[idx])
        if "source" in patch and patch["source"] is not None:
            requested_source = _normalize_source(str(patch["source"]))
            if requested_source != current["source"]:
                raise ValueError("不支持修改链接来源类型（内置链接由代码仓库维护）")
        if "url" in patch and patch["url"] is not None:
            current["url"] = validate_external_url(str(patch["url"]))
        if "title" in patch and patch["title"] is not None:
            title = str(patch["title"]).strip()[:40]
            current["title"] = title or (urlparse(current["url"]).hostname or current["url"])
        if "category" in patch and patch["category"] is not None:
            current["category"] = _normalize_category(str(patch["category"]))
        if "description" in patch and patch["description"] is not None:
            current["description"] = str(patch["description"]).strip()[:200]
        if "embed_mode" in patch and patch["embed_mode"] is not None:
            current["embed_mode"] = _normalize_embed_mode(str(patch["embed_mode"]))
        if "icon_url" in patch and patch["icon_url"] is not None:
            current["icon_url"] = _normalize_icon_url(str(patch["icon_url"]))
        if "enabled" in patch and patch["enabled"] is not None:
            current["enabled"] = bool(patch["enabled"])
        if "order" in patch and patch["order"] is not None:
            current["order"] = int(patch["order"])
        current["updated_at"] = _now_iso()
        items[idx] = current
        state["items"] = _sort_items(items)
        state["seeded"] = True
        _save_state_unlocked(state)
        return dict(current)


def delete_item(item_id: str) -> bool:
    with _LOCK:
        state = _load_state_unlocked()
        items = list(state["items"])
        target = next((x for x in items if x["id"] == item_id), None)
        if target is None:
            return False
        remaining = [x for x in items if x["id"] != item_id]
        seeded_ids = set(state.get("seeded_builtin_ids", []))
        if target.get("source") == "builtin":
            seeded_ids.add(item_id)
        state["items"] = _sort_items(remaining)
        state["seeded"] = True
        state["seeded_builtin_ids"] = sorted(seeded_ids)
        _save_state_unlocked(state)
        return True


def reorder_items(ids: list[str]) -> list[dict[str, Any]]:
    with _LOCK:
        state = _load_state_unlocked()
        by_id = {x["id"]: dict(x) for x in state["items"]}
        ordered: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item_id in ids:
            if item_id in by_id and item_id not in seen:
                seen.add(item_id)
                ordered.append(by_id[item_id])
        for item in _sort_items(state["items"]):
            if item["id"] not in seen:
                ordered.append(dict(item))
        now = _now_iso()
        for idx, item in enumerate(ordered):
            if item.get("order") != idx:
                item["order"] = idx
                item["updated_at"] = now
        state["items"] = ordered
        state["seeded"] = True
        _save_state_unlocked(state)
        return [dict(x) for x in ordered]


def reset_default_builtins() -> list[dict[str, Any]]:
    """仅补回缺失的默认内置站点（按 ID 与规范化 URL 去重），不覆盖已有修改，也不删除自定义站点。"""
    now = _now_iso()
    catalog = get_builtin_catalog()
    with _LOCK:
        state = _load_state_unlocked()
        items = [dict(x) for x in state["items"]]
        existing_ids = {x["id"] for x in items}
        existing_urls = {_canonical_url_key(x["url"]) for x in items}
        seeded_ids = set(state.get("seeded_builtin_ids", []))
        next_order = max((int(x.get("order", 0)) for x in items), default=-1) + 1
        for template in catalog:
            seeded_ids.add(template["id"])
            url_key = _canonical_url_key(template["url"])
            if template["id"] not in existing_ids and url_key not in existing_urls:
                record = _build_default_record(template, now)
                record["order"] = next_order
                next_order += 1
                items.append(record)
                existing_ids.add(template["id"])
                existing_urls.add(url_key)
        state["items"] = _sort_items(items)
        state["seeded"] = True
        state["seeded_builtin_ids"] = sorted(seeded_ids)
        _save_state_unlocked(state)
        return [dict(x) for x in state["items"]]


# ===== HMAC 短期代理令牌 =====

def issue_proxy_token(ttl_seconds: int = 43200) -> dict[str, Any]:
    exp = int(time.time()) + max(60, int(ttl_seconds))
    sig = hmac.new(_PROXY_SECRET, str(exp).encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return {"token": f"{exp}.{sig}", "expires_at": exp}


def verify_proxy_token(token: str) -> bool:
    if not token or "." not in token:
        return False
    exp_str, sig = token.split(".", 1)
    if not exp_str.isdigit() or not sig:
        return False
    exp = int(exp_str)
    if exp <= int(time.time()):
        return False
    expected = hmac.new(_PROXY_SECRET, exp_str.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return hmac.compare_digest(sig, expected)


# ===== HTML 元信息解析与代理桥接 =====

class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._in_title = False
        self.title_parts: list[str] = []
        self.description = ""
        self.icon_href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if lower == "title":
            self._in_title = True
        elif lower == "meta" and not self.description:
            name = attr_map.get("name", "").lower()
            prop = attr_map.get("property", "").lower()
            if name == "description" or prop == "og:description":
                self.description = attr_map.get("content", "").strip()
        elif lower == "link" and not self.icon_href:
            rel = attr_map.get("rel", "").lower()
            if "icon" in rel and attr_map.get("href"):
                self.icon_href = attr_map["href"].strip()

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)


def _decode_html(body: bytes, content_type: str) -> str:
    m = _CHARSET_RE.search(content_type or "")
    charset = m.group(1).strip() if m else ""
    if not charset:
        head_sample = body[:2048].decode("ascii", errors="ignore")
        hm = _CHARSET_RE.search(head_sample)
        charset = hm.group(1).strip() if hm else "utf-8"
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _detect_iframe_blocked(headers: httpx.Headers) -> bool:
    xfo = headers.get("x-frame-options", "").strip().lower()
    if xfo and any(tok in xfo for tok in ("deny", "sameorigin")):
        return True
    csp = headers.get("content-security-policy", "").strip().lower()
    if "frame-ancestors" in csp:
        m = re.search(r"frame-ancestors\s+([^;]+)", csp)
        if m:
            value = m.group(1).strip()
            if value != "*" and "http:" not in value and "https:" not in value:
                return True
    return False


def _json_for_script(value: Any) -> str:
    """安全嵌入 `<script>` 字面量，防止 `</script>` 提前闭合。"""
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def _build_bridge_script(upstream_url: str, token: str, tab_id: str) -> str:
    parsed = urlparse(upstream_url)
    upstream_origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
    return (
        '<script data-tsp-bridge="1">'
        "(function(){"
        "try{"
        f"var UPSTREAM_URL={_json_for_script(upstream_url)};"
        f"var UPSTREAM_ORIGIN={_json_for_script(upstream_origin)};"
        f"var TOKEN={_json_for_script(token)};"
        f"var TAB_ID={_json_for_script(tab_id)};"
        "var PROXY_ORIGIN='';"
        "try{var _m=(location.href||'').match(/^(https?:\\/\\/[^\\/]+)/);if(_m)PROXY_ORIGIN=_m[1];}catch(e){}"
        "var PROXY_BASE=PROXY_ORIGIN?PROXY_ORIGIN+'/api/external-systems/proxy':'/api/external-systems/proxy';"
        "function makeMemStorage(){var d=Object.create(null);return{"
        "get length(){return Object.keys(d).length;},"
        "key:function(i){var k=Object.keys(d);return k[i]||null;},"
        "getItem:function(k){return Object.prototype.hasOwnProperty.call(d,k)?d[k]:null;},"
        "setItem:function(k,v){d[String(k)]=String(v);},"
        "removeItem:function(k){delete d[String(k)];},"
        "clear:function(){d=Object.create(null);}"
        "};}"
        "['localStorage','sessionStorage'].forEach(function(name){"
        "try{var s=window[name];void s.length;}catch(e){"
        "try{Object.defineProperty(window,name,{configurable:true,value:makeMemStorage()});}catch(_){}"
        "}"
        "});"
        "function emit(type,extra){"
        "try{"
        "var msg={__tspExt:1,tabId:TAB_ID,type:type};"
        "if(extra){for(var k in extra){if(Object.prototype.hasOwnProperty.call(extra,k))msg[k]=extra[k];}}"
        "window.parent.postMessage(msg,'*');"
        "}catch(e){}"
        "}"
        "function resolveUrl(raw){"
        "try{return new URL(String(raw||''),document.baseURI||UPSTREAM_URL).toString();}catch(e){return '';}"
        "}"
        "function isHttpUrl(abs){return /^https?:\\/\\//i.test(abs);}"
        "function shouldRewriteProxy(abs){"
        "if(!isHttpUrl(abs))return false;"
        "if(abs.indexOf(PROXY_BASE)===0)return false;"
        "if(!UPSTREAM_ORIGIN)return false;"
        "try{return new URL(abs).origin===UPSTREAM_ORIGIN;}catch(e){return false;}"
        "}"
        "function toProxyUrl(abs){"
        "return PROXY_BASE+'?url='+encodeURIComponent(abs)+'&t='+encodeURIComponent(TOKEN)+'&raw=1';"
        "}"
        "try{"
        "['pushState','replaceState'].forEach(function(fn){"
        "var orig=history[fn];if(typeof orig!=='function')return;"
        "history[fn]=function(state,title,url){"
        "try{return orig.apply(this,arguments);}catch(e){"
        "if(url)emit('nav-state',{url:resolveUrl(url)});"
        "}"
        "};"
        "});"
        "}catch(e){}"
        "try{"
        "window.open=function(u){"
        "var abs=resolveUrl(u);"
        "if(abs&&isHttpUrl(abs)){emit('open-tab',{url:abs,title:''});}"
        "return null;"
        "};"
        "}catch(e){}"
        "function handleLinkEvent(e,forceNewTab){"
        "try{"
        "var el=e.target;"
        "while(el&&el.nodeType===1&&el.tagName!=='A'){el=el.parentElement;}"
        "if(!el||!el.getAttribute)return;"
        "var href=el.getAttribute('href');"
        "if(!href)return;"
        "var trimmed=href.trim();"
        "if(!trimmed||trimmed.charAt(0)==='#'||/^(javascript|mailto|tel|blob|data):/i.test(trimmed))return;"
        "var abs=resolveUrl(trimmed);"
        "if(!abs||!isHttpUrl(abs))return;"
        "var target=(el.getAttribute('target')||'').trim().toLowerCase();"
        "var label=(el.textContent||'').replace(/\\s+/g,' ').trim().slice(0,40);"
        "var openNew=forceNewTab||(target&&target!=='_self')||e.ctrlKey||e.metaKey||e.shiftKey;"
        "e.preventDefault();e.stopPropagation();"
        "if(openNew){emit('open-tab',{url:abs,title:label});}"
        "else{emit('navigate',{url:abs,title:label});}"
        "}catch(err){}"
        "}"
        "document.addEventListener('click',function(e){if(e.button===0)handleLinkEvent(e,false);},true);"
        "document.addEventListener('auxclick',function(e){if(e.button===1)handleLinkEvent(e,true);},true);"
        "try{"
        "if(typeof window.fetch==='function'){"
        "var origFetch=window.fetch.bind(window);"
        "window.fetch=function(input,init){"
        "try{"
        "var method=(init&&init.method)||(input&&input.method)||'GET';"
        "if(/^(GET|HEAD)$/i.test(String(method))){"
        "var raw=typeof input==='string'?input:(input&&input.url?input.url:'');"
        "var abs=resolveUrl(raw);"
        "if(shouldRewriteProxy(abs)){"
        "var nextInit=Object.assign({},init||{},{credentials:'omit'});"
        "return origFetch(toProxyUrl(abs),nextInit);"
        "}"
        "}"
        "}catch(e){}"
        "return origFetch(input,init);"
        "};"
        "}"
        "}catch(e){}"
        "try{"
        "var origXhrOpen=XMLHttpRequest.prototype.open;"
        "XMLHttpRequest.prototype.open=function(method,url){"
        "var args=Array.prototype.slice.call(arguments);"
        "try{"
        "if(/^(GET|HEAD)$/i.test(String(method||'GET'))){"
        "var abs=resolveUrl(url);"
        "if(shouldRewriteProxy(abs)){args[1]=toProxyUrl(abs);}"
        "}"
        "}catch(e){}"
        "return origXhrOpen.apply(this,args);"
        "};"
        "}catch(e){}"
        "function sendTitle(){try{if(document.title)emit('title',{title:String(document.title).slice(0,80)});}catch(e){}}"
        "if(document.readyState==='loading'){document.addEventListener('DOMContentLoaded',sendTitle);}"
        "else{sendTitle();}"
        "window.addEventListener('load',sendTitle);"
        "try{"
        "var tEl=document.querySelector('title');"
        "if(tEl&&typeof MutationObserver==='function'){"
        "new MutationObserver(sendTitle).observe(tEl,{childList:true,subtree:true,characterData:true});"
        "}"
        "}catch(e){}"
        "}catch(topErr){}"
        "})();"
        "</script>"
    )


def inject_tab_bridge(html_text: str, final_url: str, token: str, tab_id: str = "") -> str:
    """清理限制性 CSP meta，注入 `<base href>` 与页签接管桥接脚本。"""
    cleaned = _META_CSP_RE.sub("", html_text)
    base_tag = f'<base href="{html.escape(final_url, quote=True)}">'
    bridge = _build_bridge_script(final_url, token, tab_id)
    injection = f"{base_tag}{bridge}"

    head_match = _HEAD_OPEN_RE.search(cleaned)
    if head_match:
        end = head_match.end()
        return cleaned[:end] + injection + cleaned[end:]
    html_match = _HTML_OPEN_RE.search(cleaned)
    if html_match:
        end = html_match.end()
        return cleaned[:end] + f"<head>{injection}</head>" + cleaned[end:]
    return injection + cleaned


async def _fetch_with_safe_redirects(
    url: str,
    *,
    timeout: float,
    max_bytes: int,
    accept: str,
) -> tuple[int, bytes, httpx.Headers, str]:
    current = validate_external_url(url)
    await validate_public_host_async(current)
    headers = {
        "User-Agent": _DEFAULT_UA,
        "Accept": accept,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    client = _get_http_client()
    for _ in range(MAX_REDIRECTS + 1):
        async with client.stream("GET", current, headers=headers, timeout=timeout) as resp:
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("location")
                if not location:
                    return resp.status_code, b"", resp.headers, current
                next_url = validate_external_url(urljoin(current, location))
                await validate_public_host_async(next_url)
                current = next_url
                continue
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    chunks.append(chunk[: max(0, len(chunk) - (total - max_bytes))])
                    break
                chunks.append(chunk)
            return resp.status_code, b"".join(chunks), resp.headers, current
    raise ValueError("重定向次数过多")


async def fetch_url_metadata(url: str) -> dict[str, Any]:
    """探测外部网址标题、描述、图标与 iframe 嵌入限制。"""
    status, body, headers, final_url = await _fetch_with_safe_redirects(
        url,
        timeout=META_TIMEOUT_SECONDS,
        max_bytes=MAX_META_BYTES,
        accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    )
    content_type = headers.get("content-type", "")
    iframe_blocked = _detect_iframe_blocked(headers)
    title = ""
    description = ""
    icon_url = ""
    if "html" in content_type.lower() or body.lstrip().startswith((b"<!", b"<html", b"<HTML")):
        text = _decode_html(body, content_type)
        parser = _MetaParser()
        with contextlib.suppress(Exception):
            parser.feed(text)
        title = "".join(parser.title_parts).strip()[:80]
        description = parser.description[:200]
        if parser.icon_href:
            candidate = urljoin(final_url, parser.icon_href)
            try:
                icon_url = validate_external_url(candidate)
            except ValueError:
                icon_url = ""
    if not title:
        title = urlparse(final_url).hostname or final_url
    return {
        "url": url,
        "final_url": final_url,
        "status_code": status,
        "title": title,
        "description": description,
        "icon_url": icon_url,
        "iframe_blocked": iframe_blocked,
        "recommended_mode": "proxy" if iframe_blocked else "direct",
    }


async def fetch_proxied_resource(
    url: str,
    token: str,
    *,
    tab_id: str = "",
    raw: bool = False,
) -> tuple[int, bytes, str, str]:
    """通过 SSRF 防护代理抓取外部资源；HTML 自动注入页签接管桥接脚本。"""
    status, body, headers, final_url = await _fetch_with_safe_redirects(
        url,
        timeout=PROXY_TIMEOUT_SECONDS,
        max_bytes=MAX_PROXY_BYTES,
        accept="*/*" if raw else "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    )
    content_type = headers.get("content-type", "application/octet-stream")
    media_type = content_type.split(";", 1)[0].strip().lower() or "application/octet-stream"

    if not raw and media_type == "text/html":
        decoded = _decode_html(body, content_type)
        injected = inject_tab_bridge(decoded, final_url, token, tab_id=tab_id)
        return status, injected.encode("utf-8"), "text/html; charset=utf-8", final_url

    return status, body, content_type, final_url
