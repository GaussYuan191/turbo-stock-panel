from datetime import date, datetime, timedelta

from app.services.recap_verification import capture, judge, update


def test_windows():
    days = [date(2026, 12, 7) + timedelta(days=i) for i in [0, 1, 2, 3, 4, 7]]
    now = datetime(2026, 12, 14, 16)
    r = {"as_of": "2026-12-07", "created_at": "2026-12-07T16:00:00",
         "content": "上证指数 T+1 看涨\n上证指数 T+5 看跌"}
    calls = capture(r)
    prices = dict(zip(days, [100, 101, 0, 0, 0, 100], strict=True))
    assert [judge(c, days, prices, now)["state"] for c in calls] == ["命中", "未命中"]
    assert judge(calls[1], days, prices, datetime(2026, 12, 14, 14))["state"] == "未到期"
    assert judge(calls[0], days, {}, now)["state"] == "缺数据"
    assert judge(capture(dict(r, content="上涨或下跌"))[0], days, prices, now)["state"] == "不可验证"
    assert judge(capture(dict(r, created_at="2026-12-08T09:30:00"))[0], days, prices, now)["state"] == "不可验证"
    assert update(calls, days, prices, now)
    assert not update(calls, days, prices, now)
    prices[days[1]] = 99
    assert update(calls, days, prices, now)
    assert len(calls[0]["versions"]) == 2

def test_capture_is_idempotent_and_retained_with_report(tmp_path, monkeypatch):
    from app.services import market_recap_reports as reports
    from app.services.json_report_store import JsonReportStore

    store = JsonReportStore("checks.json", 1, "mkr", False)
    monkeypatch.setattr(store, "_path", lambda: tmp_path / "checks.json")
    monkeypatch.setattr(reports, "_store", store)
    row = {"as_of": "2026-12-07", "slot": "post_close", "content": "上证指数 T+1 看涨"}
    saved = reports.save_report(row)
    assert reports.save_report(row)["id"] == saved["id"]
    assert len(store.list_reports()) == 1
    assert saved["forecasts"][1]["direction"] is None
    revised = reports.save_report(dict(row, content="上证指数 T+1 看跌"))
    assert revised["id"] != saved["id"]
    assert store.list_reports() == [revised]
