"""Sina public concept and industry membership snapshots."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from app.data_providers.base import ProviderRequestError

_REFERER = "https://finance.sina.com.cn/"
_CATALOGS = {
    "concept": ("https://money.finance.sina.com.cn/q/view/newFLJK.php", {"param": "class"}, "gn_"),
    "industry": ("https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php", {}, "new_"),
}
_MEMBERS_URL = (
    "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "Market_Center.getHQNodeData"
)
_CODE = re.compile(r"(?:gn|new)_[A-Za-z0-9_]{1,32}")
_TICKER = re.compile(r"(sh|sz|bj)([0-9]{6})")
_PAGE_SIZE = 100
# The upstream puts this listing-age theme in its industry response.
_NON_INDUSTRIES = {"new_stock"}


def _catalog(get, kind: str) -> list[tuple[str, str]]:
    url, params, prefix = _CATALOGS[kind]
    text = get(url, _REFERER, params).content.decode("gb18030")
    try:
        payload, _ = json.JSONDecoder().raw_decode(text[text.index("{") :])
        boards = []
        for code, item in payload.items():
            if kind == "industry" and code in _NON_INDUSTRIES:
                continue
            cells = item.split(",", 3)
            if not _CODE.fullmatch(code) or not code.startswith(prefix) or cells[0] != code:
                raise ValueError("invalid board code")
            boards.append((code, cells[1]))
    except (AttributeError, IndexError, TypeError, ValueError) as exc:
        raise ProviderRequestError(f"新浪{kind}板块目录格式异常") from exc
    if not boards:
        raise ProviderRequestError(f"新浪{kind}板块目录为空")
    return boards


def _members(get, code: str) -> dict[str, str]:
    members = {}
    for page in range(1, 51):
        response = get(
            _MEMBERS_URL,
            _REFERER,
            {
                "node": code,
                "page": page,
                "num": _PAGE_SIZE,
                "sort": "symbol",
                "asc": 1,
            },
        )
        try:
            rows = response.json()
            if rows is None:
                rows = []
            if not isinstance(rows, list):
                raise ValueError("invalid member list")
            for item in rows:
                ticker = _TICKER.fullmatch(item["symbol"])
                if ticker is None:
                    raise ValueError("invalid member symbol")
                market, digits = ticker.groups()
                symbol = f"{digits}.{market.upper()}"
                if symbol in members:
                    raise ValueError("duplicate across member pages")
                members[symbol] = item.get("name") or ""
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise ProviderRequestError(f"新浪板块 {code} 成分格式异常") from exc
        if len(rows) < _PAGE_SIZE:
            return members
    raise ProviderRequestError(f"新浪板块 {code} 成分超出分页上限")


def get_memberships(get, kind: str) -> list[dict]:
    """Return one row per listed stock, with all memberships of the requested kind."""
    boards = _catalog(get, kind)
    names = {}
    memberships = defaultdict(set)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = pool.map(lambda board: _members(get, board[0]), boards)
        for (_, label), members in zip(boards, results, strict=True):
            for symbol, name in members.items():
                memberships[symbol].add(label)
                if name:
                    names[symbol] = name
    return [
        {"symbol": symbol, "name": names.get(symbol) or symbol, "memberships": sorted(labels)}
        for symbol, labels in sorted(memberships.items())
    ]
