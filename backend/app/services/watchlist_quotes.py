"""Read current watchlist prices from the same caches as the workbench."""
from __future__ import annotations

import math

import polars as pl

from app.services import watchlist
from app.services.quote_freshness import QuoteFreshness

_FIELDS = {"symbol", "date", "raw_close", "close", "last_price", "change_pct", "quote_ts", "timestamp"}


def _finite(value: float | None) -> float | None:
    return value if value is not None and math.isfinite(value) else None


def _prices(frame: pl.DataFrame, symbols: list[str], *, raw_index: bool = False) -> dict[str, dict]:
    if frame.is_empty():
        return {}
    frame = frame.filter(pl.col("symbol").is_in(symbols)).select([c for c in frame.columns if c in _FIELDS])
    order = [column for column in ("date", "quote_ts", "timestamp") if column in frame.columns]
    if order:
        frame = frame.sort(order, nulls_last=False)
    prices = {}
    for row in frame.iter_rows(named=True):
        price = _finite(row.get("last_price") or row.get("close")) if raw_index else _finite(row.get("raw_close"))
        if price is None or price <= 0:
            continue
        ratio = _finite(row.get("change_pct"))
        if ratio is not None and raw_index:
            ratio /= 100  # The realtime index display cache uses percentage points.
        if ratio is not None and ratio <= -1:
            ratio = None
        prices[row["symbol"]] = {**row, "close": price, "change_pct": ratio}
    return prices


def read_watchlist_quotes(repo, quote_service, group_id: str | None, freshness: QuoteFreshness) -> dict:
    groups, selected, symbols = watchlist.read_quote_selection(group_id)
    return {"groups": groups, "group_id": selected, "quotes": read_symbol_quotes(repo, quote_service, symbols, freshness)}


def read_symbol_quotes(repo, quote_service, symbols: list[str], freshness: QuoteFreshness) -> list[dict]:
    """Get unadjusted quotes for an ordered pool, including symbols outside the watchlist."""
    if not symbols:
        return []

    indices = repo.get_index_symbol_set()
    etfs = repo.get_etf_symbol_set()
    by_asset: dict[str, list[str]] = {"stock": [], "etf": [], "index": []}
    for symbol in symbols:
        asset = "index" if symbol in indices else "etf" if symbol in etfs else "stock"
        by_asset[asset].append(symbol)

    names = repo.get_name_map(symbols)
    rows = {}
    for asset, selected_symbols in by_asset.items():
        if not selected_symbols:
            continue
        if asset == "stock":
            frame, _ = repo.get_enriched_latest(symbols=selected_symbols, refresh=False)
        else:
            frame, _ = repo.get_enriched_latest_asset(asset, refresh=False)
        prices = _prices(frame, selected_symbols)
        live_indices = _prices(quote_service.get_index_quotes(selected_symbols), selected_symbols, raw_index=True) \
            if asset == "index" and quote_service and callable(getattr(quote_service, "get_index_quotes", None)) else {}
        live_map = quote_service.get_live_quotes(selected_symbols, asset_type=asset) \
            if quote_service and callable(getattr(quote_service, "get_live_quotes", None)) else {}
        missing = [
            symbol for symbol in selected_symbols
            if symbol not in prices and symbol not in live_indices and symbol not in live_map
        ]
        if missing:
            prices.update(_prices(repo.get_prepared_daily(asset, missing), missing))
        for symbol in selected_symbols:
            row = prices.get(symbol, {})
            state = freshness.describe(row, historical=symbol in missing and bool(row))
            for live in (live_indices.get(symbol), live_map.get(symbol)):
                if live:
                    live_state = freshness.describe(live)
                    if not row or (live_state["data_date"] or "", live_state["quote_ts"] or 0) >= (
                        state["data_date"] or "", state["quote_ts"] or 0,
                    ):
                        row, state = live, live_state
            price, ratio = row.get("close"), row.get("change_pct")
            # Enriched change_amount can be in adjusted-price units. Convert the
            # comparable return to a price move on the original quote's scale.
            change_amount = _finite(price - price / (1 + ratio)) if price is not None and ratio is not None else None
            rows[symbol] = {
                "symbol": symbol, "name": names.get(symbol), "asset_type": asset,
                "price": price, "change_pct": ratio, "change_amount": change_amount,
                "quote_freshness": state,
            }
    return [rows[symbol] for symbol in symbols]
