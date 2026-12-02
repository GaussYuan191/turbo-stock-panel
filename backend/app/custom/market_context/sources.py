"""Public market reports used by the dashboard extension."""

import math
import re
from datetime import date, datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

import httpx
import polars as pl

_CLIENT = httpx.Client(timeout=7, headers={"User-Agent": "Mozilla/5.0"})
_EASTMONEY = "https://datacenter-web.eastmoney.com/api/data/v1/get"
_CSI = "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/indicator/000300indicator.xls"
_CHINABOND = "https://yield.chinabond.com.cn/cbweb-pbc-web/pbc/historyQuery"
_CHINA = ZoneInfo("Asia/Shanghai")
_YAHOO_SYMBOLS = {
    "int_nikkei": "^N225",
    "znb_KOSPI": "^KS11",
    "hkHSI": "^HSI",
    "usDJI": "^DJI",
    "usIXIC": "^IXIC",
}
_GLOBAL = (
    ("usDJI", "道琼斯", "美股"),
    ("usIXIC", "纳斯达克综合", "美股"),
    ("hkHSI", "恒生指数", "港股"),
    ("hkHSTECH", "恒生科技", "港股"),
    ("int_nikkei", "日经225", "日本"),
    ("znb_KOSPI", "韩国KOSPI", "韩国"),
    ("hf_GC", "纽约金", "商品"),
    ("hf_OIL", "布伦特原油", "商品"),
)


def number(value) -> float | None:
    try:
        result = float(value)
    except (ValueError, TypeError):
        return None
    return result if math.isfinite(result) else None


def _get(url, *, params=None, referer=None, timeout=7):
    response = _CLIENT.get(url, params=params, headers={"Referer": referer} if referer else None, timeout=timeout)
    return response.raise_for_status()


def _report(name, fields, sort, limit, where, direction=-1):
    payload = _get(_EASTMONEY, referer="https://data.eastmoney.com/", params={
        "reportName": name, "columns": fields, "pageSize": limit, "pageNumber": 1,
        "sortColumns": sort, "sortTypes": direction, "filter": where,
    }).json()
    if payload.get("success") and payload.get("code") == 0:
        return (payload.get("result") or {}).get("data") or []
    # This service returns code 9501 for an empty report.
    if payload.get("code") == 9501:
        return []
    raise ValueError(f"东方财富报表 {name} 响应无效")


def margin(end: date) -> list[dict]:
    rows = _report("RPTA_RZRQ_LSHJ", "DIM_DATE,RZRQYE,RZJME,RZYEZB", "DIM_DATE", 60,
                   f"(DIM_DATE<='{end}')")
    return [
        {"date": row["DIM_DATE"][:10], "value": number(row["RZRQYE"]),
         "buy": number(row["RZJME"]), "ratio": number(row["RZYEZB"])}
        for row in reversed(rows) if number(row["RZRQYE"]) is not None
    ]


def dragon(end: date, direction: int) -> list[dict]:
    fields = "SECUCODE,SECURITY_NAME_ABBR,TRADE_DATE,BILLBOARD_NET_AMT,CHANGE_RATE,EXPLANATION"
    rows = _report("RPT_DAILYBILLBOARD_DETAILSNEW", fields, "BILLBOARD_NET_AMT", 40,
                   f"(TRADE_DATE='{end}')", direction)
    result = {}
    for row in rows:
        net = number(row["BILLBOARD_NET_AMT"])
        symbol = row["SECUCODE"]
        if net is None or net * -direction <= 0 or not symbol:
            continue
        result.setdefault(symbol, {
            "code": symbol, "name": row["SECURITY_NAME_ABBR"], "net": net,
            "change": number(row["CHANGE_RATE"]), "reason": row["EXPLANATION"],
        })
    return list(result.values())[:8]


def industry() -> list[dict]:
    payload = _get("https://push2.eastmoney.com/api/qt/clist/get",
                   referer="https://quote.eastmoney.com/", timeout=2.5, params={
        "pn": 1, "pz": 100, "po": 1, "np": 1, "fltt": 2,
        "invt": 2, "fid": "f62", "fs": "m:90+t:2", "fields": "f12,f14,f3,f62,f124",
    }).json()
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or payload.get("rc") != 0:
        raise ValueError("东方财富行业资金响应无效")
    rows = data.get("diff")
    if not isinstance(rows, list) or not rows or len(rows) != data.get("total"):
        raise ValueError("东方财富行业资金返回不完整")
    result = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        net, stamp = number(row.get("f62")), number(row.get("f124"))
        if net is not None and row.get("f12") and row.get("f14"):
            result.append({"code": row["f12"], "name": row["f14"], "change": number(row.get("f3")),
                           "net": net, "date": datetime.fromtimestamp(stamp, _CHINA).date() if stamp else None})
    return result


def sina_industry() -> list[dict]:
    # 新浪行业主动买卖净额（元）与东方财富的主力净额是不同指标。
    payload = _get(
        "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssl_bkzj_bk",
        params={"page": 1, "num": 100, "sort": "netamount", "asc": 0, "fenlei": "0"},
        referer="https://vip.stock.finance.sina.com.cn/moneyflow/", timeout=2.5,
    ).json()
    if not isinstance(payload, list):
        raise ValueError("新浪行业资金响应无效")
    rows = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        net = number(row.get("netamount"))
        change = number(row.get("avg_changeratio"))
        if net is not None and row.get("category") and row.get("name"):
            rows.append({"code": row["category"], "name": row["name"], "net": net,
                         "change": change * 100 if change is not None else None})
    return rows


def csi_valuation(end: date) -> list[dict]:
    table = pl.read_excel(BytesIO(_get(_CSI).content))
    columns = ["日期Date", "市盈率1（总股本）P/E1", "市盈率2（计算用股本）P/E2",
               "股息率1（总股本）D/P1", "股息率2（计算用股本）D/P2"]
    result = []
    for stamp, *values in table.select(columns).iter_rows():
        compact = str(stamp).replace("-", "").split(".")[0][:8]
        if not re.fullmatch(r"\d{8}", compact):
            continue
        day = date.fromisoformat(compact)
        if day <= end and all(number(value) is not None for value in values):
            result.append(dict(zip(("date", "pe", "pe_float", "dividend", "dividend_float"),
                                   (day, *(number(value) for value in values)), strict=True)))
    return sorted(result, key=lambda row: row["date"], reverse=True)


def bond_yields(end: date) -> dict[date, float]:
    begin = end - timedelta(days=30)
    page = _get(_CHINABOND, params={"startDate": begin, "endDate": end,
                                    "gjqx": 0, "qxId": "hzsylqx", "locale": "cn_ZH"}).text
    rows = [
        [re.sub(r"<[^>]+>|\s+", "", cell) for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)]
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S)
    ]
    header = next((row for row in rows if row[:2] == ["曲线名称", "日期"] and "10年" in row), None)
    if header is None:
        raise ValueError("中债国债曲线表头无效")
    col = header.index("10年")
    result = {}
    for row in rows:
        if len(row) == len(header) and row[0] == "中债国债收益率曲线":
            day, value = date.fromisoformat(row[1]), number(row[col])
            if begin <= day <= end and value is not None:
                result[day] = value
    return result


def global_quotes(tencent: bool) -> list[dict]:
    instruments = _GLOBAL[:4] if tencent else _GLOBAL[4:]
    codes = ",".join(code for code, _, _ in instruments)
    if tencent:
        response = _get(f"https://qt.gtimg.cn/q={codes}", referer="https://gu.qq.com/")
        pattern, separator, source = r'v_(\w+)="([^"]*)"', "~", "腾讯行情"
    else:
        response = _get(f"https://hq.sinajs.cn/list={codes}", referer="https://finance.sina.com.cn/")
        pattern, separator, source = r'hq_str_(\w+)="([^"]*)"', ",", "新浪行情"
    fields = dict(re.findall(pattern, response.content.decode("gb18030")))
    result = []
    for code, name, market in instruments:
        parts = fields.get(code, "").split(separator)
        price = change = stamp = None
        if tencent and len(parts) > 32:
            price, change, stamp = number(parts[3]), number(parts[32]), parts[30].replace("/", "-")
        elif code.startswith("hf_") and len(parts) > 12:
            price, previous = number(parts[0]), number(parts[7])
            change = (price / previous - 1) * 100 if price is not None and previous and previous > 0 else None
            stamp = f"{parts[12]} {parts[6]}"
        elif not tencent and len(parts) > 3:
            price, change = number(parts[1]), number(parts[3])
            stamp = f"{parts[6]} {parts[7]}" if len(parts) > 7 else None
        result.append({"code": code, "name": name, "market": market, "value": price if price and price > 0 else None,
                       "change": change, "time": stamp, "source": source})
    if not tencent:
        # 新浪部分全球指数只返回 4 个字段 (无时间戳, 数值可能长期不更新),
        # 用雅虎补一次最新报价; 失败保留原值, 不影响其他卡片。
        for row in result:
            symbol = _YAHOO_SYMBOLS.get(row["code"])
            if row["time"] is not None or not symbol:
                continue
            try:
                patch = _yahoo_quote(symbol)
            except Exception:  # noqa: BLE001 — 兜底源失败不阻断整卡
                continue
            if patch.get("value"):
                row.update(patch)
    return result


def _yahoo_quote(symbol: str) -> dict:
    from urllib.parse import quote as urlquote

    payload = _get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{urlquote(symbol)}",
        params={"interval": "1d", "range": "5d"},
    ).json()
    meta = payload["chart"]["result"][0]["meta"]
    price = number(meta.get("regularMarketPrice"))
    previous = number(meta.get("chartPreviousClose"))
    stamp = meta.get("regularMarketTime")
    return {
        "value": price,
        "change": (price / previous - 1) * 100 if price and previous else None,
        "time": datetime.fromtimestamp(stamp, _CHINA).strftime("%Y-%m-%d %H:%M") if stamp else None,
        "source": "Yahoo Finance",
    }
