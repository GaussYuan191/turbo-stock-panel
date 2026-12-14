from datetime import date, timedelta
from types import SimpleNamespace

import polars as pl
import pytest

from app.backtest.signal_followup import followup


def test_first_hit_ex_dividend_missing_and_unfilled():
    days = [date(2026, 1, 9) + timedelta(days=i) for i in [0, 3, 4, 5, 6, 7]]
    panel = pl.DataFrame([dict(date=d, symbol='A', close=10 + i, open=10 + i, low=9 + i,
                               raw_close=20 if not i else 10 + i) for i, d in enumerate(days)])
    index = [{"date": str(d), "close": 100 + i} for i, d in enumerate(days)]
    hits = [('A', days[0], '14:32', None), ('A', days[0], '14:30', None),
            ('B', days[0], '14:30', '涨停拒买'), ('A', days[-1], '14:30', None)]
    trades = [{'symbol': 'A', 'entry_signal_date': str(days[0]), 'entry_date': str(days[1]), 'pnl_pct': .025}]
    market = SimpleNamespace(timestamp_labels=days, symbols=['A'], **{
        key: panel[key].to_numpy()[:, None] for key in ('open', 'low', 'close')
    })
    report = followup(market, hits, trades, index)
    assert len(report['rows']) == 3
    first, blocked, pending = report['rows']
    assert first['time'] == '14:30'
    assert first['gap'] == pytest.approx(.1)
    assert first['periods'][2]['excess'] == pytest.approx(.45)
    assert first['net'] == .025
    assert blocked['net'] is None and blocked['periods'][0]['state'] == '缺行情'
    assert pending['periods'][0]['state'] == '未到期'
    assert report['filled'] == 1


def test_large_signal_archive_is_complete_and_no_overwrite(tmp_path):
    import numpy as np

    from app.backtest.signal_followup import record_followup

    recorder = SimpleNamespace(data_dir=tmp_path, outputs={})
    prices = np.ones((1, 501))
    market = SimpleNamespace(timestamp_labels=["2026-01-09"], symbols=list(map(str, range(501))),
                             open=prices, low=prices, close=prices)
    hits = [(s, "2026-01-09", "", None) for s in market.symbols]
    record_followup(recorder, market, hits, [], [], "abc1234567")
    report = recorder.outputs["signal_followup"]
    assert len(report["rows"]) == 500
    path = tmp_path / "backtest_runs" / report["archive"]
    assert pl.read_parquet(path).height == 501
    record_followup(recorder, market, hits, [], [], "abc1234567")
    assert "error" in recorder.outputs["signal_followup"]

def test_groups_use_prior_only():
    from app.backtest.signal_followup import attribute

    rows = [{"date": "2026-12-08", "symbol": "A", "net": 0, "periods": [{}, {}, {"gain": .01}]}]
    panel = pl.DataFrame({"date": [date(2026, 12, 7)], "symbol": ["A"], "amount": [2e8], "industry": ["测试"]})
    groups = attribute(rows, panel, {"2026-12-07": "old", "2026-12-08": "future"}, "v1", ["2026-12-08"])
    assert rows[0]["phase"] == "old"
    assert len(groups) == 4 and all(g["count"] == g["filled"] == 1 for g in groups)
