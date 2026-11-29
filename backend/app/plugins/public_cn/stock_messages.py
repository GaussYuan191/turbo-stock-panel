"""东方财富个股公告和新闻搜索，接口参数参考 PanWatch。"""
from __future__ import annotations

import html
import json
import re
from urllib.parse import urlsplit

from app.data_providers.base import ProviderRequestError


def _clean(value: object) -> str:
    return html.unescape(re.sub(r"<[^>]*>", "", str(value or ""))).strip()


def fetch_stock_messages(get, symbol: str, kind: str, name: str = "") -> list[dict]:
    if not re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", symbol) or kind not in {"announcements", "news"}:
        raise ValueError("无效的股票代码或消息类型")
    code = symbol[:6]
    if kind == "announcements":
        response = get("https://np-anotice-stock.eastmoney.com/api/security/ann", "https://data.eastmoney.com/", {
            "sr": -1, "page_size": 50, "page_index": 1, "ann_type": "A", "stock_list": code, "f_node": 0, "s_node": 0,
        })
        try:
            payload = response.json()
            if not isinstance(payload, dict) or payload.get("success") != 1:
                raise ValueError("invalid status")
            rows = payload["data"]["list"]
            if not isinstance(rows, list):
                raise ValueError("invalid list")
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderRequestError("公告接口返回无效数据") from exc
        result = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            identity, title = str(row.get("art_code") or ""), _clean(row.get("title"))
            codes = row.get("codes") or []
            if not isinstance(codes, list) or not re.fullmatch(r"[A-Za-z0-9]+", identity) or not title:
                continue
            if codes and not any(isinstance(c, dict) and c.get("stock_code") == code for c in codes):
                continue
            result.append({"id": identity, "title": title, "published_at": str(row.get("notice_date") or "")[:10], "source": "东方财富公告", "url": f"https://data.eastmoney.com/notices/detail/{code}/{identity}.html"})
        return result

    keyword = name.strip()[:40] or code
    search = {"uid": "", "keyword": keyword, "type": ["cmsArticleWebOld"], "client": "web", "clientType": "web", "clientVersion": "curr", "param": {"cmsArticleWebOld": {"searchScope": "default", "sort": "default", "pageIndex": 1, "pageSize": 30, "preTag": "", "postTag": ""}}}
    response = get("https://search-api-web.eastmoney.com/search/jsonp", "https://so.eastmoney.com/", {"cb": "jQuery", "param": json.dumps(search, ensure_ascii=False, separators=(",", ":"))})
    try:
        body = response.text.strip()
        if not body.startswith("jQuery(") or not body.endswith(")"):
            raise ValueError("invalid JSONP")
        payload = json.loads(body[7:-1])
        if not isinstance(payload, dict) or payload.get("code") != 0:
            raise ValueError("invalid status")
        result = payload.get("result") or {}
        if not isinstance(result, dict):
            raise ValueError("invalid result")
        rows = result.get("cmsArticleWebOld") or []
        if not isinstance(rows, list):
            raise ValueError("invalid list")
    except (ValueError, KeyError, TypeError) as exc:
        raise ProviderRequestError("新闻接口返回无效数据") from exc
    result = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        identity, title = str(row.get("code") or ""), _clean(row.get("title"))
        if not identity or not title:
            continue
        url = str(row.get("url") or "")
        try:
            parsed = urlsplit(url)
            valid_url = parsed.scheme in {"http", "https"} and bool(parsed.hostname)
        except ValueError:
            valid_url = False
        if not valid_url:
            url = ""
        result.append({"id": identity, "title": title, "published_at": str(row.get("date") or ""), "source": _clean(row.get("mediaName")) or "东方财富资讯", "url": url})
    return result
