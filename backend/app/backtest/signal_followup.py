"""正式前复权回测的事后观察，禁止将这里的远期价格传回信号计算。"""
from collections import defaultdict
from math import isfinite
from statistics import median

import numpy as np
import polars as pl


def matrix_candidates(market, signals):
    i, j = np.nonzero(signals.entry)
    return [(market.symbols[col], market.timestamp_labels[row], "", None) for row, col in zip(i, j, strict=True)]


def followup(market, hits, trades, benchmark):
    dates = [str(d)[:10] for d in market.timestamp_labels]
    positions = {d: i for i, d in enumerate(dates)}
    columns = {s: i for i, s in enumerate(market.symbols)}
    index = {str(b["date"])[:10]: b["close"] for b in benchmark}
    axis = sorted(set(dates) | set(index))
    calendar = {d: i for i, d in enumerate(axis)}
    fills = {}
    for trade in trades:
        signal = trade.get("entry_signal_date")
        if not signal and len(str(trade.get("entry_date", ""))) > 10:
            # 分钟策略记录携带触发时刻，且仅支持当日入场。
            signal = trade["entry_date"]
        if signal:
            fills.setdefault((str(signal)[:10], trade["symbol"]), trade)
    first = {}
    for symbol, day, stamp, reason, *extra in hits:
        key = (str(day)[:10], symbol)
        if key not in first or stamp < first[key][0]:
            first[key] = stamp, reason, extra[0] if extra else None

    def price(field, d, col):
        if d not in positions or col is None:
            return None
        value = float(field[positions[d], col])
        return value if isfinite(value) and value > 0 else None

    rows = []
    for (day, symbol), (stamp, reason, observation) in sorted(first.items()):
        trade = None if reason else fills.get((day, symbol))
        col = columns.get(symbol)
        base = price(market.close, day, col)
        start = calendar.get(day)
        future = axis[start + 1:start + 6] if start is not None else []
        opening = price(market.open, future[0], col) if future else None
        periods = []
        for n in (1, 3, 5):
            period = {"state": "未到期" if len(future) < n and start is not None else "缺行情"}
            if len(future) >= n and base:
                end = future[n - 1]
                last = price(market.close, end, col)
                lows = [price(market.low, d, col) for d in future[:n]]
                if last and all(lows):
                    gain = last / base - 1
                    excess = gain - (index[end] / index[day] - 1) if index.get(day) and index.get(end) else None
                    period = {"state": "完整", "gain": gain, "excess": excess, "mae": min(0., min(lows) / base - 1)}
            periods.append(period)
        rows.append({
            "symbol": symbol, "date": day, "time": stamp, "periods": periods, **(observation or {}),
            "gap": opening / base - 1 if base and opening else None,
            "fill": trade["entry_date"] if trade else reason or "未匹配成交记录",
            "net": trade.get("pnl_pct") if trade else None,
        })
    return {
        "count": len(rows), "filled": sum(r["net"] is not None for r in rows),
        "coverage": [sum(r["periods"][i]["state"] == "完整" for r in rows) for i in range(3)],
        "rows": rows,
    }


def attribute(rows, panel, phases, version, dates):
    days = set(str(d)[:10] for d in dates)
    fields = {}
    cols = []
    if panel is not None and {"date", "symbol"} <= set(panel.columns):
        days.update(map(str, panel["date"].unique()))
        cols = [c for c in ("amount", "industry") if c in panel.columns]
    axis = sorted(days | set(phases))
    previous = dict(zip(axis[1:], axis[:-1], strict=True))
    if cols and rows:
        targets = pl.DataFrame({"date": [previous.get(r["date"]) for r in rows],
                                "symbol": [r["symbol"] for r in rows]})
        if panel.schema["date"] == pl.Date:
            targets = targets.with_columns(pl.col("date").cast(pl.String).str.to_date("%Y-%m-%d"))
        targets = targets.cast({"date": panel.schema["date"], "symbol": panel.schema["symbol"]})
        subset = panel.select("date", "symbol", *cols).join(targets, on=["date", "symbol"], how="semi")
        for item in subset.iter_rows(named=True):
            fields[str(item["date"]), item["symbol"]] = item
    groups = defaultdict(list)
    for row in rows:
        prior = previous.get(row["date"])
        item = fields.get((prior, row["symbol"]), {})
        amount = item.get("amount")
        bucket = "未知"
        if amount and isfinite(amount) and amount > 0:
            bucket = "不足1亿" if amount < 1e8 else "1至不足10亿" if amount < 1e9 else "10亿以上"
        row.update(phase=phases.get(prior) or "未知", industry=item.get("industry") or "未知",
                   liquidity=bucket, version=version)
        for dimension in ("phase", "industry", "liquidity", "version"):
            groups[dimension, row[dimension]].append(row)
    result = []
    for (dimension, label), sample in groups.items():
        group = dict(dimension=dimension, label=label, count=len(sample),
                     filled=sum(r["net"] is not None for r in sample))
        for metric in ("gain", "excess", "mae"):
            values = [r["periods"][2][metric] for r in sample if r["periods"][2].get(metric) is not None]
            group[metric] = median(values) if values else None
            group[metric + "_n"] = len(values)
        result.append(group)
    return result


def record_followup(recorder, market, hits, trades, benchmark, run_id, panel=None):
    if recorder is None or not hits:
        return
    try:
        _archive(recorder, market, hits, trades, benchmark, run_id, panel)
    except (OSError, ValueError, pl.exceptions.PolarsError):
        recorder.outputs["signal_followup"] = {"error": "候选表现未能生成或归档，请检查数据和存储空间"}


def _archive(recorder, market, hits, trades, benchmark, run_id, panel):
    from app.backtest.evidence import _manifest_path
    from app.services.fs_utils import atomic_write_parquet

    report = followup(market, hits, trades, benchmark)
    from app.services.regime_builder import load_regime_history
    hist = load_regime_history(recorder.data_dir)
    phases = {str(d): p for d, p in hist.select("date", "phase").iter_rows()} if "phase" in hist.columns else {}
    version = getattr(recorder, "definitions", {}).get("sha256", "未知")[:12]
    report["groups"] = attribute(report["rows"], panel, phases, version, market.timestamp_labels)
    if len(report["rows"]) > 500:
        path = _manifest_path(recorder.data_dir, run_id).with_suffix(".signals.parquet")
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = path.with_suffix(".lock")
        lock.touch(exist_ok=False)
        try:
            if path.exists() or path.is_symlink() or path.with_name(path.name + ".tmp").is_symlink():
                raise ValueError("信号明细路径不可用")
            atomic_write_parquet(pl.from_dicts(report["rows"], infer_schema_length=None), path)
        finally:
            lock.unlink(missing_ok=True)
        report["archive"] = path.name
        report["rows"] = report["rows"][:500]
    recorder.outputs["signal_followup"] = report
