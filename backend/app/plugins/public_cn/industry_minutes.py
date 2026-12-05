"""Eastmoney minute closes for the reference app's SW1 industry universe."""

from datetime import datetime, time
from math import isfinite

from app.data_providers.base import ProviderRequestError

# Board identifiers and display names from the RT-ResearchFlow SW1 catalog.
INDUSTRIES = {
    "BK0427": "公用事业", "BK0433": "农林牧渔", "BK0436": "纺织服饰", "BK0437": "煤炭",
    "BK0438": "食品饮料", "BK0456": "家用电器", "BK0464": "石油石化", "BK0478": "有色金属",
    "BK0479": "钢铁", "BK0486": "传媒", "BK0728": "环保", "BK1035": "美容护理",
    "BK1200": "电力设备", "BK1201": "电子", "BK1202": "房地产", "BK1203": "非银金融",
    "BK1204": "国防军工", "BK1205": "机械设备", "BK1206": "基础化工", "BK1207": "计算机",
    "BK1208": "建筑材料", "BK1209": "建筑装饰", "BK1210": "交通运输", "BK1211": "汽车",
    "BK1212": "轻工制造", "BK1213": "商贸零售", "BK1214": "社会服务", "BK1215": "通信",
    "BK1216": "医药生物", "BK1217": "综合", "BK1283": "银行",
}
_HOSTS = {True: "push2his.eastmoney.com", False: "push2delay.eastmoney.com"}


def fetch_industry_sessions(get, code: str, *, history: bool = True) -> dict[str, list[list[str | float]]]:
    if code not in INDUSTRIES:
        raise ProviderRequestError("不支持的行业指数")
    params = {
        "secid": f"90.{code}", "ndays": 5 if history else 1, "iscr": 0,
        "fields1": "f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
        "ut": "fa5fd1943c7b386f172d6893dbfba10b",
    }
    try:
        payload = get(f"https://{_HOSTS[history]}/api/qt/stock/trends2/get", "https://quote.eastmoney.com/", params).json()
        if payload["rc"] != 0:
            raise ValueError("provider status")
        data = payload["data"]
        if data is None:
            return {}
        if data["code"] != code or not isinstance(data["trends"], list):
            raise ValueError("unexpected industry response")
        sessions: dict[str, dict[str, float]] = {}
        for entry in data["trends"]:
            stamp, _open, close, *_ = entry.split(",")
            moment = datetime.strptime(stamp.strip(), "%Y-%m-%d %H:%M")
            at = moment.time()
            if not (time(9, 30) <= at <= time(11, 30) or time(13) <= at <= time(15)):
                continue
            price = float(close)
            key = at.strftime("%H:%M")
            points = sessions.setdefault(moment.date().isoformat(), {})
            if not isfinite(price) or price <= 0 or key in points:
                raise ValueError("invalid industry minute price")
            points[key] = price
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ProviderRequestError(f"东方财富行业分时响应异常（{code}）") from exc
    return {day: [[stamp, points[stamp]] for stamp in sorted(points)] for day, points in sessions.items()}
