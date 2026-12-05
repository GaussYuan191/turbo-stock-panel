"""Import exact-date public resonance facts from a read-only RT-ResearchFlow database."""

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, time
from math import isfinite
from pathlib import Path

from app.config import settings
from app.plugins.public_cn.industry_minutes import INDUSTRIES

from .industry_resonance import _root
from .resonance import _path as benchmark_path
from .storage import _read, _write

_BENCHMARKS = {"1.000001": "000001.SH", "1.000300": "000300.SH", "0.399006": "399006.SZ"}
_SOURCE = "RT-ResearchFlow 行业存档（东方财富）"


def _levels(item: dict, day: str) -> list:
    if item.get("tradeDate") != day or not isinstance(item.get("points"), list):
        return []
    levels = {}
    for point in item["points"]:
        stamp, change = point.get("time"), point.get("change")
        if not isinstance(stamp, str) or len(stamp) != 5 or not isinstance(change, (int, float)):
            raise ValueError("无效的历史分时样本")
        if not isfinite(change) or change <= -100 or stamp in levels:
            raise ValueError("历史分时存在重复时间或异常价格")
        at = time.fromisoformat(stamp)
        if time(9, 30) <= at <= time(11, 30) or time(13) <= at <= time(15):
            levels[stamp] = 1 + change / 100
    return [[stamp, levels[stamp]] for stamp in sorted(levels)]


def _breadth(item: dict) -> dict | None:
    counts = [item.get(name) for name in ("upCount", "downCount", "flatCount")]
    if all(isinstance(value, int) and not isinstance(value, bool) and value >= 0 for value in counts) and sum(counts):
        return {"up": counts[0], "covered": sum(counts)}
    return None


def import_snapshots(database: Path, data_dir: Path) -> dict:
    result = {}
    # mode=ro sees the running app's committed WAL rows and avoids changing its schema.
    with sqlite3.connect(database.resolve(strict=True).as_uri() + "?mode=ro", uri=True, timeout=5) as connection:
        rows = connection.execute(
            "SELECT trade_date, snapshot_json, snapshot_sha256 FROM market_resonance_daily_snapshots ORDER BY trade_date",
        )
        for compact_day, raw, expected in rows:
            if hashlib.sha256(raw.encode("utf-8")).hexdigest() != expected:
                continue
            snapshot = json.loads(raw)
            if snapshot.get("tradeDate") != compact_day:
                continue
            day = datetime.strptime(compact_day, "%Y%m%d").date()
            day_iso = day.isoformat()
            count = {"industries": 0, "benchmarks": 0}
            for item in snapshot.get("sectors", []):
                code = item.get("code")
                if code not in INDUSTRIES:
                    continue
                points = _levels(item, compact_day)
                if not points:
                    continue
                target = _root(data_dir) / day_iso / f"{code}.json"
                before = _read(target)
                # Preserve denser direct-source data while allowing exact-date breadth enrichment.
                use_archive = len(points) > len(before.get("points", []))
                breadth = _breadth(item)
                if use_archive or (breadth and breadth != before.get("breadth")):
                    after = {"points": points, "previous_close": 1, "source": _SOURCE,
                             "basis": "previous_close_relative"} if use_archive else before
                    if breadth:
                        after = {**after, "breadth": breadth}
                    _write(target, after)
                count["industries"] += 1
            for item in snapshot.get("benchmarks", []):
                symbol = _BENCHMARKS.get(item.get("code"))
                if not symbol:
                    continue
                points = _levels(item, compact_day)
                if not points:
                    continue
                target = benchmark_path(data_dir, symbol, day)
                if len(points) > len(_read(target).get("rows", [])):
                    _write(target, {
                        "symbol": symbol, "date": day_iso, "frequency": "1m",
                        "source": "RT-ResearchFlow 基准存档（东方财富）",
                        "basis": "previous_close_relative",
                        "available_dates": [day_iso],
                        "rows": [{"datetime": f"{day_iso}T{stamp}:00", "close": level} for stamp, level in points],
                    })
                count["benchmarks"] += 1
            result[day_iso] = count
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    print(json.dumps(import_snapshots(args.database, settings.data_dir), ensure_ascii=False))


if __name__ == "__main__":
    main()
