"""持仓集中度。规则和事件在同一个原子文件内更新。"""
from collections import defaultdict
from math import isfinite
from threading import Lock, Thread
from time import monotonic

from app.market_time import cn_now
from app.services.quote_freshness import QuoteFreshness
from app.services.watchlist_quotes import read_symbol_quotes
from app.strategy.lots import DEFAULT_ACCOUNT, load_all

from .storage import _LOCK, _read, _write


def weights(lots, quotes, account):
    by_symbol = {q["symbol"]: q for q in quotes}
    values, industries = defaultdict(float), defaultdict(float)
    missing, carried = set(), set()
    for lot in lots:
        if account != "__ALL__" and (lot.get("account") or DEFAULT_ACCOUNT) != account:
            continue
        qty = lot.get("qty") or 0
        if qty <= 0:
            continue
        symbol = lot["symbol"]
        q = by_symbol.get(symbol, {})
        price = q.get("price")
        if not price or not isfinite(price) or price <= 0:
            missing.add(symbol)
            continue
        if q["quote_freshness"]["state"] != "live":
            carried.add(symbol)
        values[symbol] += qty * price
        industries[q.get("industry") or "未知行业"] += qty * price
    total = sum(values.values())

    def ratios(items):
        return {k: v / total for k, v in sorted(items.items(), key=lambda pair: -pair[1])}

    return {"stocks": ratios(values), "industries": ratios(industries),
            "missing": sorted(missing), "carried": sorted(carried)}


def summaries(repo, lots, quotes):
    from app.services.market_mainline import _industry_member
    from app.services.rps_rotation import _load_concept_map_df

    names = defaultdict(set)
    if quotes:
        mapping, _ = _load_concept_map_df(repo, "industry")
        if not mapping.is_empty():
            for sym, name in mapping.select("_sym_up", "industry").drop_nulls().iter_rows():
                names[sym].add(_industry_member(name, "industry"))
    enriched = [{**q, "industry": next(iter(names[q["symbol"]])) if len(names[q["symbol"]]) == 1 else None}
                for q in quotes]
    accounts = {lot.get("account") or DEFAULT_ACCOUNT for lot in lots}
    return {a: weights(lots, enriched, a) for a in accounts | {"__ALL__"}}


def _path(root):
    return root / "user_data" / "portfolio_limits.json"


def snapshot(root):
    return _read(_path(root)) or {"rules": {}, "events": []}


def configure(root, account, limit):
    with _LOCK:
        data = snapshot(root)
        if limit is None:
            data["rules"].pop(account, None)
        elif data["rules"].get(account, {}).get("limit") != limit:
            data["rules"][account] = {"limit": limit, "active": []}
        _write(_path(root), data)
        return data


def evaluate(root, lots, quotes, now):
    emitted = []
    with _LOCK:
        data = snapshot(root)
        dirty = False
        for account, rule in data["rules"].items():
            w = weights(lots, quotes, account)
            if w["missing"] or w["carried"] or not w["stocks"]:
                continue
            active = {s for s, v in w["stocks"].items() if v > rule["limit"] / 100}
            for symbol in sorted(active.symmetric_difference(rule["active"])):
                dirty = True
                data["events"].insert(0, dict(account=account, symbol=symbol, at=now, limit=rule["limit"],
                                              ratio=w["stocks"].get(symbol, 0), over=symbol in active))
                emitted.append(data["events"][0])
            rule["active"] = sorted(active)
        if dirty:
            data["events"] = data["events"][:200]
            _write(_path(root), data)
    return emitted


_gate = Lock()
_next = 0.


def schedule(repo, service):
    global _next
    if monotonic() < _next or not _gate.acquire(blocking=False):
        return
    _next = monotonic() + 15

    def work():
        try:
            root = repo.store.data_dir
            if snapshot(root)["rules"]:
                lots = load_all(root)
                symbols = sorted({lot["symbol"] for lot in lots if lot.get("qty", 0) > 0})
                quotes = read_symbol_quotes(repo, service, symbols, QuoteFreshness(trading=True))
                now = cn_now()
                events = evaluate(root, lots, quotes, now.isoformat(timespec="seconds"))
                if events:
                    service.push_alerts([{
                        "source": "monitor", "type": "portfolio_limit", "symbol": e["symbol"],
                        "ts": now.timestamp(), "severity": "warning" if e["over"] else "info",
                        "name": e["symbol"], "rule_name": "单股集中度",
                        "message": f"{'全部账户' if e['account'] == '__ALL__' else e['account']} "
                                   f"{e['symbol']} 占比 {e['ratio']:.2%} "
                                   f"{'越限' if e['over'] else '恢复'}，上限 {e['limit']}%",
                    } for e in events])
        finally:
            _gate.release()

    Thread(target=work, daemon=True, name="portfolio-limits").start()
