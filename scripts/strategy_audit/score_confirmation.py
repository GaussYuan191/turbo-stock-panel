"""Score frozen hypotheses from the complete paired runs, including losing trials."""
from __future__ import annotations

import csv
import json
import math
import os
from pathlib import Path

import numpy as np

from app.backtest.stats_v2 import bh_fdr_qvalues, newey_west_t, normal_two_sided_p


def paired_test(blocks):
    """Combine window-specific HAC variances of the sum without joining reset days."""
    variance = 0.0
    change = 0.0
    for delta in blocks:
        if not np.isfinite(delta).all() or len(delta) <= 22:
            return None
        if np.all(delta == 0):
            continue
        result = newey_west_t(delta, lag=20)
        if not result:
            return None
        variance += (len(delta) * result[2]) ** 2
        change += float(delta.sum())
    return normal_two_sided_p(change / math.sqrt(variance)) if variance > 0 else None


def save(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: round(float(v), 6) if isinstance(v, (float, np.floating)) else v
                             for k, v in row.items()})


def validate_pair(a, b, sid, key):
    # A copied baseline or a second, hidden change must not count as a test.
    left, right = (dict(trial["config"]) for trial in (a, b))
    for cfg, expected in ((left, {}), (right, {key: True})):
        if (cfg.pop("params") or {}) != expected:
            raise ValueError(f"Wrong treatment: {sid}")
        overrides = cfg.pop("overrides") or {}
        if overrides != ({"params": expected} if expected else {}):
            raise ValueError(f"Unexpected overrides: {sid}")
    if left != right or left["entry_fill"] != "open_t+1" or left["exit_fill"] != "open_t+1":
        raise ValueError(f"Unmatched pair: {sid}")


def evaluate(folder):
    plan = json.loads((folder / "confirmation.json").read_text(encoding="utf8"))
    cases = plan["cases"]
    blocks = {sid: [] for sid in cases}
    rows = []
    jobs = [(w, 15) for w in plan["windows"]]
    jobs += [(plan["continuous"], slip) for slip in (5, 15)]
    for (start, end), slip in jobs:
        pair = [
            json.loads((folder / f"{start}_{slip}_{flag}.json").read_text(encoding="utf8"))
            for flag in (0, 1)
        ]
        continuous = [start, end] == plan["continuous"]
        for sid, key in cases.items():
            a, b = (trial[sid] for trial in pair)
            validate_pair(a, b, sid, key)
            row = {"ID": sid, "研究条件": key, "开始": start, "结束": end,
                   "单侧滑点bp": slip, "连续三年": continuous}
            curves = []
            for group, trial in zip(("原", "新"), (a, b), strict=True):
                cfg = trial["config"]
                if (cfg["start"], cfg["end"], cfg["slippage_bps"], cfg["strategy_id"]) != (start, end, slip, sid):
                    raise ValueError(f"Wrong configuration: {sid} {start}")
                if trial["error"] or not trial["trades"]:
                    raise ValueError(f"Incomplete trial: {sid} {start} {trial['error']}")
                curve = np.array([x["value"] for x in trial["equity"]])
                if not np.isfinite(curve).all() or (curve <= 0).any() or curve[0] != cfg["initial_capital"]:
                    raise ValueError(f"Invalid equity: {sid} {start}")
                curves.append(curve)
                closed = [t for t in trial["trades"] if t["exit_reason"] not in {"end", "pending_exit"}]
                row[group + "收益%"] = 100 * (curve[-1] / curve[0] - 1)
                row[group + "年化%"] = 100 * ((curve[-1] / curve[0]) ** (252 / len(curve)) - 1) if continuous else None
                row[group + "回撤%"] = 100 * (curve / np.maximum.accumulate(curve) - 1).min()
                row[group + "平仓数"] = len(closed)
                row[group + "平仓胜率%"] = 100 * sum(t["pnl_amount"] > 0 for t in closed) / len(closed) if closed else None
                row[group + "平均仓位%"] = 100 * trial["stats"]["avg_exposure"]
            if [x["date"] for x in a["equity"]] != [x["date"] for x in b["equity"]]:
                raise ValueError("Misaligned dates")
            if not continuous:
                before, after = (np.diff(x) / x[:-1] for x in curves)
                blocks[sid].append(after - before)
            rows.append(row)
    summary = []
    for sid, key in cases.items():
        sample = [r for r in rows if r["ID"] == sid]
        windows = [r for r in sample if not r["连续三年"]]
        base, stress = [r for r in sample if r["连续三年"]]
        wins = [r["新收益%"] > r["原收益%"] for r in windows]
        worst = [min(r[group + "收益%"] for r in windows) for group in ("原", "新")]
        gain = all(r["新年化%"] > r["原年化%"] and r["新回撤%"] >= r["原回撤%"] for r in (base, stress))
        gate = sum(wins) >= 5 and sum(wins[-3:]) >= 2 and worst[1] >= worst[0] and gain
        summary.append({
            "ID": sid, "研究条件": key, "7窗胜出": sum(wins), "近3窗胜出": sum(wins[-3:]),
            "原最差窗%": worst[0], "新最差窗%": worst[1],
            "原年化%": base["原年化%"], "新年化%": base["新年化%"],
            "原回撤%": base["原回撤%"], "新回撤%": base["新回撤%"],
            "原15bp年化%": stress["原年化%"], "新15bp年化%": stress["新年化%"],
            "原15bp回撤%": stress["原回撤%"], "新15bp回撤%": stress["新回撤%"],
            "通过观察门槛": bool(gate), "双侧p": paired_test(blocks[sid]),
        })
    # Count all predeclared hypotheses, even a degenerate pair with no variance.
    q = bh_fdr_qvalues([1.0 if r["双侧p"] is None else r["双侧p"] for r in summary])
    for row, value in zip(summary, q, strict=True):
        row["BH校正q"] = value if row["双侧p"] is not None else None
    save(folder / "comparisons.csv", rows)
    save(folder / "summary.csv", summary)
    return summary


if __name__ == "__main__":
    protocol = json.loads(Path(__file__).with_name("confirmation.json").read_text(encoding="utf8"))
    evaluate(Path(os.environ["DATA_DIR"]) / protocol["id"])
