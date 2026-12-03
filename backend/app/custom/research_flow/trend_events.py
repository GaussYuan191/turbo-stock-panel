"""Reconstruct trend events from completed daily closes."""

from datetime import date
from math import isfinite

RULES = ("below_ma60", "above_high20", "down_5pct")


def _thresholds(bars: list[dict], index: int) -> tuple[float | None, float | None, float]:
    previous = bars[index - 1]
    average = previous.get("ma60")
    high = max(bar["close"] for bar in bars[index - 20:index]) if index >= 20 else None
    return average if average and isfinite(average) and average > 0 else None, high, previous["close"] * 0.95


def replay_events(symbol: str, bars: list[dict], market_date: date | None) -> list[dict]:
    if len(bars) < 2:
        return []
    latest = bars[-1]
    current = latest["close"] if latest["date"] == market_date else None
    active_runs = dict.fromkeys(RULES, False)
    events = []
    for index, bar in enumerate(bars[1:], start=1):
        price = bar["close"]
        previous = bars[index - 1]["close"]
        for rule, threshold in zip(RULES, _thresholds(bars, index), strict=True):
            if threshold is None:
                continue
            if rule == "below_ma60":
                triggered = previous >= threshold > price
            elif rule == "above_high20":
                triggered = price > threshold and not active_runs[rule]
                active_runs[rule] = price > threshold
            else:
                triggered = price <= threshold and not active_runs[rule]
                active_runs[rule] = price <= threshold
            if not triggered or index < len(bars) - 60:
                continue
            still_active = None
            if current is not None:
                if rule == "below_ma60":
                    latest_ma = latest.get("ma60")
                    if latest_ma is not None and isfinite(latest_ma) and latest_ma > 0:
                        still_active = current < latest_ma
                else:
                    still_active = current >= threshold if rule == "above_high20" else current <= threshold
            day = bar["date"].isoformat()
            events.append({
                "id": f"{symbol}:{day}:{rule}",
                "symbol": symbol,
                "date": day,
                "rule": rule,
                "trigger_price": price,
                "threshold": threshold,
                "change_since": current / price - 1 if current is not None else None,
                "state": "unknown" if still_active is None else "active" if still_active else "recovered",
                "comparison_date": latest["date"].isoformat() if current is not None else None,
            })
    return events
