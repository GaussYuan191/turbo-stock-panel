"""Minute-close metrics shared by live alerts and read-only preview."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from math import isclose, isfinite

import polars as pl

from app.desktop_pet_reactions import GARDEN_REACTION_SLOTS
from app.market_time import CN_TZ

METRICS = {
    "rapid_rise": "分时快速拉升",
    "rapid_fall": "分时快速下跌",
    "pullback": "冲高回落",
    "rebound": "探底回升",
    "vwap_cross": "分时均价穿越",
    "volume_ratio": "窗口放量",
}
SCOPES = {"personal", "holdings", "focused", "selected"}
MINUTE = timedelta(minutes=1)
MAX_DELAY = timedelta(seconds=120)
SESSIONS = ((time(9, 30), time(11, 30)), (time(13), time(14, 57)))


def wall_time(value: datetime) -> datetime:
    return value.astimezone(CN_TZ).replace(tzinfo=None) if value.tzinfo else value


def minute_bucket(stamp: datetime) -> datetime | None:
    """Last completed auction-free minute, including a short boundary grace period."""
    stamp = wall_time(stamp)
    for start, end in SESSIONS:
        boundary = datetime.combine(stamp.date(), end)
        if start <= stamp.time() and stamp <= boundary + MAX_DELAY:
            return min(stamp.replace(second=0, microsecond=0), boundary)
    return None


def segment_start(stamp: datetime) -> datetime | None:
    for start, end in SESSIONS:
        if start < stamp.time() <= end:
            return datetime.combine(stamp.date(), start)
    return None


def validate_config(rule: dict) -> None:
    config = rule.get("intraday")
    if rule.get("asset_type") != "stock" or rule.get("scope") != "personal" or not isinstance(config, dict):
        raise ValueError("分时指标仅支持个人盯盘中的 A 股")
    metric, scope = config.get("metric"), config.get("scope")
    if metric not in METRICS or scope not in SCOPES:
        raise ValueError("请选择分时指标和监控范围")
    if scope == "selected" and not rule.get("symbols"):
        raise ValueError("请从个人盯盘中选择标的")
    reaction = config.get("pet_reaction")
    if reaction is not None and (not isinstance(reaction, str) or reaction not in GARDEN_REACTION_SLOTS):
        raise ValueError("请选择有效的花园熊猫表情")
    for field, low, high in (("window_minutes", 1, 30), ("baseline_minutes", 5, 60), ("confirm_minutes", 1, 5)):
        value = config.get(field)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{field} 须为 {low}–{high} 的整数")
    if config.get("direction") not in ("up", "down"):
        raise ValueError("请选择上穿或下穿")
    for field in ("threshold", "min_amount"):
        value = config.get(field)
        if field == "min_amount" and value is None:
            continue
        if type(value) not in (float, int) or not isfinite(value) or value < 0:
            raise ValueError("阈值与最低成交额须为有效的非负数")
    if metric != "vwap_cross" and config["threshold"] <= 0:
        raise ValueError("此指标的阈值须大于 0")


@dataclass(frozen=True)
class Bar:
    price: float
    volume: float | None
    amount: float | None


def _number(value: float | None, *, positive: bool = False) -> float | None:
    return value if value is not None and isfinite(value) and (value > 0 if positive else value >= 0) else None


def bars_by_symbol(frame: pl.DataFrame, cutoff: datetime) -> dict[str, dict[datetime, Bar]]:
    if not {"symbol", "datetime", "close"} <= set(frame.columns):
        return {}
    rows = frame.select(
        "symbol", "datetime", "close",
        *[pl.col(k) if k in frame.columns else pl.lit(None).alias(k) for k in ("volume", "amount")],
    )
    out: dict[str, dict[datetime, Bar]] = {}
    for symbol, stamp, price, volume, amount in rows.iter_rows():
        if not isinstance(stamp, datetime) or not symbol:
            continue
        stamp = wall_time(stamp)
        if stamp.date() != cutoff.date() or stamp > cutoff or stamp.second or stamp.microsecond or not segment_start(stamp):
            continue
        price = _number(price, positive=True)
        if price is not None:
            out.setdefault(symbol, {})[stamp] = Bar(price, _number(volume), _number(amount))
    return out


def _window(bars: dict[datetime, Bar], end: datetime, count: int) -> list[tuple[datetime, Bar]]:
    start = segment_start(end)
    first = end - (count - 1) * MINUTE
    if start is None or first <= start:
        return []
    stamps = [first + offset * MINUTE for offset in range(count)]
    return [(stamp, bars[stamp]) for stamp in stamps] if all(stamp in bars for stamp in stamps) else []


def _vwap_series(bars: dict[datetime, Bar], end: datetime) -> dict[datetime, float]:
    # Only continuous executions are used. An unknown input invalidates all subsequent cumulative values.
    shares = amount = 0.0
    result = {}
    for start, boundary in SESSIONS:
        stamp = datetime.combine(end.date(), start) + MINUTE
        limit = min(datetime.combine(end.date(), boundary), end)
        while stamp <= limit:
            bar = bars.get(stamp)
            if bar is None or bar.amount is None or bar.volume is None:
                return result
            amount += bar.amount
            shares += bar.volume * 100  # Canonical minute volume is in lots.
            if shares > 0 and amount > 0:
                result[stamp] = amount / shares
            stamp += MINUTE
    return result


@dataclass(frozen=True)
class Reading:
    value: float
    matched: bool
    anchor_time: datetime
    anchor_price: float | None
    price: float
    amount: float | None
    crossed: bool = False
    on_side: bool = False
    baseline_amount: float | None = None


def reading(bars: dict[datetime, Bar], end: datetime, config: dict, vwap: dict[datetime, float]) -> Reading | None:
    metric, count = config["metric"], config["window_minutes"]
    window = _window(bars, end, count + (metric not in ("vwap_cross", "volume_ratio")))
    current = bars.get(end)
    if not window or current is None:
        return None
    amount_values = [bar.amount for _, bar in window[-count:]]
    amount = sum(amount_values) if all(value is not None for value in amount_values) else None
    minimum = config.get("min_amount")
    if minimum is not None and amount is None:
        return None
    liquid = minimum is None or amount >= minimum
    anchor_time, anchor = window[0]
    anchor_price = anchor.price
    baseline_amount = None
    crossed = on_side = False
    if metric == "volume_ratio":
        previous = _window(bars, end - count * MINUTE, config["baseline_minutes"])
        base = [bar.amount for _, bar in previous]
        if amount is None or not base or any(value is None for value in base) or sum(base) <= 0:
            return None
        anchor_time = previous[0][0]
        anchor_price = None
        baseline_amount = sum(base) / len(base)
        value = amount / (count * baseline_amount)
    elif current.volume is None or current.volume <= 0:
        return None
    elif metric == "vwap_cross":
        before, average = end - MINUTE, vwap.get(end)
        if before not in vwap or average is None or not _window(bars, end, 2):
            return None
        sign = 1 if config["direction"] == "up" else -1
        value = sign * (current.price / average - 1)
        on_side = value > 0 and not isclose(value, 0, abs_tol=1e-12)
        crossed = on_side and sign * (bars[before].price - vwap[before]) <= 1e-12
        anchor_time, anchor_price = end, average
    else:
        if metric in ("pullback", "rebound"):
            direction = 1 if metric == "pullback" else -1
            anchor_time, anchor = max(window[:-1], key=lambda row: (direction * row[1].price, row[0]))
            anchor_price = anchor.price
        direction = -1 if metric in ("rapid_fall", "pullback") else 1
        value = direction * (current.price / anchor_price - 1)
    threshold = config["threshold"]
    matched = liquid and (value >= threshold or isclose(value, threshold, abs_tol=1e-12))
    return Reading(value, matched, anchor_time, anchor_price, current.price, amount, crossed, on_side, baseline_amount)


@dataclass
class Condition:
    stamp: datetime | None = None
    count: int = 0
    active: bool = False
    crossing: bool = False
    needs_baseline: bool = False
    last_alert: datetime | None = None
    has_reading: bool = False

    def update(self, stamp: datetime, sample: Reading | None, rule: dict) -> bool:
        if self.stamp is not None and stamp <= self.stamp:
            return False
        if self.stamp is not None and (stamp - self.stamp != MINUTE or segment_start(stamp) != segment_start(self.stamp)):
            self.count, self.active, self.crossing = 0, False, False
            self.needs_baseline = segment_start(stamp) == segment_start(self.stamp)
        self.stamp = stamp
        if sample is None:
            # An ordinary opening warmup has no prior valid window. A data gap after one does.
            self.needs_baseline = self.needs_baseline or self.has_reading
            self.count, self.active, self.crossing = 0, False, False
            return False
        self.has_reading = True
        if self.needs_baseline:
            self.needs_baseline = False
            self.active = sample.matched if rule["intraday"]["metric"] != "vwap_cross" else False
            return False
        if rule["intraday"]["metric"] == "vwap_cross":
            self.crossing = sample.on_side and (sample.crossed or self.crossing)
            matched = self.crossing and sample.matched
        else:
            matched = sample.matched
        self.count = self.count + 1 if matched else 0
        if not matched:
            self.active = False
            return False
        if self.active or self.count < rule["intraday"]["confirm_minutes"]:
            return False
        self.active = True
        if rule["intraday"]["metric"] == "vwap_cross":
            self.crossing = False
        if self.last_alert is not None and (stamp - self.last_alert).total_seconds() < rule["cooldown_seconds"]:
            return False
        self.last_alert = stamp
        return True


def evidence(rule: dict, symbol: str, stamp: datetime, sample: Reading, version: str) -> dict:
    config = rule["intraday"]
    metric = config["metric"]
    direction = config["direction"] if metric == "vwap_cross" else {"rapid_fall": "down", "pullback": "down"}.get(metric, "up")
    start = stamp - config["window_minutes"] * MINUTE
    timestamp = stamp.replace(tzinfo=CN_TZ).isoformat()
    return {
        "schema_version": 1,
        "event_id": f"intraday:{rule['id']}:{version}:{symbol}:{timestamp}",
        "metric": metric, "label": METRICS[metric], "direction": direction,
        "rule_version": version, "signal_time": timestamp,
        "window_start": start.replace(tzinfo=CN_TZ).isoformat(),
        "anchor_time": sample.anchor_time.replace(tzinfo=CN_TZ).isoformat(), "anchor_price": sample.anchor_price,
        "price": sample.price, "amount": sample.amount,
        "baseline_amount": sample.baseline_amount,
        "unit": "multiple" if metric == "volume_ratio" else "ratio",
        "value": sample.value, "threshold": config["threshold"],
        "window_minutes": config["window_minutes"], "parameters": dict(config),
    }
