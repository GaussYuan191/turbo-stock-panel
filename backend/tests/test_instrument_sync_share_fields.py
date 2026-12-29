"""标的维表同步: provider 不提供股本时不覆盖已有值。

回归背景: 部分行情源的 get_instruments 只返回代码/名称/市场/类型, 没有
股本与交易规则字段。旧实现整表覆盖后 float_shares/total_shares 变 null,
enriched 的 turnover_rate 随之全空, 依赖换手率与流通市值的策略 (起爆/5连阳)
直接筛出 0 只 —— 同一个策略换数据源结果就不同。
"""
from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from app.services import instrument_sync as isync


def _write_existing(data_dir: Path) -> None:
    out = data_dir / "instruments"
    out.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({
        "symbol": ["600000.SH", "000001.SZ"],
        "name": ["浦发银行", "平安银行"],
        "code": ["600000", "000001"],
        "exchange": ["SH", "SZ"],
        "region": ["CN", "CN"],
        "type": ["stock", "stock"],
        "listing_date": ["1999-11-10", "1991-04-03"],
        "total_shares": [2.9e10, 1.9e10],
        "float_shares": [2.9e10, 1.9e10],
        "tick_size": [0.01, 0.01],
        "limit_up": [11.0, 12.0],
        "limit_down": [9.0, 10.0],
    }).write_parquet(out / "instruments.parquet")


def _provider_rows(*symbols: str) -> list[dict]:
    """模拟只提供标识字段的行情源 (无股本/交易规则)。"""
    return [
        {
            "symbol": s, "name": s, "code": s.split(".")[0],
            "exchange": s.split(".")[1], "region": "CN", "type": "stock",
            "listing_date": None, "total_shares": None, "float_shares": None,
            "tick_size": None, "limit_up": None, "limit_down": None,
        }
        for s in symbols
    ]


def test_share_fields_restored_from_existing_table(tmp_path, monkeypatch) -> None:
    _write_existing(tmp_path)
    monkeypatch.setattr(
        isync, "_fetch_instruments_via_provider",
        lambda: _provider_rows("600000.SH", "000001.SZ"),
    )

    assert isync.sync_instruments(tmp_path) == 2

    df = pl.read_parquet(tmp_path / "instruments" / "instruments.parquet")
    by_symbol = {r["symbol"]: r for r in df.to_dicts()}
    assert by_symbol["600000.SH"]["float_shares"] == pytest.approx(2.9e10)
    assert by_symbol["600000.SH"]["total_shares"] == pytest.approx(2.9e10)
    assert by_symbol["600000.SH"]["tick_size"] == pytest.approx(0.01)
    assert by_symbol["000001.SZ"]["float_shares"] == pytest.approx(1.9e10)


def test_new_symbol_keeps_null_shares_instead_of_faking(tmp_path, monkeypatch) -> None:
    """新上市标的没有历史值 → 保持 null, 不伪造股本。"""
    _write_existing(tmp_path)
    monkeypatch.setattr(
        isync, "_fetch_instruments_via_provider",
        lambda: _provider_rows("600000.SH", "301999.SZ"),
    )

    isync.sync_instruments(tmp_path)

    df = pl.read_parquet(tmp_path / "instruments" / "instruments.parquet")
    new = df.filter(pl.col("symbol") == "301999.SZ")
    assert new.height == 1
    assert new["float_shares"][0] is None
    assert new["total_shares"][0] is None


def test_provider_fields_win_when_present(tmp_path, monkeypatch) -> None:
    """provider 自带股本时以 provider 为准 (不复用旧值)。"""
    _write_existing(tmp_path)
    rows = _provider_rows("600000.SH")
    rows[0]["float_shares"] = 1.0e9
    rows[0]["total_shares"] = 2.0e9
    monkeypatch.setattr(isync, "_fetch_instruments_via_provider", lambda: rows)

    isync.sync_instruments(tmp_path)

    df = pl.read_parquet(tmp_path / "instruments" / "instruments.parquet")
    assert df["float_shares"][0] == pytest.approx(1.0e9)
    assert df["total_shares"][0] == pytest.approx(2.0e9)


def test_no_existing_table_is_tolerated(tmp_path, monkeypatch) -> None:
    """首次同步且无历史维表: 不报错, 字段保持 null。"""
    monkeypatch.setattr(
        isync, "_fetch_instruments_via_provider",
        lambda: _provider_rows("600000.SH"),
    )

    assert isync.sync_instruments(tmp_path) == 1

    df = pl.read_parquet(tmp_path / "instruments" / "instruments.parquet")
    assert df["float_shares"][0] is None


def test_partial_provider_fields_filled_per_row(tmp_path, monkeypatch) -> None:
    """provider 只给部分标的股本时, 也要逐行补全 (不能整列跳过)。"""
    _write_existing(tmp_path)
    rows = _provider_rows("600000.SH", "000001.SZ")
    rows[0]["float_shares"] = 5.0e8  # 第一只有值, 第二只仍为空
    rows[0]["total_shares"] = 6.0e8
    monkeypatch.setattr(isync, "_fetch_instruments_via_provider", lambda: rows)

    isync.sync_instruments(tmp_path)

    df = pl.read_parquet(tmp_path / "instruments" / "instruments.parquet")
    by_symbol = {r["symbol"]: r for r in df.to_dicts()}
    assert by_symbol["600000.SH"]["float_shares"] == pytest.approx(5.0e8)
    assert by_symbol["000001.SZ"]["float_shares"] == pytest.approx(1.9e10)


@pytest.mark.parametrize("missing_name", [None, "", "   "])
def test_sync_preserves_known_names_when_provider_has_blanks(tmp_path, monkeypatch, missing_name):
    _write_existing(tmp_path)
    rows = pl.read_parquet(tmp_path / "instruments/instruments.parquet").to_dicts()
    rows[0]["name"] = missing_name
    rows[1]["name"] = "更新后的名称"
    monkeypatch.setattr(isync, "_fetch_instruments_via_provider", lambda: rows)

    isync.sync_instruments(tmp_path)

    result = pl.read_parquet(tmp_path / "instruments/instruments.parquet")
    assert result["name"].to_list() == ["浦发银行", "更新后的名称"]


def test_daily_price_limits_are_not_inherited_from_old_metadata(tmp_path, monkeypatch):
    _write_existing(tmp_path)
    monkeypatch.setattr(isync, "_fetch_instruments_via_provider", lambda: _provider_rows("600000.SH"))

    isync.sync_instruments(tmp_path)
    row = pl.read_parquet(tmp_path / "instruments/instruments.parquet").row(0, named=True)
    assert row["float_shares"] == pytest.approx(2.9e10)
    assert row["limit_up"] is None
    assert row["limit_down"] is None


@pytest.mark.parametrize(("mode", "current_limits"), [("none", False), ("free", False), ("api_key", True)])
def test_only_paid_metadata_can_supply_todays_price_limits(tmp_path, monkeypatch, mode, current_limits):
    from types import SimpleNamespace

    from app.tickflow import client

    item = {"symbol": "002172.SZ", "name": "澳洋健康", "ext": {
        "limit_up": 6.50, "limit_down": 5.32, "float_shares": 765140730.0,
    }}
    monkeypatch.setattr(isync, "_fetch_instruments_via_provider", lambda: None)
    monkeypatch.setattr(isync, "get_client", lambda: SimpleNamespace(
        exchanges=SimpleNamespace(get_instruments=lambda *args, **kwargs: [item]),
    ))
    monkeypatch.setattr(client, "current_mode", lambda: mode)
    isync.sync_instruments(tmp_path)
    row = pl.read_parquet(tmp_path / "instruments/instruments.parquet").row(0, named=True)
    assert row["limit_up"] == (6.50 if current_limits else None)
    assert row["limit_down"] == (5.32 if current_limits else None)
    assert row["float_shares"] == 765140730.0


def test_tickflow_partial_exchange_failure_preserves_full_snapshot(tmp_path, monkeypatch):
    """P1 回归: TickFlow 直连单市场超时或返回空列表时, 保留完整旧维表且不写残缺数据。"""
    from datetime import date
    from types import SimpleNamespace

    from app.tickflow import client

    data_by_ex = {
        "SH": [{"symbol": "600000.SH", "name": "浦发银行", "code": "600000", "exchange": "SH", "region": "CN", "type": "stock", "ext": {}}],
        "SZ": [{"symbol": "000001.SZ", "name": "平安银行", "code": "000001", "exchange": "SZ", "region": "CN", "type": "stock", "ext": {}}],
        "BJ": [{"symbol": "830001.BJ", "name": "北交测试", "code": "830001", "exchange": "BJ", "region": "CN", "type": "stock", "ext": {}}],
    }
    monkeypatch.setattr(isync, "_fetch_instruments_via_provider", lambda: None)
    monkeypatch.setattr(client, "current_mode", lambda: "free")

    # 1. 三市场全成功 -> 写入 3 行
    monkeypatch.setattr(isync, "get_client", lambda: SimpleNamespace(
        exchanges=SimpleNamespace(get_instruments=lambda ex, instrument_type="stock": data_by_ex[ex]),
    ))
    assert isync.sync_instruments(tmp_path) == 3
    status = isync.get_last_sync_status()
    assert status["status"] == "ok"

    # 2. 深圳超时 -> 返回 0, 保留原 3 行
    def _sz_timeout(ex, instrument_type="stock"):
        if ex == "SZ":
            raise TimeoutError("SZ timeout")
        return data_by_ex[ex]

    monkeypatch.setattr(isync, "get_client", lambda: SimpleNamespace(
        exchanges=SimpleNamespace(get_instruments=_sz_timeout),
    ))
    assert isync.sync_instruments(tmp_path) == 0
    df = pl.read_parquet(tmp_path / "instruments" / "instruments.parquet")
    assert df.height == 3
    assert isync.get_last_sync_status()["status"] == "incomplete_preserved"
    assert isync.get_last_sync_status()["missing_exchanges"] == ["SZ"]

    # 3. 北交所返回空列表 -> 返回 0, 保留原 3 行
    monkeypatch.setattr(isync, "get_client", lambda: SimpleNamespace(
        exchanges=SimpleNamespace(get_instruments=lambda ex, instrument_type="stock": [] if ex == "BJ" else data_by_ex[ex]),
    ))
    assert isync.sync_instruments(tmp_path) == 0
    assert pl.read_parquet(tmp_path / "instruments" / "instruments.parquet").height == 3
    assert isync.get_last_sync_status()["missing_exchanges"] == ["BJ"]

    # 4. 恢复并存在合法退市 (2 只) + 重复标的去重 -> 写入 2 行
    recovered = {
        "SH": data_by_ex["SH"] + data_by_ex["SH"],
        "SZ": data_by_ex["SZ"],
        "BJ": [{"symbol": "830001.BJ", "name": "北交测试", "code": "830001", "exchange": "BJ", "region": "CN", "type": "stock", "ext": {}}],
    }
    monkeypatch.setattr(isync, "get_client", lambda: SimpleNamespace(
        exchanges=SimpleNamespace(get_instruments=lambda ex, instrument_type="stock": recovered[ex]),
    ))
    assert isync.sync_instruments(tmp_path) == 3
    assert isinstance(pl.read_parquet(tmp_path / "instruments" / "instruments.parquet")["as_of"][0], date)


def test_tickflow_first_sync_incomplete_writes_nothing(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.tickflow import client

    monkeypatch.setattr(isync, "_fetch_instruments_via_provider", lambda: None)
    monkeypatch.setattr(client, "current_mode", lambda: "free")

    def _fail_bj(ex, instrument_type="stock"):
        if ex == "BJ":
            raise RuntimeError("BJ unavailable")
        return [{"symbol": f"60000{'1' if ex == 'SZ' else '0'}.{ex}", "ext": {}}]

    monkeypatch.setattr(isync, "get_client", lambda: SimpleNamespace(
        exchanges=SimpleNamespace(get_instruments=_fail_bj),
    ))
    assert isync.sync_instruments(tmp_path) == 0
    assert not (tmp_path / "instruments" / "instruments.parquet").exists()
    assert isync.get_last_sync_status()["status"] == "incomplete_no_snapshot"
