"""Calculate earnings reactions and event windows from completed daily closes."""
from __future__ import annotations

from bisect import bisect_left
from datetime import date, timedelta
from statistics import fmean, median

from .sources import day, number

HORIZONS = {"pre": (-5, -1), "d0_1": (0, 1), "d0_5": (0, 5), "d0_20": (0, 20)}
MIN_EVENTS = 8
GROUPS = {
    "earnings_forecast": {"better": "预告向好", "worse": "预告向差"},
    "dragon_tiger": {"inflow": "席位净买入", "outflow": "席位净卖出"},
    "lockup": {"large": "解禁占总股本 ≥ 1%", "small": "解禁占总股本 < 1%"},
}


def _label(period: str) -> str:
    label = {"03-31": "一季报", "06-30": "半年报", "09-30": "三季报", "12-31": "年报"}
    return f"{period[:4]}年{label[period[5:]]}" if period[5:] in label else period


def _net_forecasts(rows):
    forecasts = []
    for row in rows:
        period, notice = day(row.get("REPORT_DATE")), day(row.get("NOTICE_DATE"))
        if (period and notice and row.get("PREDICT_FINANCE") in
                {"归属于上市公司股东的净利润", "归属于母公司股东的净利润", "归母净利润"}):
            low, high = number(row.get("PREDICT_AMT_LOWER")), number(row.get("PREDICT_AMT_UPPER"))
            if low is not None and high is not None:
                low, high = sorted((low, high))
            forecasts.append({"period": period, "notice_date": notice, "type": row.get("PREDICT_TYPE"),
                              "low": low, "high": high})
    return sorted(forecasts, key=lambda item: item["notice_date"], reverse=True)


def earnings(disclosures, estimates, forecasts, income, closes, today: str) -> dict:
    reports = {}
    for row in disclosures:
        period = day(row.get("REPORT_DATE"))
        actual = day(row.get("ACTUAL_PUBLISH_DATE"))
        if period and (period not in reports or (actual and not reports[period]["published"])):
            reports[period] = {"period": period, "label": row.get("REPORT_TYPE_NAME") or _label(period),
                               "published": actual if actual and actual <= today else None,
                               "date": day(row.get("APPOINT_PUBLISH_DATE")),
                               "first_date": day(row.get("FIRST_APPOINT_DATE"))}
    published = sorted((row for row in reports.values() if row["published"]), key=lambda r: r["period"], reverse=True)
    latest_period = published[0]["period"] if published else ""
    upcoming = min((r for r in reports.values() if not r["published"] and r["date"] and r["period"] > latest_period),
                   key=lambda r: r["period"], default=None)
    fy = (int(upcoming["period"][:4]) if upcoming else
          int(latest_period[:4]) + int(latest_period.endswith("12-31")) if latest_period else int(today[:4]))
    consensus = next((item for item in estimates if item["year"] == fy), None)
    forecasts = _net_forecasts(forecasts)
    next_forecast = next((row for row in forecasts if row["notice_date"] <= today
                          and row["period"] > latest_period and (not upcoming or row["period"] == upcoming["period"])), None)
    actual = {}
    for row in income:
        period, notice = day(row.get("REPORT_DATE")), day(row.get("NOTICE_DATE"))
        if period and notice and notice <= today:
            actual.setdefault(period, []).append((notice, number(row.get("PARENT_NETPROFIT"))))
    dates = sorted(closes)
    history = []
    for report in published[:8]:
        period, notice = report["period"], report["published"]
        pos = bisect_left(dates, notice)
        reaction_date = dates[pos] if pos < len(dates) else None
        forecast = next((row for row in forecasts if row["period"] == period and row["notice_date"] < notice
                         and row["low"] is not None and row["high"] is not None), None)
        values = [item for item in actual.get(period, []) if item[0] <= notice and item[1] is not None]
        net = max(values, default=(None, None), key=lambda item: item[0])[1]
        surprise = None
        if forecast and net is not None:
            low, high = forecast["low"], forecast["high"]
            middle = (low + high) / 2
            surprise = {"actual": net, "low": low, "high": high,
                        "position": "低于区间" if net < low else "高于区间" if net > high else "区间内",
                        "ratio": (net - middle) / abs(middle) if middle else None,
                        "notice_date": forecast["notice_date"]}
        history.append({"period": period, "label": report["label"], "published": notice, "reaction_date": reaction_date,
                        "change": closes[reaction_date] / closes[dates[pos - 1]] - 1 if reaction_date and pos else None,
                        "surprise": surprise})

    by_disclosure = sorted(history, key=lambda item: item["published"], reverse=True)
    latest = by_disclosure[0] if by_disclosure else None
    moves = {}
    for row in by_disclosure[1:]:
        if row["reaction_date"] and row["change"] is not None:
            if row["reaction_date"] == latest["reaction_date"]:
                continue
            moves.setdefault(row["reaction_date"], row)
    prior = list(moves.values())[:4]
    magnitude = fmean(abs(row["change"]) for row in prior) if len(prior) >= 2 else None
    reaction = {"prior_n": len(prior), "mean_abs": magnitude,
                "latest_vs_mean": abs(latest["change"]) / magnitude if magnitude and latest["change"] is not None else None,
                "latest_label": latest["label"] if latest else None}
    notes = []
    if not upcoming:
        notes.append("下一期预约披露日暂无公开记录。")
    if not consensus:
        notes.append(f"暂无 FY{fy} 全年每股收益一致预期。")
    if history and not dates:
        notes.append("暂无可用于计算财报反应的日 K。")
    return {"upcoming": upcoming, "consensus": consensus, "forecast": next_forecast, "history": history,
            "reaction": reaction, "notes": notes}


def _band(low, high, unit: str, divisor: float = 1) -> str:
    values = [f"{value / divisor:,.2f}" for item in (low, high) if (value := number(item)) is not None]
    return " 至 ".join(dict.fromkeys(values)) + unit if values else ""


def _event_row(kind: str, row: dict):
    if kind == "earnings_forecast":
        stamp = day(row.get("NOTICE_DATE"))
        classification = row.get("PREDICT_TYPE")
        group = ("better" if classification in {"预增", "略增", "扭亏", "减亏"} else
                 "worse" if classification in {"预减", "略减", "首亏", "增亏"} else None)
        label = " · ".join(str(value) for value in (day(row.get("REPORT_DATE")), row.get("PREDICT_FINANCE"), classification)
                           if value)
        detail = _band(row.get("PREDICT_AMT_LOWER"), row.get("PREDICT_AMT_UPPER"), "亿元", 1e8)
    elif kind.startswith("holder_"):
        stamp, label = day(row.get("NOTICE_DATE")), row.get("HOLDER_NAME") or "股东持股变动"
        detail = _band(row.get("CHANGE_NUM_SYMBOL"), None, "万股")
        group = None
    elif kind == "buyback":
        stamp, label = day(row.get("DIM_DATE")), "回购方案"
        detail = _band(row.get("REPURAMOUNTLOWER"), row.get("REPURAMOUNTLIMIT"), "亿元", 1e8)
        group = None
    elif kind == "survey":
        stamp, label = day(row.get("NOTICE_DATE")), row.get("RECEIVE_WAY_EXPLAIN") or "机构调研"
        detail = _band(row.get("SUM"), None, "家机构")
        group = None
    elif kind == "dragon_tiger":
        stamp, label = day(row.get("TRADE_DATE")), row.get("EXPLANATION") or "龙虎榜"
        net = number(row.get("BILLBOARD_NET_AMT"))
        group = ("inflow" if net > 0 else "outflow") if net else None
        detail = _band(net, None, "万元净额", 1e4)
    else:
        stamp, label = day(row.get("FREE_DATE")), row.get("FREE_SHARES_TYPE") or "限售解禁"
        ratio = number(row.get("TOTAL_RATIO"))
        group = ("large" if ratio >= 0.01 else "small") if ratio is not None else None
        detail = _band(row.get("ABLE_FREE_SHARES"), None, "万股")
        if ratio is not None:
            detail = f"{detail} · 占总股本 {ratio:.2%}" if detail else f"占总股本 {ratio:.2%}"
    return stamp, str(label), detail, group


def collect_events(kind: str, rows: list[dict], today: str) -> tuple[list[dict], list[dict], list[str]]:
    grouped = {}
    missing = 0
    for row in rows:
        stamp, label, detail, group = _event_row(kind, row)
        if stamp is None:
            missing += 1
            continue
        entry = grouped.setdefault(stamp, {"date": stamp, "labels": [], "details": [], "groups": set(), "ratios": []})
        if label and label not in entry["labels"]:
            entry["labels"].append(label)
        if detail and detail not in entry["details"]:
            entry["details"].append(detail)
        entry["groups"].add(group)
        if kind == "lockup":
            entry["ratios"].append(number(row.get("TOTAL_RATIO")))
    past, upcoming = [], []
    for entry in sorted(grouped.values(), key=lambda x: x["date"]):
        groups, ratios = entry.pop("groups"), entry.pop("ratios")
        direction = next(iter(groups)) if len(groups) == 1 else None
        if kind == "lockup" and ratios and all(ratio is not None for ratio in ratios):
            direction = "large" if sum(ratios) >= 0.01 else "small"
        entry["group"] = direction
        if entry["date"] <= today:
            past.append(entry)
        elif kind == "lockup":
            upcoming.append(entry)
    return past, upcoming, [f"{missing} 条记录缺少有效事件日期。"] if missing else []


def _stats(values):
    return {"n": len(values), "mean": fmean(values) if len(values) >= MIN_EVENTS else None,
            "median": median(values) if len(values) >= MIN_EVENTS else None,
            "positive_share": sum(value > 0 for value in values) / len(values) if len(values) >= MIN_EVENTS else None}


def event_study(kind: str, events: list[dict], upcoming: list[dict], stock: dict, benchmark: dict) -> dict:
    stock_dates = sorted(stock)
    calendar = [stamp for stamp in sorted(benchmark) if stock_dates and stamp <= stock_dates[-1]]
    windows, gaps = {}, []
    for event in events:
        stamp = event["date"]
        reaction = (date.fromisoformat(stamp) + timedelta(days=1)).isoformat() if kind == "dragon_tiger" else stamp
        pos = bisect_left(calendar, reaction)
        base = pos - 6
        if pos >= len(calendar) or base < 0 or not stock_dates or calendar[base] < stock_dates[0]:
            gap = "尚无反应日收盘行情" if pos >= len(calendar) else "事件前不足 6 个交易日行情"
            gaps.append({**event, "reason": gap})
            continue
        day0 = calendar[pos]
        if day0 in windows:
            previous = windows[day0]
            previous["dates"].append(stamp)
            previous["labels"] = list(dict.fromkeys([*previous["labels"], *event["labels"]]))
            previous["details"] = list(dict.fromkeys([*previous["details"], *event["details"]]))
            if previous["group"] != event["group"]:
                previous["group"] = None
            continue
        start_pos = bisect_left(stock_dates, calendar[base])
        price = stock[stock_dates[start_pos]] if calendar[base] in stock else stock[stock_dates[start_pos - 1]]
        base_index = benchmark[calendar[base]]
        halted = int(calendar[base] not in stock)
        returns = {}
        for i in range(base + 1, min(len(calendar), pos + 21)):
            stamp_i = calendar[i]
            next_price = stock.get(stamp_i, price)
            index_price = benchmark[stamp_i]
            returns[i - pos] = next_price / price - index_price / base_index
            halted += int(stamp_i not in stock)
            price, base_index = next_price, index_price
        horizons = {key: sum(returns[n] for n in range(lo, hi + 1)) if hi in returns else None
                    for key, (lo, hi) in HORIZONS.items()}
        path = []
        for value in returns.values():
            path.append((path[-1] if path else 0) + value)
        windows[day0] = {**event, "dates": [stamp], "day0": day0, "horizons": horizons, "halted_days": halted,
                         "days_after": max(returns), "path": path, "index": pos}

    items = list(windows.values())
    for i, item in enumerate(items):
        item["overlaps_prev"] = i > 0 and item["index"] - items[i - 1]["index"] <= 25
    summary = []
    for key, label in {"all": "全部", **GROUPS.get(kind, {})}.items():
        group = items if key == "all" else [e for e in items if e["group"] == key]
        if key != "all" and (not group or len(group) == len(items)):
            continue
        clean = [event for event in group if not event["halted_days"]]
        summary.append({"label": label, "n": len(group), "horizons": {
            horizon: _stats([event["horizons"][horizon] for event in clean if event["horizons"][horizon] is not None])
            for horizon in HORIZONS
        }})
    samples = [event["path"] for event in items if not event["halted_days"] and len(event["path"]) == 26]
    trend = None
    if len(samples) >= MIN_EVENTS:
        columns = list(zip(*samples, strict=True))
        trend = {"offsets": list(range(-5, 21)), "mean": [fmean(col) for col in columns],
                 "median": [median(col) for col in columns], "n": len(samples)}
    return {"events": [{k: v for k, v in item.items() if k != "index"} for item in reversed(items)],
            "upcoming": upcoming, "gaps": gaps, "summary": summary, "trend": trend}
