"""Normalize public calendar dates and distinguish an empty feed from source failures."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx

from app.custom.stock_research.analysis import _label as report_label
from app.custom.stock_research.sources import (
    DISCLOSURES,
    EVENT_REPORTS,
    Report,
    SourceError,
    day,
    number,
)
from app.custom.stock_research.sources import report_rows as report_rows

SHANGHAI = ZoneInfo("Asia/Shanghai")
_MACRO_URL = "https://api-one-wscn.awtmt.com/apiv1/finance/macrodatas"
_HTTP = httpx.Client(timeout=8, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://wallstreetcn.com/"})
DIVIDENDS = Report(
    "RPT_SHAREBONUS_DET", "SECURITY_CODE", "EX_DIVIDEND_DATE", "-1",
    "EX_DIVIDEND_DATE PRETAX_BONUS_RMB IT_RATIO BONUS_RATIO ASSIGN_PROGRESS REPORT_DATE",
)
COMPANY_FEEDS = {
    "disclosure": ("reports", "预约披露", "东方财富 · 定期报告预约披露表", DISCLOSURES),
    "lockup": ("events.raw.lockup", "限售解禁", "东方财富 · 限售解禁", EVENT_REPORTS["lockup"]),
    "dividend": ("calendar.dividend", "分红送转", "东方财富 · 分红送转", DIVIDENDS),
}
MACRO_SOURCE = "华尔街见闻 · 全球宏观日历"


def company_events(kind, symbol, name, snapshot, today):
    rows, stamp = snapshot["data"], snapshot["saved_at"]
    source = COMPANY_FEEDS[kind][2]
    stamp_day = datetime.fromisoformat(stamp).astimezone(SHANGHAI).date().isoformat()
    latest_report = max(
        (day(row.get("REPORT_DATE")) or "" for row in rows
         if (actual := day(row.get("ACTUAL_PUBLISH_DATE"))) and actual <= today),
        default="",
    ) if kind == "disclosure" else ""
    for row in rows:
        if kind == "disclosure":
            date_ = day(row.get("APPOINT_PUBLISH_DATE"))
            period = day(row.get("REPORT_DATE"))
            if not date_ or not period or period <= latest_report:
                continue
            if date_ < today and stamp_day <= date_:
                continue
            title = row.get("REPORT_TYPE_NAME") or report_label(period)
            title += "已过预约日" if date_ < today else "预约披露"
            detail = ["以公司公告为准"] if date_ >= today else ["来源尚未列出实际披露日，以公司公告为准"]
        elif kind == "lockup":
            date_ = day(row.get("FREE_DATE"))
            title = "限售股解禁"
            shares = number(row.get("ABLE_FREE_SHARES"))
            detail = [f"实际解禁 {shares:,.2f} 万股"] if shares is not None else []
            if row.get("FREE_SHARES_TYPE"):
                detail.append(str(row["FREE_SHARES_TYPE"]))
        else:
            date_ = day(row.get("EX_DIVIDEND_DATE"))
            title = "除权除息日"
            detail = [
                f"每 10 股{label} {f'{value:,.4f}'.rstrip('0').rstrip('.')} {unit}"
                for field, label, unit in (("PRETAX_BONUS_RMB", "派", "元（税前）"),
                                           ("BONUS_RATIO", "送", "股"), ("IT_RATIO", "转增", "股"))
                if (value := number(row.get(field))) is not None and value > 0
            ]
            if row.get("ASSIGN_PROGRESS"):
                detail.append(str(row["ASSIGN_PROGRESS"]))
        if date_ and (date_ >= today or kind == "disclosure"):
            yield dict(date=date_, kind=kind, symbol=symbol, name=name, title=title,
                       detail=detail, source=source, fetched_at=stamp)


def macro_week(start: date, end: date) -> list[dict]:
    begin = datetime.combine(start, time.min, SHANGHAI)
    finish = datetime.combine(end + timedelta(days=1), time.min, SHANGHAI) - timedelta(seconds=1)
    response = _HTTP.get(_MACRO_URL, params={"start": int(begin.timestamp()), "end": int(finish.timestamp())})
    payload = response.raise_for_status().json()
    data = payload.get("data") if isinstance(payload, dict) and payload.get("code") == 20000 else None
    items = data.get("items") if isinstance(data, dict) else None
    if items is None and isinstance(data, dict) and "items" in data:
        items = []
    if not isinstance(items, list):
        raise SourceError("宏观日历响应格式异常")
    if not items and end - start == timedelta(days=6) and start <= datetime.now(SHANGHAI).date():
        raise SourceError("宏观日历已开始的一周未返回明细")
    rows = {}
    for item in items:
        if (not isinstance(item, dict) or not isinstance(item.get("public_date"), (int, float))
                or isinstance(item["public_date"], bool)):
            raise SourceError("宏观日历缺少有效发布时间")
        try:
            when = datetime.fromtimestamp(item["public_date"], SHANGHAI)
        except (ValueError, OverflowError, OSError) as exc:
            raise SourceError("宏观日历时间戳无效") from exc
        if not start <= when.date() <= end:
            raise SourceError("宏观日历返回了查询区间以外的数据")
        importance = item.get("importance")
        if type(importance) is not int or not 0 <= importance <= 4:
            raise SourceError("宏观日历重要度字段无效")
        if importance < 3:
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        clock = when.strftime("%H:%M")
        clock = None if clock in {"00:00", "12:02"} else clock
        unit = str(item.get("unit") or "")
        detail = [
            f"{label} {item[field]}{unit}" for field, label in
            (("actual", "公布"), ("forecast", "预期"), ("previous", "前值"))
            if item.get(field) not in (None, "")
        ]
        name = str(item.get("country") or "")
        key = when.isoformat(), name, title
        rows[key] = dict(date=when.date().isoformat(), time=clock, kind="macro", symbol=None,
                         name=name, title=title, detail=detail, source=MACRO_SOURCE)
    return list(rows.values())
