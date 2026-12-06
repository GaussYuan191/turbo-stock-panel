"""Daily floating PnL & daily change computation across portfolio accounts."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from math import isfinite

from app.market_time import cn_now
from app.services.daily_health import DailyIntegrityError
from app.services.quote_freshness import QuoteFreshness
from app.services.watchlist_quotes import read_symbol_quotes
from app.strategy.lots import DEFAULT_ACCOUNT, load_all

from .storage import read_portfolio_accounts

_PALETTE = ("blue", "emerald", "amber", "violet", "rose", "cyan")


def _positive(value) -> bool:
    return value is not None and isfinite(value) and value > 0


def _pick_price(row: dict) -> tuple[float | None, bool]:
    raw_close = row.get("raw_close")
    if _positive(raw_close):
        return float(raw_close), False
    close = row.get("close")
    if _positive(close):
        return float(close), True
    return None, False


def _load_price_history(
    repo,
    symbols: list[str],
    start: date,
    end: date,
) -> tuple[dict[str, dict[date, float]], bool]:
    if not symbols:
        return {}, False
    etf_set = repo.get_etf_symbol_set() if hasattr(repo, "get_etf_symbol_set") else set()
    stocks = [sym for sym in symbols if sym not in etf_set]
    etfs = [sym for sym in symbols if sym in etf_set]

    prices: dict[str, dict[date, float]] = {sym: {} for sym in symbols}
    used_fallback = False

    if stocks:
        frame = None
        try:
            frame = repo.get_daily_batch(stocks, start, end, columns=["symbol", "date", "raw_close", "close"])
        except DailyIntegrityError:
            frame = None
        if frame is not None and not frame.is_empty():
            for row in frame.iter_rows(named=True):
                sym = row.get("symbol")
                d = row.get("date")
                if not sym or not d or d > end:
                    continue
                price, fb = _pick_price(row)
                if price is not None:
                    prices.setdefault(sym, {})[d] = price
                    used_fallback = used_fallback or fb

    for sym in etfs:
        try:
            etf_df = repo.get_etf_daily(sym, start, end, columns=["date", "raw_close", "close"])
        except DailyIntegrityError:
            continue
        if etf_df is None or etf_df.is_empty():
            continue
        for row in etf_df.iter_rows(named=True):
            d = row.get("date")
            if not d or d > end:
                continue
            price, fb = _pick_price(row)
            if price is not None:
                prices.setdefault(sym, {})[d] = price
                used_fallback = used_fallback or fb

    return prices, used_fallback


def _merge_latest_quotes(
    repo,
    quote_service,
    freshness: QuoteFreshness | None,
    symbols: list[str],
    end: date,
    prices: dict[str, dict[date, float]],
) -> None:
    if not symbols or freshness is None:
        return
    try:
        quotes = read_symbol_quotes(repo, quote_service, symbols, freshness)
    except (DailyIntegrityError, OSError, RuntimeError, ValueError):
        return
    for quote in quotes:
        sym = quote.get("symbol")
        price = quote.get("price")
        data_date = (quote.get("quote_freshness") or {}).get("data_date")
        if not sym or not _positive(price) or not data_date:
            continue
        try:
            q_day = date.fromisoformat(data_date)
        except ValueError:
            continue
        if q_day > end:
            continue
        sym_map = prices.setdefault(sym, {})
        latest_local = max(sym_map) if sym_map else None
        if latest_local is None or q_day >= latest_local:
            sym_map[q_day] = float(price)


def _evaluate_lots_for_day(
    lots: list[dict],
    day: date,
    day_prices: dict[str, float],
    prev_prices: dict[str, float],
) -> dict:
    day_iso = day.isoformat()
    market_value = 0.0
    cost_value = 0.0
    daily_change_sum = 0.0
    has_daily_change = False
    active_count = 0
    valued_count = 0

    for lot in lots:
        buy_date = (lot.get("buy_date") or "").strip()
        if buy_date and buy_date > day_iso:
            continue
        active_count += 1
        sym = lot["symbol"]
        price = day_prices.get(sym)
        if price is None:
            continue
        qty = float(lot["qty"])
        cost_price = float(lot["cost_price"])
        market_value += price * qty
        cost_value += cost_price * qty
        valued_count += 1

        if buy_date and buy_date == day_iso:
            daily_change_sum += (price - cost_price) * qty
            has_daily_change = True
        else:
            prev = prev_prices.get(sym)
            if prev is not None:
                daily_change_sum += (price - prev) * qty
                has_daily_change = True

    if valued_count == 0:
        return {
            "date": day_iso,
            "market_value": None,
            "cost_value": None,
            "floating_pnl": None,
            "return_pct": None,
            "daily_pnl_change": None,
            "active_lots": active_count,
        }

    floating_pnl = market_value - cost_value
    return {
        "date": day_iso,
        "market_value": round(market_value, 2),
        "cost_value": round(cost_value, 2),
        "floating_pnl": round(floating_pnl, 2),
        "return_pct": round(floating_pnl / cost_value, 6) if cost_value > 0 else None,
        "daily_pnl_change": round(daily_change_sum, 2) if has_daily_change else None,
        "active_lots": active_count,
    }


def _merge_accounts_meta(configured: list[dict], lot_accounts: list[str]) -> list[dict]:
    by_name = {item["name"]: dict(item) for item in configured}
    names = list(dict.fromkeys([DEFAULT_ACCOUNT, *by_name.keys(), *lot_accounts]))
    result = []
    for idx, name in enumerate(names):
        meta = by_name.get(name) or {}
        result.append({
            "name": name,
            "note": meta.get("note", ""),
            "color": meta.get("color") or _PALETTE[idx % len(_PALETTE)],
        })
    result.sort(key=lambda item: (item["name"] != DEFAULT_ACCOUNT, item["name"]))
    return result


def build_portfolio_pnl_history(
    repo,
    quote_service=None,
    freshness: QuoteFreshness | None = None,
    *,
    days: int = 30,
    now: datetime | None = None,
) -> dict:
    current_now = now or cn_now()
    end = current_now.date()
    start = end - timedelta(days=max(days * 2 + 20, 60))

    raw_lots = load_all(repo.store.data_dir)
    configured = read_portfolio_accounts(repo.store.data_dir)

    valid_lots: list[dict] = []
    lot_accounts_seen: list[str] = []
    all_lot_count_by_acc: dict[str, int] = {}
    for lot in raw_lots:
        acc = (lot.get("account") or "").strip() or DEFAULT_ACCOUNT
        all_lot_count_by_acc[acc] = all_lot_count_by_acc.get(acc, 0) + 1
        lot_accounts_seen.append(acc)
        qty = lot.get("qty") or 0
        cost = lot.get("cost_price") or 0
        if qty > 0 and cost > 0:
            valid_lots.append({**lot, "account": acc})

    accounts_meta = _merge_accounts_meta(configured, lot_accounts_seen)
    symbols = list(dict.fromkeys(lot["symbol"] for lot in valid_lots))

    prices, used_fallback = _load_price_history(repo, symbols, start, end)
    _merge_latest_quotes(repo, quote_service, freshness, symbols, end, prices)

    all_dates = sorted({d for sym_map in prices.values() for d in sym_map})
    target_dates = all_dates[-days:] if all_dates else []
    anchor_date = all_dates[-days - 1] if len(all_dates) > days else None
    sweep_dates = [anchor_date, *target_dates] if anchor_date is not None else list(target_dates)

    running_prices: dict[str, float] = {}
    # Warm up running_prices strictly up to dates before sweep_dates[0] if any.
    if sweep_dates:
        first_sweep = sweep_dates[0]
        for sym, sym_map in prices.items():
            prior_days = [d for d in sym_map if d < first_sweep]
            if prior_days:
                running_prices[sym] = sym_map[max(prior_days)]

    lots_by_account: dict[str, list[dict]] = {meta["name"]: [] for meta in accounts_meta}
    for lot in valid_lots:
        lots_by_account.setdefault(lot["account"], []).append(lot)

    total_series: list[dict] = []
    account_series_map: dict[str, list[dict]] = {meta["name"]: [] for meta in accounts_meta}

    prev_prices: dict[str, float] = {}
    for idx, day in enumerate(sweep_dates):
        for sym in symbols:
            if day in prices.get(sym, {}):
                running_prices[sym] = prices[sym][day]

        is_anchor = anchor_date is not None and idx == 0
        if not is_anchor:
            total_series.append(_evaluate_lots_for_day(valid_lots, day, running_prices, prev_prices))
            for meta in accounts_meta:
                acc_name = meta["name"]
                account_series_map[acc_name].append(
                    _evaluate_lots_for_day(lots_by_account.get(acc_name, []), day, running_prices, prev_prices),
                )
        prev_prices = dict(running_prices)

    account_summaries = []
    for meta in accounts_meta:
        acc_name = meta["name"]
        acc_lots = lots_by_account.get(acc_name, [])
        series = account_series_map.get(acc_name, [])
        pnls = [pt["floating_pnl"] for pt in series if pt["floating_pnl"] is not None]
        latest_pt = next((pt for pt in reversed(series) if pt["floating_pnl"] is not None), None)
        account_summaries.append({
            "account": acc_name,
            "color": meta["color"],
            "note": meta["note"],
            "lot_count": all_lot_count_by_acc.get(acc_name, 0),
            "symbol_count": len({lot["symbol"] for lot in acc_lots}),
            "latest_pnl": latest_pt["floating_pnl"] if latest_pt else None,
            "latest_daily_change": latest_pt["daily_pnl_change"] if latest_pt else None,
            "latest_return_pct": latest_pt["return_pct"] if latest_pt else None,
            "latest_market_value": latest_pt["market_value"] if latest_pt else None,
            "latest_cost_value": latest_pt["cost_value"] if latest_pt else None,
            "max_pnl": max(pnls) if pnls else None,
            "min_pnl": min(pnls) if pnls else None,
            "series": series,
        })

    return {
        "as_of": target_dates[-1].isoformat() if target_dates else None,
        "days": days,
        "price_basis": "close_fallback" if used_fallback else "raw_close",
        "dates": [d.isoformat() for d in target_dates],
        "total": total_series,
        "accounts": account_summaries,
    }
