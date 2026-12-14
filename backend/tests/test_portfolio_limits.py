from app.custom.research_flow.limits import configure, evaluate, snapshot, weights


def test_concentration(tmp_path):
    lots = [{"account": a, "symbol": s, "qty": q} for a, s, q in
            [("x", "A", 2), ("x", "A", 4), ("x", "B", 4), ("y", "C", 1)]]
    quotes = [{"symbol": s, "price": 10, "industry": "工业", "quote_freshness": {"state": "live"}} for s in "AB"]
    x = weights(lots, quotes, "x")
    assert x["stocks"] == {"A": .6, "B": .4}
    assert x["industries"] == {"工业": 1}
    assert weights(lots, quotes, "y")["missing"] == ["C"]
    assert not weights([], [], "x")["stocks"]
    configure(tmp_path, "x", 50)
    for i in range(2):
        evaluate(tmp_path, lots, quotes, i)
    quotes[0]["price"] = 20 / 3
    quotes[0]["quote_freshness"]["state"] = "stale"
    evaluate(tmp_path, lots, quotes, 2)
    assert len(snapshot(tmp_path)["events"]) == 1
    quotes[0]["quote_freshness"]["state"] = "live"
    evaluate(tmp_path, lots, quotes, 3)
    quotes[0]["price"] = 10
    evaluate(tmp_path, lots, quotes, 4)
    assert [e["over"] for e in snapshot(tmp_path)["events"]] == [True, False, True]
    configure(tmp_path, "x", None)
    evaluate(tmp_path, [], [], 5)
    assert not snapshot(tmp_path)["rules"]
