"""public_cn 全量分钟 (full_minute) 的隔离契约测试。

覆盖: 腾讯 mkline 解析与成交量口径 (科创板股→手)、非当日 bar 过滤、
无成交分钟跳过、单只失败不阻断整轮、数据集声明。全部用假响应,
不依赖真实网络。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.data_providers.base import ProviderRequestError
from app.plugins.public_cn.provider import PublicChinaProvider

_SHANGHAI = ZoneInfo("Asia/Shanghai")


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def _stamp(day, hhmm: str) -> str:
    return day.strftime("%Y%m%d") + hhmm


def _tencent_payload(symbol_ticker: str, bars: list[list]) -> dict:
    return {"code": 0, "data": {symbol_ticker: {"m1": bars, "qt": {}}}}


def _provider(monkeypatch, payload) -> PublicChinaProvider:
    provider = PublicChinaProvider()
    monkeypatch.setattr(
        provider, "_get", lambda url, referer, params=None: _Resp(payload)
    )
    return provider


def test_tencent_minute_frame_normalizes_units_and_filters(monkeypatch):
    today = datetime.now(_SHANGHAI).date()
    previous = today - timedelta(days=1)
    payload = _tencent_payload(
        "sh600519",
        [
            # 前一交易日的 bar 必须被过滤
            [_stamp(previous, "1500"), "1.0", "1.0", "1.0", "1.0", "10.0", {}, "0"],
            [_stamp(today, "0930"), "1465.00", "1465.00", "1466.00", "1464.00", "100.0", {}, "0"],
            # 无成交分钟 (价格为 0) 跳过
            [_stamp(today, "0931"), "0", "0", "0", "0", "0", {}, "0"],
            [_stamp(today, "0932"), "1466.00", "1467.00", "1468.00", "1465.00", "50.5", {}, "0"],
        ],
    )
    provider = _provider(monkeypatch, payload)
    frame = provider._tencent_intraday_frame("600519.SH")

    assert frame.height == 2
    assert frame["symbol"].unique().to_list() == ["600519.SH"]
    assert frame["datetime"].to_list()[0] == datetime(today.year, today.month, today.day, 9, 30)
    assert frame["volume"].to_list() == [100.0, 50.5]
    assert frame["amount"].to_list() == [None, None]


def test_tencent_minute_frame_star_volume_converts_shares_to_lots(monkeypatch):
    today = datetime.now(_SHANGHAI).date()
    payload = _tencent_payload(
        "sh688981",
        [[_stamp(today, "0930"), "50.00", "50.10", "50.20", "49.90", "1234.0", {}, "0"]],
    )
    provider = _provider(monkeypatch, payload)
    frame = provider._tencent_intraday_frame("688981.SH")

    assert frame.height == 1
    assert frame["volume"].to_list() == [pytest.approx(12.34)]


def test_tencent_minute_frame_tolerates_error_envelope(monkeypatch):
    """接口报错时 data 是数组 (不是 dict), 解析必须软失败而不是抛 AttributeError。"""
    provider = _provider(monkeypatch, {"code": -1, "msg": "param error", "data": []})
    assert provider._tencent_intraday_frame("600519.SH").is_empty()
    assert provider.get_intraday_batch(["600519.SH"]).is_empty()


def test_get_intraday_batch_swallows_symbol_failures(monkeypatch):
    provider = PublicChinaProvider()

    def _boom(url, referer, params=None):
        raise ProviderRequestError("upstream down")

    monkeypatch.setattr(provider, "_get", _boom)
    frame = provider.get_intraday_batch(["600519.SH", "000001.SZ"])

    assert frame.is_empty()


def test_full_minute_dataset_declared():
    provider = PublicChinaProvider()
    assert "full_minute" in provider.config.datasets
    assert provider.get_intraday_batch([]).is_empty()
