"""public_cn 东财不可用时的兜底契约测试。

覆盖: 日K/分钟腾讯兜底解析与量纲 (科创板股→手)、长历史回补 fail-closed、
本地维表兜底、成交额缺失时的列类型。全部假响应, 不依赖网络。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import polars as pl
import pytest

from app import config
from app.data_providers.base import ProviderRequestError
from app.plugins.public_cn.provider import PublicChinaProvider

_SHANGHAI = ZoneInfo("Asia/Shanghai")


def test_public_realtime_falls_back_only_for_missing_symbols(monkeypatch):
    provider = PublicChinaProvider()
    fields = [""] * 39
    fields[3] = "10.5"
    fields[30] = "20261211093000"
    seen = []

    def fallback(symbols, asset_type):
        seen.extend(symbols)
        return [{"symbol": "600519.SH", "last_price": 1500.0, "timestamp": 1796952600000}]

    monkeypatch.setattr(provider, "_quotes", lambda _: iter([("600000.SH", fields)]))
    monkeypatch.setattr(provider, "_sina_realtime_rows", fallback)
    rows = provider.get_realtime_symbols(["600000.SH", "600519.SH"])
    assert seen == ["600519.SH"]
    assert {row["symbol"]: row["last_price"] for row in rows} == {"600000.SH": 10.5, "600519.SH": 1500.0}


def test_empty_kline_from_primary_tries_backup(monkeypatch):
    provider = PublicChinaProvider()
    row = {"symbol": "600519.SH", "date": date(2026, 12, 11), "close": 100.0}
    monkeypatch.setattr(provider, "_tencent_bars", lambda *_: [])
    monkeypatch.setattr(provider, "_sina_bars", lambda *_: [row])
    assert provider._bars("600519.SH", 101, None, None) == [row]


class _Resp:
    def __init__(self, payload):
        self._payload = payload
        self.text = json.dumps(payload, ensure_ascii=False)
        self.content = self.text.encode("gb18030", errors="replace")

    def json(self):
        return self._payload


def test_sina_rankings_require_a_matching_dated_quote(monkeypatch):
    market = [
        {"symbol": "sh600000", "amount": 5000, "turnoverratio": 5.25, "changepercent": -2.5},
        {"symbol": "sz000001", "amount": 4000, "turnoverratio": 4},
        {"symbol": "sz000002", "amount": 3500, "turnoverratio": 3},
    ]
    provider = _provider(monkeypatch, market)
    stamp = int(datetime(2026, 12, 1, 15, 35, tzinfo=_SHANGHAI).timestamp() * 1000)
    monkeypatch.setattr(provider, "_sina_realtime_rows", lambda symbols: [
        {"symbol": "600000.SH", "amount": 4999.8, "last_price": 10, "timestamp": stamp},
        {"symbol": "000001.SZ", "amount": 4000, "last_price": 11, "timestamp": stamp - 86_400_000},
        {"symbol": "000002.SZ", "amount": 3900, "last_price": 12, "timestamp": stamp},
    ])

    rows = provider.get_market_ranking("turnover_rate")

    assert [row["symbol"] for row in rows] == ["600000.SH"]
    assert rows[0]["snapshot_date"].isoformat() == "2026-12-01"
    assert rows[0]["turnover_rate"] == pytest.approx(0.0525)
    assert rows[0]["change_pct"] == pytest.approx(-0.025)


def test_tencent_daily_sends_requested_bounds_to_upstream(monkeypatch):
    provider = PublicChinaProvider()

    def get(url, referer, params):
        ticker, period, start, end, *_ = params["param"].split(",")
        assert (ticker, period, start, end) == ("sz002242", "day", "2025-12-01", "2026-12-01")
        return _Resp({"code": 0, "data": {"sz002242": {
            "day": [["2025-12-01", "10", "10", "11", "9", "30"]],
        }}})

    monkeypatch.setattr(provider, "_get", get)
    rows = provider._tencent_bars("002242.SZ", 101, datetime(2025, 12, 1), datetime(2026, 12, 1))
    assert rows[0]["date"] == date(2025, 12, 1)


def test_tencent_daily_parses_amount_from_newfqkline(monkeypatch):
    provider = PublicChinaProvider()

    def get(url, referer, params):
        assert url == "https://web.ifzq.gtimg.cn/appstock/app/newfqkline/get"
        assert params["param"].endswith(",")
        return _Resp({"code": 0, "data": {"sh000001": {
            "day": [
                ["2026-12-17", "3627.66", "3616.04", "3633.41", "3612.02", "390367016.00", {}, "0.80", "62427087.05", "0.00", "0.00"],
                ["2026-12-18", "3625.95", "3619.74", "3641.24", "3603.73", "423009350.00"],
            ],
        }}})

    monkeypatch.setattr(provider, "_get", get)
    rows = provider._tencent_bars("000001.SH", 101, datetime(2026, 12, 16), datetime(2026, 12, 18))
    assert rows[0]["amount"] == pytest.approx(62427087.05 * 10_000.0)
    assert rows[1]["amount"] is None


def _provider(monkeypatch, payload) -> PublicChinaProvider:
    provider = PublicChinaProvider()
    monkeypatch.setattr(provider, "_get", lambda url, referer, params=None: _Resp(payload))
    return provider


def test_daily_falls_back_to_tencent_when_eastmoney_fails(monkeypatch):
    provider = PublicChinaProvider()
    monkeypatch.setattr(
        provider, "_eastmoney_bars",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("blocked")),
    )
    payload = {
        "code": 0,
        "data": {"sh600519": {"day": [
            ["2026-11-27", "1469.990", "1472.360", "1481.410", "1452.990", "39808.000"],
            ["2026-11-30", "1465.000", "1465.500", "1490.000", "1456.360", "47754.000"],
        ]}},
    }
    monkeypatch.setattr(provider, "_get", lambda url, referer, params=None: _Resp(payload))

    rows = provider._bars(
        "600519.SH", 101,
        datetime(2026, 11, 26), datetime(2026, 11, 30, 23, 59),
    )

    assert [row["date"].isoformat() for row in rows] == ["2026-11-27", "2026-11-30"]
    assert rows[-1]["close"] == 1465.5
    assert rows[-1]["volume"] == 47754.0
    assert rows[-1]["amount"] is None


def test_daily_fallback_converts_star_volume_to_lots(monkeypatch):
    provider = PublicChinaProvider()
    monkeypatch.setattr(
        provider, "_eastmoney_bars",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("blocked")),
    )
    payload = {"data": {"sh688981": {"day": [
        ["2026-11-30", "133.080", "135.680", "139.980", "131.630", "89472585.000"],
    ]}}}
    monkeypatch.setattr(provider, "_get", lambda url, referer, params=None: _Resp(payload))

    rows = provider._bars(
        "688981.SH", 101, datetime(2026, 11, 29), datetime(2026, 11, 30, 23, 59),
    )

    assert rows[0]["volume"] == pytest.approx(894725.85)


def test_long_history_does_not_silently_use_tencent(monkeypatch):
    provider = PublicChinaProvider()
    monkeypatch.setattr(
        provider, "_eastmoney_bars",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("blocked")),
    )
    monkeypatch.setattr(
        provider, "_sina_bars",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("sina down")),
    )
    monkeypatch.setattr(
        provider, "_get",
        lambda *a, **k: _Resp({"data": {}}),
    )

    with pytest.raises(ProviderRequestError):
        provider._bars(
            "600519.SH", 101, datetime(2018, 1, 1), datetime(2026, 11, 30),
        )


def test_long_history_chunks_tencent_daily_when_eastmoney_fails(monkeypatch):
    provider = PublicChinaProvider()
    monkeypatch.setattr(
        provider, "_eastmoney_bars",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("blocked")),
    )
    monkeypatch.setattr(
        provider, "_sina_bars",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("sina down")),
    )
    windows: list[tuple[date, date]] = []

    def fake_tencent(symbol, period, start, end):
        assert symbol == "000001.SH" and period == 101
        assert start is not None and end is not None
        span = (end.date() - start.date()).days + 1
        assert span <= 600
        windows.append((start.date(), end.date()))
        return [
            {"symbol": symbol, "date": start.date(), "close": 3000.0 + len(windows)},
            {"symbol": symbol, "date": end.date(), "close": 3100.0 + len(windows)},
        ]

    monkeypatch.setattr(provider, "_tencent_bars", fake_tencent)
    rows = provider._bars(
        "000001.SH", 101, datetime(2021, 1, 1), datetime(2026, 11, 30),
    )

    assert len(windows) >= 4
    dates = [r["date"] for r in rows]
    assert dates == sorted(set(dates))
    assert dates[0] == date(2021, 1, 1)
    assert dates[-1] == date(2026, 11, 30)


def test_minute_fallback_returns_beijing_wallclock_rows(monkeypatch):
    provider = PublicChinaProvider()
    monkeypatch.setattr(provider, "_tencent_covers", lambda *_: True)
    monkeypatch.setattr(
        provider, "_eastmoney_bars",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("blocked")),
    )
    payload = {"data": {"sh600519": {"m1": [
        ["202611300930", "1465.00", "1465.00", "1466.00", "1464.00", "354.0", {}, "0"],
        ["202611301500", "1465.01", "1465.50", "1465.50", "1465.01", "2923.0", {}, "0"],
    ]}}}
    monkeypatch.setattr(provider, "_get", lambda url, referer, params=None: _Resp(payload))

    rows = provider._bars(
        "600519.SH", 1, datetime(2026, 11, 30), datetime(2026, 11, 30, 23, 59),
    )

    assert [row["datetime"] for row in rows] == [
        datetime(2026, 11, 30, 9, 30), datetime(2026, 11, 30, 15, 0),
    ]
    assert rows[0]["volume"] == 354.0
    assert rows[0]["amount"] is None


def test_instruments_fall_back_to_local_parquet(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "data_dir", tmp_path)
    folder = tmp_path / "instruments"
    folder.mkdir()
    pl.DataFrame({
        "symbol": ["600519.SH", "000001.SZ", "bad-code"],
        "name": ["贵州茅台", "平安银行", "坏代码"],
        "code": ["600519", "000001", "000000"],
        "exchange": ["SH", "SZ", "SZ"],
        "region": ["CN", "CN", "CN"],
        "type": ["stock", "stock", "stock"],
        "listing_date": ["2001-08-27", "1991-04-03", None],
    }).write_parquet(folder / "instruments.parquet")

    provider = PublicChinaProvider()
    monkeypatch.setattr(provider, "_fetch_instruments", lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("blocked")))
    rows = provider.get_instruments("stock")

    assert [row["symbol"] for row in rows] == ["600519.SH", "000001.SZ"]
    assert rows[0]["ext"]["listing_date"] == "2001-08-27"
    assert provider.last_instruments_meta("stock")["fallback"] is True


def test_market_symbols_prefers_current_instruments_file(tmp_path, monkeypatch):
    """P2 回归: 现行 instruments.parquet 优先于旧 part.parquet, 避免重复拉取与漏标的。"""
    monkeypatch.setattr(config.settings, "data_dir", tmp_path)
    folder = tmp_path / "instruments"
    folder.mkdir()
    pl.DataFrame({"symbol": ["600519.SH", "000001.SZ"]}).write_parquet(folder / "instruments.parquet")

    provider = PublicChinaProvider()
    called = []
    monkeypatch.setattr(provider, "get_instruments", lambda *a, **k: called.append(1) or [])
    assert provider._market_symbols() == ["600519.SH", "000001.SZ"]
    assert called == []

    # 新旧文件共存 (均在 24h 内) -> 仅返回现行文件标的
    pl.DataFrame({"symbol": ["300750.SZ"]}).write_parquet(folder / "part.parquet")
    assert provider._market_symbols() == ["600519.SH", "000001.SZ"]
    assert called == []


def test_market_symbols_legacy_part_parquet_compatible(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "data_dir", tmp_path)
    folder = tmp_path / "instruments"
    folder.mkdir()
    pl.DataFrame({"symbol": ["300750.SZ"]}).write_parquet(folder / "part.parquet")

    provider = PublicChinaProvider()
    monkeypatch.setattr(provider, "get_instruments", lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not fetch")))
    assert provider._market_symbols() == ["300750.SZ"]


def test_instrument_sync_preserves_as_of_on_public_cn_fallback(tmp_path, monkeypatch):
    """P2 回归: public_cn 远端失败回退本地旧表时, sync_instruments 不得覆写 as_of 为当天。"""
    from app.data_providers import custom as custom_sources
    from app.services import instrument_sync as isync
    from app.services import preferences

    monkeypatch.setattr(config.settings, "data_dir", tmp_path)
    folder = tmp_path / "instruments"
    folder.mkdir()
    old_day = date(2026, 12, 21)
    pl.DataFrame({
        "symbol": ["600519.SH"],
        "name": ["贵州茅台"],
        "code": ["600519"],
        "exchange": ["SH"],
        "region": ["CN"],
        "type": ["stock"],
        "as_of": [old_day],
    }).write_parquet(folder / "instruments.parquet")

    provider = PublicChinaProvider()
    monkeypatch.setattr(provider, "_fetch_instruments", lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("upstream down")))
    monkeypatch.setattr(preferences, "get_daily_data_provider", lambda: "public_cn")
    monkeypatch.setattr(custom_sources, "is_custom_provider", lambda name: name == "public_cn")
    monkeypatch.setattr(custom_sources, "get_provider", lambda name: provider)

    assert isync.sync_instruments(tmp_path) == 0
    df = pl.read_parquet(folder / "instruments.parquet")
    assert df["as_of"][0] == old_day
    assert isync.get_last_sync_status()["status"] == "local_fallback_preserved"
    assert isync.get_last_sync_status()["snapshot_as_of"] == "2026-12-21"


def test_configure_third_party_logging_suppresses_httpx_at_info():
    import logging

    from app.logfile import configure_third_party_logging

    httpx_logger = logging.getLogger("httpx")
    httpcore_logger = logging.getLogger("httpcore")
    prev_httpx, prev_core = httpx_logger.level, httpcore_logger.level
    try:
        configure_third_party_logging(logging.INFO)
        assert httpx_logger.level == logging.WARNING
        assert httpcore_logger.level == logging.WARNING
    finally:
        httpx_logger.setLevel(prev_httpx)
        httpcore_logger.setLevel(prev_core)


def test_tencent_cover_windows():
    now = datetime.now(_SHANGHAI)
    assert PublicChinaProvider._tencent_covers(101, now - timedelta(days=30))
    assert not PublicChinaProvider._tencent_covers(101, now - timedelta(days=1200))
    assert PublicChinaProvider._tencent_covers(1, now - timedelta(days=2))
    assert not PublicChinaProvider._tencent_covers(1, now - timedelta(days=30))


def test_sina_daily_parses_and_converts_shares_to_lots(monkeypatch):
    payload = [{
        "day": "2026-11-30", "open": "3600.538", "high": "3674.492",
        "low": "3592.509", "close": "3674.492", "volume": "64397096000",
    }]
    provider = _provider(monkeypatch, payload)
    rows = provider._sina_bars(
        "000001.SH", 101, datetime(2026, 11, 29), datetime(2026, 11, 30, 23, 59),
    )

    assert rows[0]["close"] == 3674.492
    assert rows[0]["volume"] == pytest.approx(643970960.0)
    assert rows[0]["amount"] is None


def test_bar_chain_falls_back_to_sina_when_tencent_fails(monkeypatch):
    provider = PublicChinaProvider()
    monkeypatch.setattr(
        provider, "_tencent_bars",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("tencent down")),
    )
    payload = [{
        "day": "2026-11-30", "open": "1465.0", "high": "1490.0",
        "low": "1456.36", "close": "1465.5", "volume": "4775406",
    }]
    monkeypatch.setattr(provider, "_get", lambda url, referer, params=None: _Resp(payload))

    rows = provider._bars(
        "600519.SH", 101, datetime(2026, 11, 29), datetime(2026, 11, 30, 23, 59),
    )

    assert rows[0]["close"] == 1465.5
    assert rows[0]["volume"] == pytest.approx(47754.06)


def test_bar_chain_fails_closed_on_long_history(monkeypatch):
    provider = PublicChinaProvider()
    monkeypatch.setattr(
        provider, "_tencent_bars",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("tencent down")),
    )
    monkeypatch.setattr(
        provider, "_sina_bars",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("sina down")),
    )
    monkeypatch.setattr(
        provider, "_eastmoney_bars",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("eastmoney down")),
    )

    with pytest.raises(ProviderRequestError):
        provider._bars("600519.SH", 101, datetime(2018, 1, 1), datetime(2026, 11, 30))


def test_eastmoney_circuit_breaker_skips_after_failure(monkeypatch):
    provider = PublicChinaProvider()
    calls = []

    def _down(*_a, **_k):
        calls.append(1)
        raise ProviderRequestError("blocked")

    monkeypatch.setattr(provider, "_get", _down)
    for _ in range(2):
        with pytest.raises(ProviderRequestError):
            provider._eastmoney("https://example.invalid", {})

    # 第二次起不再发请求 (熔断), 只保留首次的真实网络失败
    assert len(calls) == 1


def _sina_line(ticker, name, open_, prev, price, high, low, volume, amount):
    fields = [
        name, f"{open_:.3f}", f"{prev:.3f}", f"{price:.3f}", f"{high:.3f}", f"{low:.3f}",
        "0", "0", f"{volume:.0f}", f"{amount:.0f}",
        *(["0"] * 20), "2026-11-30", "15:00:00", "00", "",
    ]
    return f'var hq_str_{ticker}="' + ",".join(fields) + '";'


def test_sina_realtime_units_index_vs_stock(monkeypatch):
    text = "\n".join([
        _sina_line("sh600519", "贵州茅台", 1465.0, 1472.36, 1465.5, 1490.0, 1456.36, 4775406, 7007969842),
        _sina_line("sh000001", "上证指数", 3600.538, 3606.486, 3674.492, 3674.492, 3592.508, 643970960, 1094820262234),
    ])
    provider = PublicChinaProvider()
    monkeypatch.setattr(
        provider, "_get",
        lambda *a, **k: SimpleNamespace(content=text.encode("gb18030")),
    )

    stock = provider._sina_realtime_rows(["600519.SH"], "stock")[0]
    index = provider._sina_realtime_rows(["000001.SH"], "index")[0]

    assert stock["volume"] == pytest.approx(47754.06)   # 股 → 手
    assert index["volume"] == pytest.approx(643970960.0)  # 指数本身为手


def _sina_page(prefix: str, start: int, count: int) -> list[dict]:
    rows = []
    for offset in range(count):
        code = f"{start + offset:06d}"
        rows.append({"symbol": f"{prefix}{code}", "code": code, "name": f"标的{code}"})
    return rows


def test_instrument_list_falls_back_to_sina_and_pages(monkeypatch):
    """东财 clist 断连 → 新浪名单兜底; 按 100 条/页翻到不足一页为止。"""
    provider = PublicChinaProvider()
    monkeypatch.setattr(
        provider, "_eastmoney_instruments",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("blocked")),
    )
    pages = {1: _sina_page("sh", 600000, 100), 2: _sina_page("sh", 600100, 3)}
    calls: list[int] = []

    def fake_get(url, referer, params=None):
        calls.append(params["page"])
        return _Resp(pages[params["page"]])

    monkeypatch.setattr(provider, "_get", fake_get)

    rows = provider._fetch_instruments("stock")

    assert calls == [1, 2]
    assert len(rows) == 103
    assert rows[0]["symbol"] == "600000.SH"
    assert rows[0]["exchange"] == "SH"
    assert rows[0]["type"] == "stock"


def test_instrument_list_skips_foreign_and_duplicate_symbols(monkeypatch):
    provider = PublicChinaProvider()
    monkeypatch.setattr(
        provider, "_eastmoney_instruments",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("blocked")),
    )
    page = [
        {"symbol": "sh600519", "code": "600519", "name": "贵州茅台"},
        {"symbol": "hk00700", "code": "00700", "name": "腾讯控股"},
        {"symbol": "sz000001", "code": "000001", "name": "平安银行"},
        {"symbol": "sz000001", "code": "000001", "name": "平安银行"},
        {"symbol": "bj920000", "code": "920000", "name": "安徽凤凰"},
    ]
    monkeypatch.setattr(provider, "_get", lambda *a, **k: _Resp(page))

    rows = provider._fetch_instruments("stock")

    assert [row["symbol"] for row in rows] == ["000001.SZ", "600519.SH", "920000.BJ"]


def test_instrument_index_still_fails_closed_without_eastmoney(monkeypatch):
    """新浪没有指数名单节点: 指数维表不得假装成功返回空列表。"""
    provider = PublicChinaProvider()
    monkeypatch.setattr(
        provider, "_eastmoney_instruments",
        lambda *a, **k: (_ for _ in ()).throw(ProviderRequestError("blocked")),
    )

    with pytest.raises(ProviderRequestError):
        provider._fetch_instruments("index")


def test_eastmoney_finance_circuit_breaker_isolated_and_tolerates_transient_failure(monkeypatch):
    """财务接口独立熔断：单次抖动不立即熔断，且不影响 push2 熔断状态。"""
    provider = PublicChinaProvider()
    calls = []

    def _down(*_a, **_k):
        calls.append(1)
        raise ProviderRequestError("transient disconnect")

    monkeypatch.setattr(provider, "_get", _down)
    for _ in range(4):
        with pytest.raises(ProviderRequestError):
            provider._eastmoney("https://datacenter-web.eastmoney.com/api/data/v1/get", {}, finance=True)

    # 前 3 次真实发请求，第 4 次才触发财务独立冷却
    assert len(calls) == 3
    assert provider._em_down_until == 0.0
    assert provider._em_finance_down_until > 0.0


def test_metrics_fallback_cpd_continues_to_next_batches(monkeypatch):
    """metrics 某批触发 RPT_LICO_FN_CPD 降级时，仅替代该批并继续拉后续批次，且字段为 eps_basic。"""
    import polars as pl

    provider = PublicChinaProvider()
    monkeypatch.setattr("app.plugins.public_cn.provider.time.sleep", lambda _s: None)
    symbols = [f"{i:06d}.SZ" for i in range(1, 26)]  # 25 只 -> 2 批 (20 + 5)

    calls = []

    def fake_eastmoney(_url, params, finance=False):
        assert finance is True
        rn = params["reportName"]
        calls.append((rn, params["filter"]))
        if rn == "RPT_F10_FINANCE_MAINFINADATA" and "000001.SZ" in params["filter"]:
            raise ProviderRequestError("busy")
        if rn == "RPT_LICO_FN_CPD":
            return {
                "result": {
                    "data": [{
                        "SECUCODE": "000001.SZ",
                        "REPORTDATE": "2026-09-30 00:00:00",
                        "NOTICE_DATE": "2026-10-30 00:00:00",
                        "BASIC_EPS": 1.23,
                        "WEIGHTAVG_ROE": 10.5,
                        "BPS": 15.2,
                    }]
                }
            }
        return {
            "result": {
                "pages": 1,
                "data": [{
                    "SECUCODE": "000021.SZ",
                    "REPORT_DATE": "2026-09-30 00:00:00",
                    "NOTICE_DATE": "2026-10-30 00:00:00",
                    "EPSJB": 2.34,
                    "ROEJQ": 12.0,
                    "BPS": 18.0,
                }],
            }
        }

    monkeypatch.setattr(provider, "_eastmoney", fake_eastmoney)
    df = provider.get_financials("metrics", symbols, latest_only=True)
    assert isinstance(df, pl.DataFrame)
    assert set(df["symbol"].to_list()) == {"000001.SZ", "000021.SZ"}
    assert "eps_basic" in df.columns
    assert "eps" not in df.columns


def test_enrich_stock_listing_dates_backfills_from_orginfo(monkeypatch):
    """新浪兜底缺少 listing_date 时，通过 RPT_F10_BASIC_ORGINFO 批量补齐。"""
    provider = PublicChinaProvider()

    def fake_eastmoney(_url, params, finance=False):
        assert finance is True
        assert params["reportName"] == "RPT_F10_BASIC_ORGINFO"
        return {
            "result": {
                "data": [
                    {"SECUCODE": "000001.SZ", "LISTING_DATE": "1991-04-03 00:00:00"},
                    {"SECUCODE": "600519.SH", "LISTING_DATE": "2001-08-27 00:00:00"},
                ]
            }
        }

    monkeypatch.setattr(provider, "_eastmoney", fake_eastmoney)
    items = [
        {"symbol": "000001.SZ", "ext": {"listing_date": None}},
        {"symbol": "600519.SH", "ext": {"listing_date": None}},
        {"symbol": "000002.SZ", "ext": {"listing_date": "1991-01-29"}},
    ]
    out = provider._enrich_stock_listing_dates(items)
    assert out[0]["ext"]["listing_date"] == "1991-04-03"
    assert out[1]["ext"]["listing_date"] == "2001-08-27"
    assert out[2]["ext"]["listing_date"] == "1991-01-29"


def test_metrics_fallback_cpd_fetches_extra_ratios_and_paginates(monkeypatch):
    """RPT_LICO_FN_CPD 降级源应提取 gross_margin/revenue_yoy/net_income_yoy 并派生 net_margin，且支持翻页。"""
    provider = PublicChinaProvider()
    pages_seen = []

    def fake_eastmoney(_url, params, finance=False):
        assert finance is True
        assert params["reportName"] == "RPT_LICO_FN_CPD"
        page = params["pageNumber"]
        pages_seen.append(page)
        if page == 1:
            return {
                "result": {
                    "pages": 2,
                    "data": [{
                        "SECUCODE": "600519.SH",
                        "REPORTDATE": "2026-09-30 00:00:00",
                        "NOTICE_DATE": "2026-10-31 00:00:00",
                        "BASIC_EPS": 51.53,
                        "WEIGHTAVG_ROE": 24.47,
                        "BPS": 216.95,
                        "XSMLL": 89.58,
                        "YSTZ": 1.82,
                        "SJLTZ": -0.25,
                        "TOTAL_OPERATE_INCOME": 100.0,
                        "PARENT_NETPROFIT": 40.0,
                    }],
                }
            }
        return {
            "result": {
                "pages": 2,
                "data": [{
                    "SECUCODE": "000001.SZ",
                    "REPORTDATE": "2026-09-30 00:00:00",
                    "NOTICE_DATE": "2026-10-28 00:00:00",
                    "BASIC_EPS": 1.2,
                    "WEIGHTAVG_ROE": 9.0,
                    "BPS": 15.0,
                    "XSMLL": None,
                    "YSTZ": -2.0,
                    "SJLTZ": 3.5,
                    "TOTAL_OPERATE_INCOME": 200.0,
                    "PARENT_NETPROFIT": 50.0,
                }],
            }
        }

    monkeypatch.setattr(provider, "_eastmoney", fake_eastmoney)
    df = provider._get_metrics_fallback_cpd(["600519.SH", "000001.SZ"], limit=1)
    assert pages_seen == [1, 2]
    rows = {r["symbol"]: r for r in df.to_dicts()}
    assert rows["600519.SH"]["gross_margin"] == pytest.approx(89.58)
    assert rows["600519.SH"]["revenue_yoy"] == pytest.approx(1.82)
    assert rows["600519.SH"]["net_income_yoy"] == pytest.approx(-0.25)
    assert rows["600519.SH"]["net_margin"] == pytest.approx(40.0)
    assert rows["000001.SZ"]["net_margin"] == pytest.approx(25.0)
