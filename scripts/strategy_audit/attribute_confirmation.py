"""Attribute continuous account returns using only the prior day's index regime."""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import polars as pl
from score_confirmation import save

from app.backtest.diagnostics import compute_return_concentration
from app.strategy.engine import StrategyEngine


def index_returns(data, end):
    files = sorted(
        p for p in (data / "kline_index_daily").glob("date=*/*.parquet")
        if p.parent.name[5:] <= end
    )
    idx = (
        pl.scan_parquet(files, hive_partitioning=False, extra_columns="ignore")
        .filter(pl.col("symbol") == "000300.SH")
        .select("date", "close")
        .collect()
        .sort("date")
    )
    if idx["date"].n_unique() != idx.height:
        raise ValueError("Duplicate benchmark date")
    return {str(k): v for k, v in idx.with_columns(pl.col("close").pct_change(60).shift(1)).iter_rows()}


def attribute(trial, benchmark, windows):
    dates = [pt["date"] for pt in trial["equity"]]
    vals = np.array([pt["value"] for pt in trial["equity"]])
    returns = np.r_[0, vals[1:] / vals[:-1] - 1]
    prior = np.array([benchmark[d] for d in dates], dtype=float)
    if not np.isfinite(prior).all() or vals[0] != trial["config"]["initial_capital"]:
        raise ValueError("Missing benchmark warmup or opening equity")
    masks = {"强势": prior > 0.05, "震荡": abs(prior) <= 0.05, "弱势": prior < -0.05}
    for start, end in windows:
        masks["连续" + end[:4]] = np.array([start <= d <= end for d in dates])
    bottom = int((vals / np.maximum.accumulate(vals) - 1).argmin())
    peak = int(vals[:bottom + 1].argmax())
    con = compute_return_concentration(trial["trades"], trial["equity"], vals[0])
    return {
        "回撤峰值日": dates[peak], "回撤谷底日": dates[bottom],
        "剔除前三标的净损益万元": round(con["pnl_ex_top3_symbols"] / 1e4, 2),
        "交易记录": len(trial["trades"]), "平均仓位百分比": round(trial["stats"]["avg_exposure"] * 100, 2),
        **{k + "%": round(float(np.prod(1 + returns[mask]) - 1) * 100, 2) for k, mask in masks.items()},
    }


def main():
    data = Path(os.environ["DATA_DIR"])
    protocol = Path(__file__).with_name("confirmation.json")
    plan = json.loads(protocol.read_text(encoding="utf8"))
    folder = data / plan["id"]
    if (folder / protocol.name).read_bytes() != protocol.read_bytes():
        raise ValueError("Mismatched protocol")
    start, end = plan["continuous"]
    benchmark = index_returns(data, end)
    engine = StrategyEngine(strategy_dirs=[protocol.parents[2] / "backend/app/strategy/builtin"])
    rows = []
    for slip in (5, 15):
        for enabled in (0, 1):
            trials = json.loads((folder / f"{start}_{slip}_{enabled}.json").read_text(encoding="utf8"))
            for sid in plan["cases"]:
                rows.append({
                    "策略": engine.get(sid).meta["name"], "ID": sid, "单侧滑点bp": slip,
                    "条件": "候选" if enabled else "默认",
                    **attribute(trials[sid], benchmark, plan["windows"][-3:]),
                })
    save(folder / "stages.csv", rows)


if __name__ == "__main__":
    main()
