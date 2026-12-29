from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from app.data_providers import custom
from app.data_providers.base import ProviderRequestError
from app.data_providers.capabilities import build_capability_matrix
from app.plugins.public_cn import provider as module


@pytest.fixture
def make_provider():
    providers = []

    def make(handler, *, realtime_handler=None):
        provider = module.PublicChinaProvider()
        provider.close()
        provider._client = httpx.Client(transport=httpx.MockTransport(handler))
        provider._realtime_client = httpx.Client(transport=httpx.MockTransport(realtime_handler or handler))
        providers.append(provider)
        return provider

    yield make
    for provider in providers:
        provider.close()


def test_priority_and_bulk_queries_stay_on_distinct_connection_pools(make_provider):
    calls = []
    def answer(label):
        def handler(_request):
            calls.append(label)
            return httpx.Response(200, text=label)
        return handler
    provider = make_provider(answer("bulk"), realtime_handler=answer("realtime"))
    assert provider._get("https://example.test/data", "", priority=True).text == "realtime"
    assert provider._get("https://example.test/data", "").text == "bulk"
    assert calls == ["realtime", "bulk"]


def test_realtime_and_depth_preserve_quote_units_and_time(make_provider):
    fields = [""] * 39
    fields[1:6] = ["中芯国际", "688981", "134.42", "109.70", "117.50"]
    fields[9:29] = [value for i in range(1, 11) for value in ("134.42", str(i))]
    fields[30:] = [
        "20261127161500",
        "24.72",
        "22.53",
        "135.00",
        "116.10",
        "134.42/96836491/12306543461",
        "96836491",
        "1230654",
        "4.84",
    ]

    def handler(request):
        assert request.url.path == "/q=sh688981"
        quote = f'v_sh688981="{"~".join(fields)}";'
        return httpx.Response(200, content=quote.encode("gb18030"))

    provider = make_provider(handler)
    (quote,) = provider.get_realtime_symbols(["688981.SH"])
    assert quote["volume"] == pytest.approx(968364.91)
    assert quote["amount"] == 12306543461
    assert quote["change_pct"] == pytest.approx(0.2253)
    assert quote["turnover_rate"] == pytest.approx(0.0484)
    assert quote["timestamp"] == int(datetime(2026, 11, 27, 8, 15, tzinfo=UTC).timestamp() * 1000)
    depth = provider.get_depth_batch(["688981.SH"])["688981.SH"]
    assert depth["bid_volumes"] == [1, 2, 3, 4, 5]
    assert depth["ask_volumes"] == [6, 7, 8, 9, 10]


def test_market_discovery_is_cached_and_uses_explicit_markets(make_provider, monkeypatch):
    monkeypatch.setattr(module, "_MARKET_PAGE", 2)
    requests = []

    def handler(request):
        page = int(request.url.params["pn"])
        requests.append(page)
        rows = (
            [{"f12": "000001", "f13": 0}, {"f12": "600519", "f13": 1}]
            if page == 1
            else [{"f12": "920230", "f13": 0}]
        )
        return httpx.Response(200, json={"rc": 0, "data": {"total": 3, "diff": rows}})

    provider = make_provider(handler)
    assert provider._market_symbols() == ["000001.SZ", "600519.SH", "920230.BJ"]
    assert provider._market_symbols() == ["000001.SZ", "600519.SH", "920230.BJ"]
    assert requests == [1, 2]


def test_sector_memberships_merge_labels_with_exchange_suffix(make_provider):
    def handler(request):
        if request.url.path.endswith("newFLJK.php"):
            return httpx.Response(
                200,
                content=(
                    'var S_Finance_bankuai_class = {"gn_a":"gn_a,人工智能,1","gn_b":"gn_b,云计算,1"}'
                ).encode("gb18030"),
            )
        assert request.url.params["node"] in {"gn_a", "gn_b"}
        return httpx.Response(200, json=[{"symbol": "sz000001", "name": "平安银行"}])

    provider = make_provider(handler)
    assert provider.get_sector_memberships("concept") == [
        {"symbol": "000001.SZ", "name": "平安银行", "memberships": ["云计算", "人工智能"]},
    ]


@pytest.mark.parametrize("reverse_succeeds", [True, False])
def test_sector_memberships_retry_only_the_board_with_overlapping_pages(make_provider, monkeypatch, reverse_succeeds):
    from app.plugins.public_cn import sectors

    monkeypatch.setattr(sectors, "_PAGE_SIZE", 2)
    calls = []

    def handler(request):
        if request.url.path.endswith("newFLJK.php"):
            return httpx.Response(200, content=(
                '{"gn_a":"gn_a,人工智能,3","gn_b":"gn_b,云计算,1"}'.encode("gb18030")
            ))
        node, page, ascending = (request.url.params[key] for key in ("node", "page", "asc"))
        calls.append((node, page, ascending))
        symbols = {
            ("gn_a", "1", "1"): ["sz000001", "sz000002"],
            ("gn_a", "2", "1"): ["sz000002"],
            ("gn_a", "1", "0"): ["sz000003", "sz000002"],
            ("gn_a", "2", "0"): ["sz000001" if reverse_succeeds else "sz000002"],
            ("gn_b", "1", "1"): ["sz000002"],
        }
        return httpx.Response(200, json=[{"symbol": symbol} for symbol in symbols[node, page, ascending]])

    provider = make_provider(handler)
    if reverse_succeeds:
        rows = provider.get_sector_memberships("concept")
        assert [(row["symbol"], row["memberships"]) for row in rows] == [
            ("000001.SZ", ["人工智能"]),
            ("000002.SZ", ["云计算", "人工智能"]),
            ("000003.SZ", ["人工智能"]),
        ]
        assert len(calls) == 5
    else:
        with pytest.raises(ProviderRequestError, match="成分页重复"):
            provider.get_sector_memberships("concept")
    assert [(page, asc) for node, page, asc in calls if node == "gn_a"] == [
        ("1", "1"), ("2", "1"), ("1", "0"), ("2", "0"),
    ]
    assert ("gn_b", "1", "0") not in calls


@pytest.mark.parametrize("eastmoney", ["available", "error", "empty"])
def test_beijing_50_uses_sources_with_closed_daily_history(make_provider, eastmoney):
    end = datetime.now(module._SHANGHAI).date() - timedelta(days=1)
    start = end - timedelta(days=1)
    calls = []

    def handler(request):
        calls.append(request.url.host)
        if request.url.host == "ifzq.gtimg.cn":
            today = (end + timedelta(days=1)).isoformat()
            return httpx.Response(200, json={"data": {"bj899050": {"day": [[today, 100, 101, 102, 99, 30]]}}})
        if request.url.host == "push2his.eastmoney.com":
            assert request.url.params["secid"] == "0.899050"
            if eastmoney == "error":
                return httpx.Response(503)
            if eastmoney == "empty":
                return httpx.Response(200, json={"rc": 0, "data": None})
            return httpx.Response(200, json={"rc": 0, "data": {
                "code": "899050", "market": 0,
                "klines": [f"{day},100,{close},104,99,30,3000" for day, close in ((start, 101), (end, 103))],
            }})
        assert request.url.params["symbol"] == "bj899050"
        return httpx.Response(200, json=[
            {"day": day.isoformat(), "open": 100, "close": close, "high": 104, "low": 99, "volume": 3000}
            for day, close in ((start, 101), (end, 103))
        ])

    rows = make_provider(handler).get_daily(["899050.BJ"], start, end, asset_type="index")

    assert rows.select("symbol", "date", "close", "volume").rows() == [
        ("899050.BJ", start, 101.0, 30.0), ("899050.BJ", end, 103.0, 30.0),
    ]
    assert calls == (["push2his.eastmoney.com"] if eastmoney == "available"
                     else ["push2his.eastmoney.com", "money.finance.sina.com.cn"])


def test_public_index_catalog_ignores_eight_digit_variants(make_provider):
    provider = make_provider(
        lambda _: httpx.Response(
            200,
            json={
                "rc": 0,
                "data": {
                    "total": 2,
                    "diff": [
                        {"f12": "000001", "f13": 1, "f14": "上证指数"},
                        {"f12": "97008301", "f13": 0, "f14": "创业板算力R"},
                    ],
                },
            },
        )
    )
    rows = provider.get_instruments("index")
    assert [(item["symbol"], item["name"]) for item in rows] == [("000001.SH", "上证指数")]


def test_quote_error_and_legitimate_empty_are_distinct(make_provider):
    failing = make_provider(lambda _: httpx.Response(429))
    assert failing.get_realtime_indices(["000001.SH"]) is None
    with pytest.raises(ProviderRequestError):
        failing.get_depth_batch(["600519.SH"])
    with pytest.raises(ProviderRequestError):
        failing.test_dataset("realtime")
    empty = make_provider(lambda _: httpx.Response(200, text='v_sh000001="1";'))
    assert empty.get_realtime_indices(["000001.SH"]) == []


def test_stock_factors_convert_cumulative_values_before_filtering(make_provider):
    provider = make_provider(
        lambda _: httpx.Response(
            200,
            text=(
                'var sh600519hfq={"data":[{"d":"2025-06-18","f":"1.5"},'
                '{"d":"2024-06-17","f":"1.25"},{"d":"1900-01-01","f":"1"}]};'
            ),
        )
    )
    frame = provider.get_adj_factors(["600519.SH"], date(2025, 1, 1), None)
    assert frame.to_dicts() == [
        {"symbol": "600519.SH", "trade_date": date(2025, 6, 18), "ex_factor": 1.2}
    ]


def test_bulk_stock_factors_retry_only_incomplete_requests(make_provider):
    requests = []
    available = False

    def handler(request):
        ticker = request.url.path.split("/")[-2]
        requests.append(ticker)
        if ticker == "sz000001" and not available:
            raise httpx.ReadTimeout("intermittent timeout", request=request)
        return httpx.Response(200, text=(
            f'var {ticker}hfq={{"data":[{{"d":"2026-06-18","f":"1.2"}},'
            '{"d":"1900-01-01","f":"1"}]};'
        ))

    provider = make_provider(handler)
    symbols = ["000001.SZ", "600519.SH"]
    with pytest.raises(ProviderRequestError, match="intermittent timeout"):
        provider.get_adj_factors(symbols, date(2026, 7, 1), None)
    assert requests.count("sz000001") == 2
    assert requests.count("sh600519") == 1

    available = True
    progress = []
    frame = provider.get_adj_factors(
        symbols, date(2026, 1, 1), None,
        on_chunk_done=lambda current, total: progress.append((current, total)),
    )
    assert requests.count("sz000001") == 3
    assert requests.count("sh600519") == 1
    assert frame.sort("symbol").to_dicts() == [
        {"symbol": symbol, "trade_date": date(2026, 6, 18), "ex_factor": 1.2}
        for symbol in symbols
    ]
    assert progress[-1] == (2, 2)


def test_tencent_daily_requests_only_bars_needed_to_reach_window(make_provider):
    today = datetime.now(module._SHANGHAI).date()
    start = today - timedelta(days=6)
    end = today - timedelta(days=1)
    fetched = []

    def handler(request):
        fetched.append(request.url.params["param"])
        data = [[day.isoformat(), "10", "11", "12", "9", "100"] for day in (start, end, today)]
        return httpx.Response(200, json={"code": 0, "data": {"sh600519": {"day": data}}})

    provider = make_provider(handler)
    frame = provider.get_daily(["600519.SH"], start, end)

    assert fetched == [f"sh600519,day,{start.isoformat()},{end.isoformat()},7,"]
    assert frame["date"].to_list() == [start, end]


def test_stock_factor_batch_retains_available_data_when_one_beijing_ticker_is_missing(
    make_provider, caplog
):
    def handler(request):
        if "/sh600519/" not in request.url.path:
            return httpx.Response(404)
        return httpx.Response(
            200, text='var sh600519hfq={"data":[{"d":"2026-06-18","f":"1.2"},'
            '{"d":"1900-01-01","f":"1"}]};'
        )

    provider = make_provider(handler)
    progress = []
    frame = provider.get_adj_factors(
        ["810011.BJ", "600519.SH"], None, None,
        on_chunk_done=lambda current, total: progress.append((current, total)),
    )
    assert frame["symbol"].to_list() == ["600519.SH"]
    assert progress == [(1, 2), (2, 2)]
    assert "810011.BJ" in caplog.text
    with pytest.raises(ProviderRequestError, match="404"):
        provider.get_adj_factors(["810011.BJ"], None, None)
    with pytest.raises(ProviderRequestError, match="404"):
        provider.get_adj_factors(["810011.BJ", "810012.BJ"], None, None)


def test_etf_factors_use_ex_reference_and_no_event_skips_daily_fetch(make_provider):
    def handler(request):
        if request.url.path.endswith("hfq.js"):
            if "/sz159915/" in request.url.path:
                return httpx.Response(200, text='var sz159915hfq={"data":[{"d":"1900-01-01","s":"1","u":"0"}]}')
            return httpx.Response(200, text=(
                'var sh510300hfq={"data":[{"d":"2026-01-19","s":"1","u":"0.880"},'
                '{"d":"2025-06-18","s":"1","u":"0.757"},{"d":"1900-01-01","s":"1","u":"0"}]}'
            ))
        if request.url.host != "push2his.eastmoney.com":
            return httpx.Response(503)
        assert request.url.params["secid"] == "1.510300"
        lines = ["2026-01-16,4.905,4.859,4.919,4.838,100,485900",
                 "2026-01-19,4.737,4.738,4.769,4.718,100,473800"]
        return httpx.Response(200, json={"rc": 0, "data": {"code": "510300", "market": 1, "klines": lines}})

    provider = make_provider(handler)
    (row,) = provider.get_adj_factors(["510300.SH"], None, None, asset_type="etf").to_dicts()
    assert row["trade_date"] == date(2026, 1, 19)
    assert row["ex_factor"] == pytest.approx(4.859 / 4.736)
    assert provider.get_adj_factors(["159915.SZ"], None, None, asset_type="etf").is_empty()


def test_raw_bars_keep_datetime_window_and_do_not_invent_amount(make_provider):
    def handler(request):
        if request.url.host != "push2his.eastmoney.com":
            return httpx.Response(503)
        query = request.url.params
        assert query["fqt"] == "0"
        assert query["secid"] == "1.000001"
        if query["klt"] == "101":
            lines = ["2026-11-27,10,11,12,9,100,109000"]
        else:
            lines = ["2026-11-27 09:31,10,11,12,9,100,-", "2026-11-27 09:32,11,12,13,10,200,230000"]
        return httpx.Response(
            200, json={"rc": 0, "data": {"code": "000001", "market": 1, "klines": lines}}
        )

    provider = make_provider(handler)
    (day,) = provider.get_daily(["000001.SH"], date(2026, 11, 27), None, "index").to_dicts()
    assert (day["open"], day["close"], day["high"], day["low"], day["amount"]) == (
        10,
        11,
        12,
        9,
        109000,
    )
    end = datetime(2026, 11, 27, 1, 31, tzinfo=UTC)
    (bar,) = provider.get_minute(["000001.SH"], None, end, "index").to_dicts()
    assert bar["datetime"] == datetime(2026, 11, 27, 9, 31)
    assert bar["volume"] == 100
    assert bar["amount"] is None
    assert provider.get_minute(["000001.SH"], None, date(2026, 11, 26), "index").is_empty()


def test_financial_mapping_uses_publication_date_and_preserves_percentages(make_provider):
    def handler(request):
        assert request.url.params["reportName"] == "RPT_F10_FINANCE_MAINFINADATA"
        return httpx.Response(
            200,
            json={
                "code": 0,
                "result": {
                    "pages": 1,
                    "data": [
                        {
                            "SECUCODE": "600519.SH",
                            "REPORT_DATE": "2026-09-30",
                            "NOTICE_DATE": "",
                            "UPDATE_DATE": "2026-11-12",
                            "ROEJQ": 24.5,
                        },
                        {
                            "SECUCODE": "600519.SH",
                            "REPORT_DATE": "2026-06-30",
                            "NOTICE_DATE": "2026-08-15",
                            "UPDATE_DATE": "2026-08-20",
                            "ROEJQ": 16.75,
                        },
                        {
                            "SECUCODE": "600519.SH",
                            "REPORT_DATE": "2026-03-31",
                            "NOTICE_DATE": "2026-04-15",
                            "ROEJQ": 8.5,
                        },
                    ],
                },
            },
        )

    provider = make_provider(handler)
    (latest,) = provider.get_financials("metrics", ["600519.SH"], latest_only=True).to_dicts()
    assert latest["period_end"] == "2026-06-30"
    assert latest["announce_date"] == "2026-08-20"
    assert latest["roe"] == 16.75


def test_eastmoney_share_changes_use_effective_date_and_listed_a_shares(make_provider):
    def handler(request):
        assert request.url.params["reportName"] == "RPT_F10_EH_EQUITY"
        return httpx.Response(
            200,
            json={
                "code": 0,
                "result": {
                    "pages": 1,
                    "data": [
                        {
                            "SECUCODE": "000001.SZ",
                            "END_DATE": "2026-06-02",
                            "NOTICE_DATE": "2026-05-29",
                            "TOTAL_SHARES": 300_000_000,
                            "LISTED_A_SHARES": 180_000_000,
                        },
                    ],
                },
            },
        )

    provider = make_provider(handler)
    assert provider.get_financials("shares", ["000001.SZ"]).to_dicts() == [
        {
            "symbol": "000001.SZ",
            "period_end": "2026-06-02",
            "announce_date": "2026-05-29",
            "total_shares": 300_000_000,
            "float_shares": 180_000_000,
        }
    ]


def test_plugin_manifest_loads_without_key_and_routes_only_supplied_datasets(monkeypatch):
    from app.data_providers.custom import loader

    monkeypatch.setattr(loader, "_PROVIDERS", {})
    monkeypatch.setattr(loader, "_PLUGIN_STATUS", {})
    loader.load_bundled_manifest("public_cn")
    try:
        manifest = loader.plugin_manifest("public_cn")
        assert manifest and set(manifest["datasets"]) == set(
            custom.get_provider("public_cn").config.datasets
        )
        assert not manifest.get("api_key_env")
        assert not custom.provider_has_dataset("public_cn", "margin")
        matrix = build_capability_matrix(
            {"realtime_data_provider": "public_cn"}, tickflow_tier="none"
        )
        realtime = next(cap for cap in matrix["capabilities"] if cap["id"] == "realtime")
        assert realtime["usable"] and realtime["effective"] == "public_cn"
    finally:
        custom.get_provider("public_cn").close()
