"""Explicit SSE close forecasts only. Historical prose is never backfilled."""
from datetime import date, datetime, time
from math import isfinite

from app.market_time import CN_TZ, cn_now

PROMPT = """
若有明确判断，请在文末按以下格式逐行给出相对复盘日收盘的方向。
每个期限只写一次。没有依据请写“不确定”，不要强行预测。
上证指数 T+1 看涨或看跌或不确定（三选一）
上证指数 T+5 看涨或看跌或不确定（三选一）
"""


def capture(report):
    lines = [s.strip() for s in report.get("content", "").splitlines()]
    calls = []
    for n in (1, 5):
        prefix = f"上证指数 T+{n} "
        found = [s for s in lines if s.startswith(prefix)]
        text = found[0] if len(found) == 1 else ""
        direction = text.removeprefix(prefix)
        calls.append(dict(text=text, direction=direction if direction in ("看涨", "看跌") else None,
                          horizon=n, base=report.get("as_of"), created=report["created_at"],
                          cutoff=report.get("as_of"), benchmark_at=report.get("benchmark_at"),
                          condition="收盘严格高于基准" if direction == "看涨" else
                          "收盘严格低于基准" if direction == "看跌" else None,
                          rule="SSE-close-v1", symbol="000001.SH", quality=report.get("seal_quality"),
                          versions=[]))
    return calls


def judge(call, days, prices, now):
    try:
        base = date.fromisoformat(call["base"])
        created = datetime.fromisoformat(call["created"])
    except (TypeError, ValueError):
        return {"state": "不可验证"}
    if created.tzinfo:
        created = created.astimezone(CN_TZ).replace(tzinfo=None)
    if not call["direction"] or created.date() < base:
        return {"state": "不可验证"}
    future = [d for d in days if d > base]
    if future and created >= datetime.combine(future[0], time(9, 15)):
        return {"state": "不可验证", "reason": "已进入观察期"}
    if base not in days:
        return {"state": "缺数据"}
    if len(future) < call["horizon"]:
        return {"state": "未到期" if days[-1] >= now.date() else "缺数据"}
    end = future[call["horizon"] - 1]
    if (now.date(), now.time()) < (end, time(15)):
        return {"state": "未到期", "end": str(end)}
    a, b = prices.get(base), prices.get(end)
    if not all(p and isfinite(p) and p > 0 for p in [a, b]):
        return {"state": "缺数据", "end": str(end)}
    hit = b > a if call["direction"] == "看涨" else b < a
    return {"state": "命中" if hit else "未命中", "end": str(end), "start_price": a,
            "end_price": b, "reason": "" if hit else "平盘" if a == b else "方向相反"}


def update(calls, days, prices, now):
    changed = False
    for call in calls:
        result = judge(call, days, prices, now)
        history = call["versions"]
        if not history or history[-1]["result"] != result:
            history.append({"at": now.isoformat(timespec="seconds"), "result": result})
            changed = True
    return changed


def verify(store, repo):
    from app.services.auction_benchmark import _local_trading_days
    from app.services.data_integrity import _trading_calendar

    if not any(r.get("forecasts") for r in store.list_reports()):
        return {"updated": False}
    now = cn_now()
    calendar = _trading_calendar()
    local = _local_trading_days(repo.store.data_dir)
    rows = repo.execute_all("SELECT date, close FROM kline_index_daily WHERE symbol = ? ORDER BY date",
                            ["000001.SH"])
    prices = {date.fromisoformat(str(d)[:10]): float(p) for d, p in rows if p is not None}
    days = sorted(set(local) | set(prices) | (calendar or set()))
    with store._lock:
        reports = store.list_reports()
        changed = False
        for report in reports:
            changed |= update(report.get("forecasts", []), days, prices, now)
        if changed:
            store._save_all(reports)
    return {"updated": changed}
