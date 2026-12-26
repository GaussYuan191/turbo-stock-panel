"""Replay one frozen code version and protocol via the website's native strategy service.

Run with the backend's locked Python environment. Data are already converted to TSP
tables: see the adjacent protocol and linked audit. No order placement / downloads.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code", type=Path, required=True, help="Git checkout of tested code")
    parser.add_argument("--source", type=Path, required=True, help="Read-only TSP market-data root")
    parser.add_argument("--financials", type=Path, help="Optional separate PIT financials directory")
    parser.add_argument("--workspace", type=Path, required=True, help="New empty working directory per code version")
    parser.add_argument("--output", type=Path, required=True, help="New JSON lines file; will not overwrite")
    parser.add_argument("--windows", default="halfyears", help="halfyears, examples or comma-separated protocol keys")
    args = parser.parse_args()
    rules = Path(__file__).with_name("protocol.json").read_bytes()
    protocol = json.loads(rules)
    names = (list(k for k in protocol["windows"] if "H" in k) if args.windows == "halfyears"
             else ["2019-check", "2022-check", "2024-check"] if args.windows == "examples"
             else args.windows.split(","))
    if not names or len(set(names)) != len(names) or set(names) - protocol["windows"].keys():
        parser.error("unknown/duplicate window")
    work, data, code = (p.resolve() for p in (args.workspace, args.source, args.code))
    guard = data / "user_data" / "holdout_vault.json"
    # A research data export may not silently detach a real user's sealed vault.
    if guard.exists() and json.loads(guard.read_text(encoding="utf-8")).get("enabled") is not False:
        parser.error("source has a locked or invalid vault; request an authorized pre-cutoff export, not an unlock")
    if work == data or data in work.parents or work in data.parents:
        parser.error("source and scratch workspace must be separate")
    if args.output.exists() or (work.exists() and any(work.iterdir())):
        parser.error("output and scratch workspace must be fresh (no reused version caches)")
    source = subprocess.check_output(["git", "-C", str(code), "rev-parse", "HEAD"], text=True).strip()
    if subprocess.run(["git", "-C", str(code), "diff", "--quiet", "HEAD", "--", "backend", "packages"]).returncode:
        parser.error("refuse dirty tracked engine/strategy source; commit first")
    work.mkdir(parents=True, exist_ok=True)
    for key in ("adj_factor", "instruments", "kline_daily", "kline_daily_enriched",
                "kline_index_daily", "kline_index_enriched", "pit_universe", "financials"):
        path = args.financials.resolve() if key == "financials" and args.financials else data / key
        if path.is_dir():
            (work / key).symlink_to(path, target_is_directory=True)
    os.environ["DATA_DIR"] = str(work)
    sys.path[:0] = [str(code / "backend"), *(str(p) for p in (code / "packages").glob("*/src"))]
    import polars as pl
    from app.backtest.engine import BacktestEngine
    from app.backtest.strategy import StrategyBacktestConfig, StrategyBacktestService
    from app.config import settings
    from app.factors.store import load_runtime_registry
    from app.strategy.engine import StrategyEngine
    from app.tickflow.repository import DataStore, KlineRepository
    assert Path(settings.data_dir).resolve() == work
    repo = KlineRepository(DataStore(work, defer_database=True))
    load_runtime_registry(work)
    service = StrategyBacktestService(BacktestEngine(repo),
                                     StrategyEngine(strategy_dirs=[code / "backend/app/strategy/builtin"]))
    if not (work / "kline_daily_enriched").exists():
        parser.error("missing kline_daily_enriched input")
    actual_bars = sorted(str(p.name)[5:] for p in (work / "kline_daily_enriched").glob("date=*"))
    if not actual_bars:
        parser.error("no dated market bars")
    benchdir = work / "kline_index_daily"
    benches = sorted(benchdir.rglob("*.parquet")) if benchdir.exists() else []
    index = (pl.scan_parquet(benches, hive_partitioning=False).filter(pl.col("symbol") == "000300.SH")
             .select("date", "close").collect().sort("date") if benches else None)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    tx = protocol["transaction"]
    with args.output.open("x", encoding="utf-8") as file:
        for wid in names:
            a,b = protocol["windows"][wid]
            d0,d1 = date.fromisoformat(a),date.fromisoformat(b)
            idx = None if index is None else index.filter(pl.col("date").cast(pl.Date).is_between(d0,d1))
            bench = float(idx[-1,"close"] / idx[0,"close"] - 1) if idx is not None and idx.height >= 2 else None
            dates = [d for d in actual_bars if a <= d <= b]
            for sid in protocol["strategies"]:
                for slip in tx["slippage_bps_each_side"]:
                    row = dict(git=source, protocol_sha256=hashlib.sha256(rules).hexdigest(), window=wid,
                               start=a, end=b, strategy=sid, slip=slip, benchmark=bench,
                               source_sessions=len(dates), benchmark_sessions=None if idx is None else idx.height)
                    try:
                        if not dates or (d0-date.fromisoformat(actual_bars[0])).days < 60 or (d1-date.fromisoformat(actual_bars[-1])).days > 7:
                            raise ValueError("history/warmup does not cover requested window")
                        cfg = StrategyBacktestConfig(strategy_id=sid, symbols=protocol["symbols"], start=d0,end=d1,
                            entry_fill=tx["fill"], exit_fill=tx["fill"], matching=tx["fill"],
                            price_basis=tx["price_basis"], commission_pct=tx["commission_one_way"],
                            stamp_tax_pct=tx["stamp_sell"], slippage_bps=slip, initial_capital=tx["capital"],
                            max_positions=tx["positions"], mode="position")
                        result = service.run(cfg)
                        if result.error:
                            raise ValueError(result.error)
                        row.update({k:result.stats.get(k) for k in ("n_trades","total_return","max_drawdown",
                            "win_rate","open_limit_source","open_limit_buy_known_rows","open_limit_total_rows")})
                        row["first_equity_date"] = result.equity_curve[0]["date"] if result.equity_curve else None
                        row["last_equity_date"] = result.equity_curve[-1]["date"] if result.equity_curve else None
                        row["status"] = "ok" if row["n_trades"] else "no_closed_trades"
                    except Exception as error:
                        row.update(status="unavailable", error=str(error))
                    file.write(json.dumps(row, ensure_ascii=False, default=str, allow_nan=False)+"\n")
                    file.flush()
            print(f"{source[:8]} {wid} complete", flush=True)


if __name__ == "__main__":
    main()
