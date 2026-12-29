"""On-demand display quotes. They never enter strategy or settlement tables."""
from __future__ import annotations

import json
import math
import threading
from datetime import datetime, time

from app.data_providers import custom
from app.data_providers.base import ProviderRequestError
from app.market_time import CN_TZ, cn_now, in_continuous_session
from app.services import daily_bootstrap, preferences
from app.services.fs_utils import atomic_write_text


class PageQuotes:
    def __init__(self, data_dir) -> None:
        self._path = data_dir / "page_quotes.json"
        self._lock = threading.Lock()
        self._inflight: set[tuple[str, str]] = set()
        try:
            saved = json.loads(self._path.read_text(encoding="utf-8"))
            self._rows = {
                symbol: row for symbol, row in saved.items()
                if isinstance(row, dict) and _finite(row.get("timestamp")) and "date" in row and "last_price" in row
            } if isinstance(saved, dict) else {}
        except (OSError, ValueError):
            self._rows = {}

    def read(self, symbols: list[str], source: str) -> dict[str, dict]:
        with self._lock:
            return {
                symbol: row.copy() for symbol in symbols
                if isinstance(row := self._rows.get(symbol), dict) and row.get("source") == source
            }

    def prepare(self, state, asset: str, symbols: list[str], *, missing: set[str] | None = None) -> str:
        source = preferences.get_realtime_data_provider()
        if not symbols or not custom.provider_has_dataset(source, "realtime"):
            return "ready"
        qs = getattr(state, "quote_service", None)
        if (
            qs is not None
            and qs.realtime_mode() != "none"
            and bool(getattr(qs, "_running", False))
            and not (callable(getattr(qs, "is_paused", None)) and qs.is_paused())
        ):
            return "ready"
        now = cn_now()
        today = now.date()
        is_session = bool(daily_bootstrap.trading_sessions(today, today))
        active = is_session and in_continuous_session()
        stamp = int(now.timestamp() * 1000)
        min_stamp = stamp - 60_000 if active else 0
        if is_session and not active and now.time() >= time(11, 30):
            boundary = time(15) if now.time() >= time(15) else time(11, 30)
            # Providers can timestamp their last traded quote just before the bell.
            min_stamp = int(datetime.combine(today, boundary, CN_TZ).timestamp() * 1000) - 90_000
        cached = self.read(symbols, source)
        targets = [
            symbol for symbol in symbols
            if (active or symbol in (missing or ()))
            and (symbol not in cached or cached[symbol].get("timestamp", 0) < min_stamp)
        ][:100]
        if not targets:
            return "ready"

        def fetch() -> bool:
            keys = [(source, symbol) for symbol in targets]
            with self._lock:
                if any(key in self._inflight for key in keys):
                    return False
                self._inflight.update(keys)
            try:
                provider = custom.get_provider(source)
                get = getattr(provider, "get_realtime_symbols", None)
                get_indices = getattr(provider, "get_realtime_indices", None)
                if asset == "index" and callable(get_indices):
                    rows = get_indices(targets)
                elif callable(get):
                    rows = get(targets, asset_type=asset)
                else:
                    return True
                valid = {}
                for row in rows or ():
                    symbol = row.get("symbol")
                    quote_ts = _finite(row.get("timestamp"))
                    price = _finite(row.get("last_price"))
                    if symbol not in targets or not quote_ts or not price or price <= 0 or quote_ts > stamp + 60_000:
                        continue
                    valid[symbol] = {
                        "source": source, "timestamp": quote_ts, "last_price": price,
                        "date": datetime.fromtimestamp(quote_ts / 1000, CN_TZ).date().isoformat(),
                        "change_pct": _finite(row.get("change_pct")), "change_amount": _finite(row.get("change_amount")),
                    }
                if source != preferences.get_realtime_data_provider() or state.page_data_jobs.stopping.is_set():
                    return False
                if valid:
                    with self._lock:
                        newer = {
                            symbol: row for symbol, row in valid.items()
                            if self._rows.get(symbol, {}).get("timestamp", 0) < row["timestamp"]
                        }
                        if newer:
                            kept = dict(sorted(
                                {**self._rows, **newer}.items(), key=lambda entry: entry[1].get("timestamp", 0),
                            )[-1500:])
                            atomic_write_text(self._path, json.dumps(kept, ensure_ascii=False))
                            self._rows = kept
                return all(row["timestamp"] >= min_stamp for row in valid.values()) and len(valid) == len(targets)
            except ProviderRequestError:
                return False
            finally:
                with self._lock:
                    self._inflight.difference_update(keys)

        return state.page_data_jobs.request(("quotes", source, asset, tuple(targets)), fetch)


def _finite(value):
    return value if isinstance(value, (int, float)) and math.isfinite(value) else None


def is_newer(quote: dict, row_date, row_timestamp) -> bool:
    day = str(row_date or "")[:10]
    return quote["date"] > day or (quote["date"] == day and quote["timestamp"] > (row_timestamp or 0) > 0)
