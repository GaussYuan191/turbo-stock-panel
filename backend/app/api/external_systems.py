"""外部系统 API 路由（内置/自定义外部网站管理 + 元信息探测 + 页签接管代理）。"""
from __future__ import annotations

import html
import logging

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.services import external_systems as svc

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/external-systems", tags=["external-systems"])


class ExternalSystemCreateIn(BaseModel):
    title: str = Field("", max_length=40)
    url: str = Field(..., min_length=1, max_length=1000)
    source: str = Field("custom")
    category: str = Field("其他", max_length=20)
    description: str = Field("", max_length=200)
    embed_mode: str = Field("direct")
    icon_url: str = Field("", max_length=1000)
    enabled: bool = True


class ExternalSystemUpdateIn(BaseModel):
    title: str | None = Field(None, max_length=40)
    url: str | None = Field(None, min_length=1, max_length=1000)
    source: str | None = None
    category: str | None = Field(None, max_length=20)
    description: str | None = Field(None, max_length=200)
    embed_mode: str | None = None
    icon_url: str | None = Field(None, max_length=1000)
    enabled: bool | None = None
    order: int | None = None


class ReorderIn(BaseModel):
    ids: list[str] = Field(default_factory=list)


@router.get("")
def list_external_systems(
    source: str | None = Query(None),
    include_disabled: bool = Query(True),
) -> dict:
    items = svc.list_items(source=source, include_disabled=include_disabled)
    return {
        "items": items,
        "categories": list(svc.PRESET_CATEGORIES),
    }


@router.post("")
def create_external_system(req: ExternalSystemCreateIn) -> dict:
    try:
        item = svc.create_item(req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "item": item}


@router.put("/{item_id}")
def update_external_system(item_id: str, req: ExternalSystemUpdateIn) -> dict:
    patch = req.model_dump(exclude_unset=True)
    try:
        item = svc.update_item(item_id, patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="外部系统记录不存在")
    return {"ok": True, "item": item}


@router.delete("/{item_id}")
def delete_external_system(item_id: str) -> dict:
    if not svc.delete_item(item_id):
        raise HTTPException(status_code=404, detail="外部系统记录不存在")
    return {"ok": True}


@router.post("/reorder")
def reorder_external_systems(req: ReorderIn) -> dict:
    items = svc.reorder_items(req.ids)
    return {"ok": True, "items": items}


@router.post("/reset-builtins")
def reset_builtin_external_systems() -> dict:
    items = svc.reset_default_builtins()
    return {"ok": True, "items": items}


@router.get("/meta")
async def probe_external_system_meta(url: str = Query(..., min_length=1, max_length=1000)) -> dict:
    try:
        return await svc.fetch_url_metadata(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=502, detail="目标网站响应超时") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"无法读取目标网站: {exc}") from exc


@router.get("/proxy-token")
def get_proxy_token() -> dict:
    return svc.issue_proxy_token()


def _error_html(title: str, detail: str, url: str) -> bytes:
    safe_title = html.escape(title)
    safe_detail = html.escape(detail)
    safe_url = html.escape(url, quote=True)
    return (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<title>{safe_title}</title>"
        "<style>body{font-family:system-ui,-apple-system,sans-serif;background:#0f172a;color:#e2e8f0;"
        "display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:24px;}"
        ".card{max-width:480px;background:#1e293b;border:1px solid #334155;border-radius:12px;padding:24px;}"
        "h1{font-size:16px;margin:0 0 8px;}p{font-size:13px;color:#94a3b8;line-height:1.6;margin:0 0 16px;}"
        "a{color:#38bdf8;font-size:13px;text-decoration:none;}</style></head>"
        f"<body><div class='card'><h1>{safe_title}</h1><p>{safe_detail}</p>"
        f"<a href='{safe_url}' target='_blank' rel='noopener noreferrer'>在新窗口直接打开目标网站 ↗</a>"
        "</div></body></html>"
    ).encode()


@router.get("/proxy")
async def proxy_external_system(
    url: str = Query(..., min_length=1, max_length=1000),
    t: str = Query("", max_length=128),
    tab: str = Query("", max_length=64),
    raw: int = Query(0),
) -> Response:
    if not svc.verify_proxy_token(t):
        raise HTTPException(status_code=401, detail="代理令牌无效或已过期")

    is_raw = bool(raw)
    try:
        status_code, content, content_type, _final_url = await svc.fetch_proxied_resource(
            url,
            t,
            tab_id=tab,
            raw=is_raw,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.TimeoutException:
        if is_raw:
            raise HTTPException(status_code=502, detail="目标网站响应超时") from None
        return Response(
            content=_error_html("目标网站响应超时", "接管代理请求超时，请稍后重试或切换为直连模式 / 新窗口打开。", url),
            status_code=502,
            media_type="text/html; charset=utf-8",
        )
    except httpx.HTTPError as exc:
        logger.debug("external_systems proxy failed for %s: %s", url, exc)
        if is_raw:
            raise HTTPException(status_code=502, detail=f"代理请求失败: {exc}") from exc
        return Response(
            content=_error_html("无法通过代理加载页面", str(exc), url),
            status_code=502,
            media_type="text/html; charset=utf-8",
        )

    return Response(
        content=content,
        status_code=status_code,
        media_type=content_type,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
