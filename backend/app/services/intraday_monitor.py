"""Personal minute-monitor orchestration and reproducible preview."""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime

import polars as pl

from app.market_time import CN_TZ
from app.services import alert_store, personal_watch
from app.strategy import intraday_monitor as metric

logger = logging.getLogger(__name__)


def eligible_targets(repo, rules: list[dict]) -> dict[str, list[str]]:
    targets = personal_watch.read(repo.store.data_dir).targets
    stocks = [
        target for target in targets
        if target.symbol.endswith((".SH", ".SZ", ".BJ")) and repo.resolve_asset_type(target.symbol) == "stock"
    ]
    stocks.sort(key=lambda target: (target.qty <= 0, target.symbol))
    result = {}
    for rule in rules:
        scope = rule["intraday"]["scope"]
        selected = set(rule["symbols"])
        result[rule["id"]] = [
            target.symbol for target in stocks
            if scope == "personal"
            or (scope == "holdings" and target.qty > 0)
            or (scope == "focused" and target.focused)
            or (scope == "selected" and target.symbol in selected)
        ]
    return result


def version_of(rule: dict) -> str:
    encoded = json.dumps(
        [rule.get("intraday_revision"), rule["intraday"], sorted(set(rule["symbols"])), rule["cooldown_seconds"]],
        sort_keys=True, separators=(",", ":"),
    ).encode()
    return hashlib.sha256(encoded).hexdigest()[:12]


def format_reading(signal: dict) -> str:
    return f"{signal['value']:.2f} 倍" if signal["unit"] == "multiple" else f"{signal['value']:.2%}"


def preview(frame: pl.DataFrame, rule: dict, symbol: str, day) -> dict:
    cutoff = datetime.combine(day, metric.SESSIONS[-1][1])
    bars = metric.bars_by_symbol(frame, cutoff).get(symbol, {})
    series = metric._vwap_series(bars, cutoff) if rule["intraday"]["metric"] == "vwap_cross" else {}
    condition = metric.Condition()
    samples = []
    evaluated = 0
    version = version_of(rule)
    for stamp in sorted(bars):
        sample = metric.reading(bars, stamp, rule["intraday"], series)
        evaluated += sample is not None
        if condition.update(stamp, sample, rule):
            samples.append(metric.evidence(rule, symbol, stamp, sample, version))
    return {"date": day.isoformat(), "minutes": len(bars), "expected_minutes": 237, "evaluated": evaluated, "hits": len(samples), "samples": samples[:10]}


class MinuteMonitor:
    """Single-writer live state. A worker fetches one batched minute frame per active bucket."""

    def __init__(self) -> None:
        self._conditions: dict[tuple[str, str, str], metric.Condition] = {}
        self._latest: datetime | None = None
        self._day = None
        self._persisted: dict[tuple[str, str, str], datetime] = {}
        self.status: dict[str, dict] = {}

    def load_cooldowns(self, data_dir, now: datetime) -> None:
        if self._day == now.date():
            return
        self._day = now.date()
        self._persisted = {}
        for event in alert_store.list_recent(data_dir, source="intraday"):
            signal = event.get("monitor_signal") or {}
            try:
                stamp = metric.wall_time(datetime.fromisoformat(signal["signal_time"]))
                key = (event["rule_id"], signal["rule_version"], event["symbol"])
            except (ValueError, TypeError, KeyError):
                continue
            if stamp <= metric.wall_time(now):
                self._persisted.setdefault(key, stamp)

    def poll(self, repo, capabilities, rules: list[dict], now: datetime) -> list[dict]:
        from app.services import kline_sync, trading_day
        from app.services.minute_adjust import minute_basis_is_raw

        cutoff = metric.minute_bucket(now)
        if cutoff is None or cutoff == self._latest:
            return []
        self._latest = cutoff
        targets = eligible_targets(repo, rules)
        verdict = trading_day.is_trading_day(now)
        if verdict is not True:
            reason = "今日休市" if verdict is False else "交易日待确认"
            self.status = {rid: {"symbols": dict.fromkeys(symbols, reason), "last_checked": None} for rid, symbols in targets.items()}
            return []
        symbols = sorted({symbol for matched in targets.values() for symbol in matched})
        if not symbols:
            return self.evaluate(pl.DataFrame(), rules, targets, now)
        self.load_cooldowns(repo.store.data_dir, now)
        frame = pl.DataFrame()
        if minute_basis_is_raw(repo.store.data_dir):
            frame = repo.get_minute_for_backtest(symbols, [cutoff.date()])
        known = metric.bars_by_symbol(frame, cutoff)
        # Preserve scope priority even when only some members are covered by the local partition.
        held = personal_watch.holdings(repo.store.data_dir)
        missing = sorted((s for s in symbols if cutoff not in known.get(s, {})), key=lambda s: (s not in held, s))
        support = kline_sync.intraday_monitor_support(capabilities)
        capacity = int(support["max_symbols"])
        if missing and capacity:
            remote = kline_sync.fetch_intraday_monitor_batch(missing[:capacity], capabilities, now=now, raw_basis=True)
            if not remote.is_empty():
                frame = pl.concat([frame, remote], how="diagonal_relaxed") if not frame.is_empty() else remote
        unavailable = {
            symbol: "超出分钟行情额度" if capacity else "分钟行情能力不可用"
            for symbol in missing[capacity:] if symbol not in known
        }
        return self.evaluate(frame, rules, targets, now, unavailable)

    def evaluate(
        self, frame: pl.DataFrame, rules: list[dict], targets: dict[str, list[str]], now: datetime,
        unavailable: dict[str, str] | None = None,
    ) -> list[dict]:
        cutoff = metric.minute_bucket(now)
        if cutoff is None:
            return []
        rows = metric.bars_by_symbol(frame, cutoff)
        vwap_symbols = {
            symbol for rule in rules if rule["intraday"]["metric"] == "vwap_cross"
            for symbol in targets.get(rule["id"], ())
        }
        averages = {symbol: metric._vwap_series(rows.get(symbol, {}), cutoff) for symbol in vwap_symbols}
        next_conditions, status, events = {}, {}, []
        for rule in rules:
            rid = rule["id"]
            version = version_of(rule)
            symbols = targets.get(rid, ())
            results = {}
            checked_at = None
            for symbol in symbols:
                key = (rid, version, symbol)
                bars = rows.get(symbol, {})
                current = max(bars, default=None)
                state = self._conditions.get(key)
                if state is None:
                    first = metric.segment_start(cutoff)
                    state = metric.Condition(
                        needs_baseline=first is None or cutoff - first > metric.MINUTE,
                        last_alert=self._persisted.get(key),
                    )
                next_conditions[key] = state
                if current is None or current != cutoff or metric.wall_time(now) - current > metric.MAX_DELAY:
                    results[symbol] = (unavailable or {}).get(symbol, "行情延迟或缺失")
                    # Do not mark the cutoff as processed; the bar may become available next poll.
                    if state.stamp is not None and cutoff - state.stamp > metric.MINUTE:
                        state.needs_baseline = True
                    continue
                sample = metric.reading(bars, current, rule["intraday"], averages.get(symbol, {}))
                results[symbol] = "正在监控" if sample is not None else "预热或分钟数据不足"
                if sample is not None:
                    checked_at = current.replace(tzinfo=CN_TZ).isoformat()
                if state.update(current, sample, rule):
                    signal = metric.evidence(rule, symbol, current, sample, version)
                    self._persisted[key] = current
                    events.append({
                        "rule_id": rid, "rule_name": rule["name"], "symbol": symbol, "name": "",
                        "source": "intraday", "type": signal["metric"], "severity": rule["severity"],
                        "price": sample.price, "change_pct": None, "signals": [signal["metric"]],
                        "message": f"{signal['label']} · {format_reading(signal)}",
                        "monitor_signal": signal, "desktop_pet": rule["intraday"].get("desktop_pet", True),
                        "system_notify": rule["intraday"].get("system_notify", False),
                    })
            status[rid] = {"symbols": results, "last_checked": checked_at}
        self._conditions, self.status = next_conditions, status
        return events
