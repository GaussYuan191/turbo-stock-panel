"""Public disclosure, EPS consensus, and dated event inputs."""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, replace
from datetime import date
from html.parser import HTMLParser

import httpx

_HTTP = httpx.Client(timeout=9, headers={"User-Agent": "Mozilla/5.0"})
_DATA = "https://datacenter-web.eastmoney.com/api/data/v1/get"
_PAGE_SIZE = 250
_MAX_PAGES = 20


class SourceError(RuntimeError):
    pass


def day(value) -> str | None:
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return None


def number(value) -> float | None:
    try:
        n = float(str(value).replace(",", "").replace("%", ""))
    except (ValueError, TypeError):
        return None
    return n if math.isfinite(n) else None


@dataclass(frozen=True)
class Report:
    table: str
    code: str
    order: str
    sort: str
    fields: str
    filters: tuple[tuple[str, str], ...] = ()


DISCLOSURES = Report("RPT_PUBLIC_BS_APPOIN", "SECURITY_CODE", "REPORT_DATE", "-1",
                     "REPORT_DATE REPORT_TYPE_NAME ACTUAL_PUBLISH_DATE APPOINT_PUBLISH_DATE FIRST_APPOINT_DATE")
FORECASTS = Report("RPT_PUBLIC_OP_NEWPREDICT", "SECURITY_CODE",
                   "NOTICE_DATE,REPORT_DATE,PREDICT_FINANCE_CODE", "-1,-1,1",
                   "NOTICE_DATE REPORT_DATE PREDICT_FINANCE_CODE PREDICT_FINANCE PREDICT_TYPE PREDICT_AMT_LOWER "
                   "PREDICT_AMT_UPPER ADD_AMP_LOWER ADD_AMP_UPPER PREDICT_CONTENT")
INCOME = Report("RPT_DMSK_FN_INCOME", "SECUCODE", "REPORT_DATE,NOTICE_DATE", "-1,-1",
                "REPORT_DATE NOTICE_DATE PARENT_NETPROFIT")
HOLDERS = Report("RPT_SHARE_HOLDER_INCREASE", "SECURITY_CODE", "NOTICE_DATE,HOLDER_NAME,START_DATE,END_DATE",
                 "-1,1,1,1", "NOTICE_DATE DIRECTION HOLDER_NAME START_DATE END_DATE CHANGE_NUM_SYMBOL AFTER_CHANGE_RATE")
EVENT_REPORTS = {
    "earnings_forecast": FORECASTS,
    "holder_increase": replace(HOLDERS, filters=(("DIRECTION", "增持"),)),
    "holder_decrease": replace(HOLDERS, filters=(("DIRECTION", "减持"),)),
    "buyback": Report("RPTA_WEB_GETHGLIST_NEW", "DIM_SCODE", "DIM_DATE,REPURCODE", "-1,1",
                      "DIM_DATE REPURCODE REPURPROGRESS REPURAMOUNTLOWER REPURAMOUNTLIMIT REPURAMOUNT"),
    "survey": Report("RPT_ORG_SURVEYNEW", "SECURITY_CODE", "NOTICE_DATE,RECEIVE_START_DATE", "-1,-1",
                     "NOTICE_DATE RECEIVE_START_DATE RECEIVE_WAY_EXPLAIN SUM IS_SOURCE NUMBERNEW",
                     (("IS_SOURCE", "1"), ("NUMBERNEW", "1"))),
    "dragon_tiger": Report("RPT_DAILYBILLBOARD_DETAILSNEW", "SECURITY_CODE", "TRADE_DATE,TRADE_ID", "-1,1",
                           "TRADE_DATE TRADE_ID EXPLANATION BILLBOARD_NET_AMT"),
    "lockup": Report("RPT_LIFT_STAGE", "SECURITY_CODE", "FREE_DATE,FREE_SHARES_TYPE", "-1,1",
                     "FREE_DATE FREE_SHARES_TYPE ABLE_FREE_SHARES TOTAL_RATIO BATCH_HOLDER_NUM"),
}


def report_rows(symbol: str, spec: Report, *, recent_only: bool = False) -> list[dict]:
    code = symbol if spec.code == "SECUCODE" else symbol[:6]
    selectors = ((spec.code, code), *spec.filters)
    where = "".join(f'({field}="{value}")' for field, value in selectors)
    columns = ",".join(dict.fromkeys((spec.code, *spec.fields.split(), *(field for field, _ in spec.filters))))
    rows = []
    seen = set()
    for page in range(1, _MAX_PAGES + 1):
        response = _HTTP.get(_DATA, params={
            "reportName": spec.table, "columns": columns, "filter": where,
            "sortColumns": spec.order, "sortTypes": spec.sort, "pageNumber": page,
            "pageSize": 40 if recent_only else _PAGE_SIZE,
        }, headers={"Referer": "https://data.eastmoney.com/"})
        payload = response.raise_for_status().json()
        if not isinstance(payload, dict):
            raise SourceError("东方财富报表结构异常")
        # 9201 是查无记录；9501 也用于无效字段等接口错误。
        if page == 1 and payload.get("code") == 9201:
            return []
        result = payload.get("result")
        if payload.get("success") is not True or "result" not in payload:
            raise SourceError("东方财富报表获取失败")
        if result is None and page == 1:
            return []
        if not isinstance(result, dict) or not isinstance(result.get("data"), list):
            raise SourceError("东方财富报表缺少明细")
        batch = result["data"]
        for row in batch:
            if not isinstance(row, dict) or any(str(row.get(field)) != value for field, value in selectors):
                raise SourceError("东方财富返回了其他标的或事件分类")
            # Missing report IDs can leave legitimate identical projections. Keep one per exact row.
            key = json.dumps(row, sort_keys=True, ensure_ascii=False)
            if key not in seen:
                seen.add(key)
                rows.append(row)
        pages = result.get("pages")
        if not isinstance(pages, int):
            raise SourceError("东方财富报表缺少分页信息")
        if recent_only or page >= pages:
            return rows
        if len(batch) < _PAGE_SIZE:
            raise SourceError("东方财富报表翻页未取全")
    raise SourceError("东方财富报表超过历史查询上限")


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self.table = None
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in {"td", "th"} and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.cell is not None:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table = None


def parse_consensus(html: str) -> list[dict]:
    parser = _Tables()
    parser.feed(html)
    for table in parser.tables:
        for index, header in enumerate(table):
            if not {"年度", "预测机构数", "均值"}.issubset(header):
                continue
            output = []
            for cells in table[index + 1:]:
                row = dict(zip(header, cells, strict=False))
                year, mean = row.get("年度", "")[:4], number(row.get("均值"))
                if re.fullmatch(r"[0-9]{4}", year) and mean is not None:
                    output.append({"year": int(year), "mean": mean, "low": number(row.get("最小值")),
                                   "high": number(row.get("最大值")), "count": number(row.get("预测机构数"))})
            return output
    if "盈利预测" in html or "暂无相关数据" in html:
        return []
    raise SourceError("同花顺盈利预测页结构异常或暂不可访问")


def consensus(symbol: str) -> list[dict]:
    response = _HTTP.get(f"https://basic.10jqka.com.cn/new/{symbol[:6]}/worth.html",
                         headers={"Referer": "https://basic.10jqka.com.cn/"},
                         follow_redirects=True).raise_for_status()
    encoding = "utf-8" if b"charset=utf-8" in response.content[:2000].lower() else "gb18030"
    return parse_consensus(response.content.decode(encoding, errors="replace"))
