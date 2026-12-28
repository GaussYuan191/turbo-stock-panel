"""Fixed paired research runs. Use an isolated DATA_DIR with the same local data."""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict
from datetime import date
from pathlib import Path

from app.backtest.engine import BacktestEngine
from app.backtest.history_batch import HistoryBatchConfig, run_history_batch
from app.backtest.strategy import StrategyBacktestService
from app.config import settings
from app.factors.store import load_runtime_registry
from app.strategy.engine import StrategyEngine
from app.tickflow.repository import DataStore, KlineRepository

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = Path(__file__).with_name("confirmation.json")


def snapshot_id(data):
    """Check inputs when resuming. Never mix jobs across code or data revisions."""
    plan = json.loads(PROTOCOL.read_text(encoding="utf8"))
    end = max(window[1] for window in [*plan["windows"], plan["continuous"]])
    digest = hashlib.sha256()
    sources = [ROOT / "backend/app", ROOT / "packages"]
    datasets = ("kline_daily_enriched", "kline_index_daily", "financials", "instruments",
                "adj_factor", "pit_universe", "kline_daily")
    for root, pattern in [(p, "*.py") for p in sources] + [(data / d, "*.parquet") for d in datasets]:
        for file in sorted(root.rglob(pattern)):
            # A running web instance can append benchmark days after the study ends.
            if root.name == "kline_index_daily" and file.parent.name.startswith("date="):
                if date.fromisoformat(file.parent.name[5:]) > date.fromisoformat(end):
                    continue
            digest.update(root.name.encode())
            digest.update(file.relative_to(root).as_posix().encode())
            digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


class CaptureService(StrategyBacktestService):
    """Preserve the actual portfolio curve before the history page compacts it."""

    def run(self, config, *args, **kwargs):
        result = super().run(config, *args, **kwargs)
        self.records[config.strategy_id] = {
            "config": asdict(config),
            "stats": result.stats,
            "error": result.error,
            "trades": result.trades,
            "equity": result.equity_curve,
        }
        return result


def main():
    plan = json.loads(PROTOCOL.read_text(encoding="utf8"))
    data = Path(os.environ["DATA_DIR"]).resolve()
    if data != Path(settings.data_dir).resolve() or data == ROOT / "data":
        raise ValueError("Use a dedicated snapshot directory")
    vault = data / "user_data/holdout_vault.json"
    if vault.exists() and json.loads(vault.read_text(encoding="utf-8-sig")).get("enabled"):
        raise ValueError("Research snapshot has a locked holdout")
    output = data / plan["id"]
    output.mkdir(exist_ok=True)
    saved = output / PROTOCOL.name
    if saved.exists() and saved.read_bytes() != PROTOCOL.read_bytes():
        raise ValueError("Protocol changed. Use a new research directory.")
    marker = output / "snapshot.sha256"
    identity = snapshot_id(data)
    if any(output.glob("20*.json")) and (not marker.exists() or marker.read_text() != identity):
        raise ValueError("Snapshot changed. Use a new research directory.")
    marker.write_text(identity, encoding="ascii")
    saved.write_bytes(PROTOCOL.read_bytes())
    load_runtime_registry(data)
    repo = KlineRepository(DataStore(data, defer_database=True))
    cases = plan["cases"]

    def candidate(sid):
        return {"params": {cases[sid]: True}} if sid in cases else {}

    jobs = [(window, 15) for window in plan["windows"]]
    jobs += [(plan["continuous"], slip) for slip in (5, 15)]
    for (start, end), slip in jobs:
        for enabled in (False, True):
            dest = output / f"{start}_{slip}_{int(enabled)}.json"
            if dest.exists():
                continue
            engine = StrategyEngine(
                strategy_dirs=[ROOT / "backend/app/strategy/builtin"],
                override_loader=candidate if enabled else None,
            )
            for sid, key in cases.items():
                params = {p["id"]: p["default"] for p in engine.get(sid).meta["params"]}
                if params[key] is not False:
                    raise ValueError(f"{sid}: candidate must be opt-in")
            service = CaptureService(BacktestEngine(repo), engine)
            service.records = {}
            config = HistoryBatchConfig(
                start=date.fromisoformat(start), end=date.fromisoformat(end),
                strategy_ids=list(cases), matching="open_t+1", entry_fill="open_t+1",
                exit_fill="open_t+1", price_basis="hfq", slippage_bps=float(slip),
                initial_capital=1_000_000, max_positions=5, commission_pct=0.0002,
                stamp_tax_pct=0.001, position_sizing="equal", mode="position",
            )
            result = run_history_batch(config, service, engine)
            if service.records.keys() != cases.keys():
                raise RuntimeError(result.get("error") or "Missing strategy result")
            for sid, row in service.records.items():
                if (row["config"]["params"] or {}).get(cases[sid], False) != enabled:
                    raise ValueError(f"{sid}: incorrect override")
            tmp = dest.with_suffix(".tmp")
            tmp.write_text(json.dumps(service.records, ensure_ascii=False, default=str), encoding="utf8")
            tmp.replace(dest)
            print(time.strftime("%H:%M:%S"), dest.name, result["summary"]["succeeded"],
                  [r["error"] for r in service.records.values() if r["error"]], flush=True)
            del result, service, engine


if __name__ == "__main__":
    main()
