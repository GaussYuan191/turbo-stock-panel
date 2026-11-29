from datetime import datetime, timedelta
from types import SimpleNamespace

import polars as pl
import pytest

from app.market_time import CN_TZ
from app.services import watchlist
from app.services.quote_freshness import QuoteFreshness
from app.services.watchlist_quotes import read_watchlist_quotes

NOW = datetime(2026, 11, 27, 10, tzinfo=CN_TZ)
STAMP = int(NOW.timestamp() * 1000)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(watchlist.settings, "data_dir", tmp_path)

    def stock(*, symbols, refresh):
        assert not refresh
        return pl.DataFrame([
            {"symbol": "600519.SH", "raw_close": 10.0, "close": 20.0, "change_pct": 0.25, "quote_ts": STAMP},
            {"symbol": "600519.SH", "raw_close": 9.0, "close": 18.0, "change_pct": None, "quote_ts": STAMP - 1000},
        ]), NOW.date()

    def other(asset, *, refresh):
        assert not refresh
        return pl.DataFrame(), None

    def prepared(asset, symbols):
        if asset == "etf" and "510300.SH" in symbols:
            return pl.DataFrame({
                "symbol": ["510300.SH"], "raw_close": [3.246], "close": [4.9],
                "date": [NOW.date() - timedelta(days=1)],
            })
        return pl.DataFrame()

    return SimpleNamespace(
        get_index_symbol_set=lambda: {"000001.SH"}, get_etf_symbol_set=lambda: {"510300.SH"},
        get_name_map=lambda symbols: {"600519.SH": "贵州茅台"}, get_enriched_latest=stock,
        get_enriched_latest_asset=other, get_prepared_daily=prepared,
    )


def test_watchlist_snapshot_uses_raw_prices_and_distinguishes_index_percentage_points(repo):
    watchlist.add_batch(["600519.SH", "510300.SH", "000001.SH", "000001.SZ"])
    service = SimpleNamespace(get_index_quotes=lambda symbols: pl.DataFrame({
        "symbol": ["000001.SH"], "last_price": [3150.0], "timestamp": [STAMP], "change_pct": [5.0],
    }))
    snapshot = read_watchlist_quotes(repo, service, None, QuoteFreshness(now=NOW, trading=True))
    assert [row["symbol"] for row in snapshot["quotes"]] == [row["symbol"] for row in watchlist.list_symbols()]
    rows = {row["symbol"]: row for row in snapshot["quotes"]}
    stock = rows["600519.SH"]
    assert (stock["name"], stock["price"], stock["change_pct"], stock["change_amount"]) == ("贵州茅台", 10, 0.25, 2)
    assert stock["quote_freshness"]["state"] == "live"
    assert rows["000001.SH"]["change_pct"] == 0.05
    assert rows["000001.SH"]["change_amount"] == pytest.approx(150)
    assert rows["510300.SH"]["price"] == 3.246
    assert rows["510300.SH"]["quote_freshness"]["state"] == "historical"
    assert rows["000001.SZ"]["price"] is None
    assert rows["000001.SZ"]["quote_freshness"]["state"] == "missing"


def test_selection_tracks_workbench_group_membership_and_deletion(repo):
    _, group = watchlist.create_group("核心观察")
    group_id = group["id"]
    watchlist.add("600519.SH", group_id=group_id)
    watchlist.add("000001.SZ")

    def snapshot(selection):
        return read_watchlist_quotes(repo, None, selection, QuoteFreshness(now=NOW, trading=True))

    assert [row["symbol"] for row in snapshot(group_id)["quotes"]] == ["600519.SH"]
    assert [row["symbol"] for row in snapshot("ungrouped")["quotes"]] == ["000001.SZ"]
    watchlist.delete_group(group_id)
    after = snapshot(group_id)
    assert after["group_id"] is None
    assert after["groups"] == []
    assert len(after["quotes"]) == 2
