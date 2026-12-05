"""Parse Tencent's recent-session price series without treating it as OHLC."""

from datetime import date, datetime, time
from math import isfinite

from app.data_providers.base import ProviderRequestError

_URL = "https://web.ifzq.gtimg.cn/appstock/app/day/query"


def fetch_minute_closes(get, ticker: str, trade_date: date) -> dict:
    try:
        payload = get(_URL, "https://gu.qq.com/", {"code": ticker}).json()
        if payload["code"] != 0:
            raise ValueError("unexpected response status")
        sessions = payload["data"][ticker]["data"]
        if not isinstance(sessions, list):
            raise ValueError("missing trading sessions")
        available = {}
        for session in sessions:
            day = datetime.strptime(session["date"], "%Y%m%d").date()
            if day in available or not isinstance(session["data"], list):
                raise ValueError("invalid trading session")
            available[day] = session["data"]
        points = {}
        for row in available.get(trade_date, []):
            stamp, price, *_ = row.split()
            if len(stamp) != 4 or not stamp.isascii() or not stamp.isdigit():
                raise ValueError("invalid minute")
            moment = time(int(stamp[:2]), int(stamp[2:]))
            if not (time(9, 30) <= moment <= time(11, 30) or time(13) <= moment <= time(15)):
                continue
            value = float(price)
            if not isfinite(value) or value <= 0 or moment in points:
                raise ValueError("invalid minute price")
            points[moment] = value
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ProviderRequestError("腾讯历史分时响应格式异常") from exc

    return {
        "source": "腾讯公开分时",
        "available_dates": sorted(day.isoformat() for day in available),
        "rows": [{"datetime": datetime.combine(trade_date, at).isoformat(), "close": points[at]} for at in sorted(points)],
    }
