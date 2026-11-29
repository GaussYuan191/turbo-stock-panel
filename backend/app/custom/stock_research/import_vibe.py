"""Import Vibe-Research stock journal files and persisted earnings snapshots once."""
from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from pydantic import ValidationError

from . import Criterion, Thesis
from .sources import day, number
from .store import ResearchStore


def _read(path: Path) -> dict:
    if not path.is_file():
        return {}
    if path.is_symlink() or path.stat().st_size > 24 * 1024 * 1024:
        raise ValueError(f"无法导入 {path.name}")
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} 不是 JSON 对象")
    return value


def _symbol(value) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.upper().strip()
    if re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", value):
        return value
    if re.fullmatch(r"[0-9]{6}", value):
        if value.startswith(("00", "30")):
            return f"{value}.SZ"
        if value.startswith("6"):
            return f"{value}.SH"
        if value.startswith(("4", "8", "92")):
            return f"{value}.BJ"
    return None


def _stamp(value) -> str:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("导入记录需要包含时区")
    return stamp.astimezone(UTC).isoformat(timespec="microseconds")


def _calc(data) -> float | None:
    return number(data.get("value")) if isinstance(data, dict) else None


def _earnings(raw: dict) -> dict:
    next_report = raw.get("upcoming")
    estimate = raw.get("consensus")
    forecast = raw.get("forecast")
    match = re.search(r"FY(\d{4})", estimate.get("label", "")) if estimate else None
    history = []
    for report in raw["history"]:
        surprise = report.get("surprise")
        history.append({
            "period": day(report["period"]), "label": report["id"], "published": day(report["published"]),
            "reaction_date": day(report.get("reaction_day")), "change": _calc(report.get("move")),
            "surprise": {
                "actual": number(surprise["actual"]), "low": number(surprise["low"]),
                "high": number(surprise["high"]), "ratio": _calc(surprise),
                "position": surprise.get("position_label") or "", "notice_date": None,
            } if surprise else None,
        })
    reaction = raw.get("reaction") or {}
    return {
        "upcoming": {
            "period": day(next_report["period"]), "label": next_report["label"], "date": day(next_report["date"]),
            "first_date": None, "note": next_report.get("note"),
        } if next_report else None,
        "consensus": {
            "year": int(match[1]), **{key: number(estimate.get(key)) for key in ("mean", "low", "high", "count")},
        } if match and number(estimate.get("mean")) is not None else None,
        "forecast": {
            "period": day(forecast["period"]), "notice_date": day(forecast["notice_date"]),
            "type": forecast["type"], "low": number(forecast.get("lower")), "high": number(forecast.get("upper")),
        } if forecast else None,
        "history": history,
        "reaction": {"prior_n": reaction.get("prior_n", 0), "latest_label": reaction.get("latest_id"),
                     "mean_abs": _calc(reaction.get("mean_abs")), "latest_vs_mean": _calc(reaction.get("latest_vs_mean"))},
        "notes": [item for item in raw.get("gaps", []) if isinstance(item, str)],
        "sources": [item for item in raw.get("sources", []) if isinstance(item, str)],
    }


def import_vibe(source: Path, target: Path) -> dict:
    store = ResearchStore(target)
    imported = {"earnings": 0, "thesis": 0, "criterion": 0, "skipped": 0}
    entries = _read(source / "page-cache" / "index.json").get("entries", [])
    # In case there are multiple historical cache descriptors, prefer the newest.
    for item in sorted(entries, key=lambda item: item.get("at", ""), reverse=True):
        path = urlsplit(item.get("request", {}).get("path", ""))
        if path.path != "/view/earnings_brief":
            continue
        key, symbol = item.get("key"), _symbol(parse_qs(path.query).get("symbol", [None])[0])
        if not symbol or not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
            imported["skipped"] += 1
            continue
        snapshot = _read(source / "snapshots" / f"page-{key}.json")
        raw = snapshot.get("payload")
        if not isinstance(raw, dict) or raw.get("market") != "CN" or _symbol(raw.get("symbol")) != symbol:
            imported["skipped"] += 1
            continue
        try:
            result, stamp = _earnings(raw), _stamp(snapshot["fetched_at"])
        except (KeyError, TypeError, ValueError):
            imported["skipped"] += 1
            continue
        _, count = store.save_snapshots([(symbol, "earnings", result), (symbol, "import.vibe.earnings", raw)],
                                        origin="Vibe-Research 迁入", saved_at=stamp, import_only=True)
        imported["earnings"] += int(count > 0)

    for kind, model in (("thesis", Thesis), ("criterion", Criterion)):
        rows = []
        for row in _read(source / "ledger" / f"{kind}.json").get("records", []):
            symbol = _symbol(row.get("symbol"))
            entry_id = row.get("id")
            if not symbol or not isinstance(entry_id, str) or not 1 <= len(entry_id) <= 80:
                imported["skipped"] += 1
                continue
            try:
                content = model.model_validate({**row, "kind": kind}).model_dump(mode="json", exclude={"kind"})
                rows.append({"id": entry_id, "symbol": symbol, "kind": kind, "data": content,
                             "created_at": _stamp(row["created_at"]), "updated_at": _stamp(row["updated_at"])})
            except (ValidationError, KeyError, TypeError, ValueError):
                imported["skipped"] += 1
        if rows:
            imported[kind] = store.import_journal(rows)
    return imported


def main() -> None:
    from app.config import settings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Vibe-Research 的 .local 路径")
    parser.add_argument("--data-dir", type=Path, default=settings.data_dir)
    args = parser.parse_args()
    if not args.source.is_dir():
        parser.error("源目录不存在")
    print(json.dumps(import_vibe(args.source, args.data_dir), ensure_ascii=False))


if __name__ == "__main__":
    main()
