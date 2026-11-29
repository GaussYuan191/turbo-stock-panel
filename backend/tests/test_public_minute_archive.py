from datetime import date, datetime

import pytest

from app.data_providers.base import ProviderRequestError
from app.plugins.public_cn import archive


def test_archive_validates_symbol_date_and_normalizes_share_volume(monkeypatch):
    day = date(2026, 10, 15)
    raw = ["2026-10-15", "20261015093500000", "sz.002436", "35.58", "37.28", "35.58", "37.10",
           "14633134", "534313926.99"]
    monkeypatch.setattr(archive, "_query", lambda code, date_: [raw])
    (row,) = archive.minute("002436.SZ", day).to_dicts()
    assert row["datetime"] == datetime(2026, 10, 15, 9, 35)
    assert row["close"] == 37.1 and row["volume"] == 146331.34
    with pytest.raises(ProviderRequestError):
        archive.minute("002436.SZ", date(2026, 10, 16))
    with pytest.raises(ProviderRequestError):
        archive.minute("002437.SZ", day)
    assert archive.minute("899050.BJ", day).is_empty()
