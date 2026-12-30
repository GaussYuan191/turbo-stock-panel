"""Deterministic trade diagnosis engine aligned with local enriched market data.

All financial metrics are computed strictly by Python/Polars (never by LLMs).
Unit contracts (CONTRIBUTING.md §3.1):
- kline_daily_enriched.change_pct: decimal ratio (0.0366 == 3.66%) -> *100 for *_pct display.
- kline_daily_enriched.turnover_rate: already percentage (5.0 == 5%) -> keep as-is for *_pct display.
- Empty/missing samples return None (never disguised as 0).
"""
from __future__ import annotations

import logging
import math
from datetime import date, timedelta
from typing import Any

import polars as pl

from .schemas import OpenPositionLot, PairedTrade, SampleLevel

logger = logging.getLogger(__name__)

_ENRICHED_COLS = [
    "symbol",
    "date",
    "open",
    "high",
    "low",
    "close",
    "raw_high",
    "raw_low",
    "raw_close",
    "change_pct",
    "amplitude",
    "ma20",
    "vol_ratio_5d",
    "turnover_rate",
    "rsi_14",
    "consecutive_limit_ups",
]


def _finite(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _round_opt(val: float | None, digits: int = 2) -> float | None:
    if val is None or not math.isfinite(val):
        return None
    return round(val, digits)


def _mean(vals: list[float]) -> float | None:
    return round(sum(vals) / len(vals), 2) if vals else None


def _median(vals: list[float]) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return round(s[mid], 2)
    return round((s[mid - 1] + s[mid]) / 2.0, 2)


def _percentile(vals: list[float], p: float) -> float | None:
    """Linear-interpolated percentile where p is in [0, 1]."""
    if not vals:
        return None
    s = sorted(vals)
    if len(s) == 1:
        return round(s[0], 2)
    idx = (len(s) - 1) * p
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(s[lo], 2)
    frac = idx - lo
    return round(s[lo] * (1.0 - frac) + s[hi] * frac, 2)


def _sample_level(count: int) -> SampleLevel:
    if count < 10:
        return "small"
    if count < 30:
        return "medium"
    return "sufficient"


def _load_market_bars(
    repo: Any,
    symbols: list[str],
    start: date,
    end: date,
) -> pl.DataFrame:
    """Load enriched daily bars for target symbols from cache or persisted parquet."""
    if repo is None or not symbols:
        return pl.DataFrame()
    frames: list[pl.DataFrame] = []
    stock_syms: list[str] = []
    etf_syms: list[str] = []
    for sym in symbols:
        try:
            atype = repo.resolve_asset_type(sym)
        except Exception:  # noqa: BLE001
            atype = "stock"
        if atype == "etf":
            etf_syms.append(sym)
        else:
            stock_syms.append(sym)

    if stock_syms:
        df: pl.DataFrame | None = None
        try:
            df = repo.get_enriched_range(start, end, symbols=stock_syms, columns=_ENRICHED_COLS)
        except Exception:  # noqa: BLE001
            df = None
        if df is None or df.is_empty():
            try:
                raw_df = repo.get_persisted_enriched_range(
                    start, end, _ENRICHED_COLS, asset_type="stock"
                )
                if raw_df is not None and not raw_df.is_empty():
                    cols = [c for c in _ENRICHED_COLS if c in raw_df.columns]
                    df = raw_df.filter(pl.col("symbol").is_in(stock_syms)).select(cols)
            except Exception as exc:  # noqa: BLE001
                logger.warning("persisted enriched fallback failed: %s", exc)
                df = None
        if df is not None and not df.is_empty():
            frames.append(df)

    if etf_syms:
        try:
            etf_df = repo.get_persisted_enriched_range(
                start, end, ["symbol", "date", "high", "low", "close"], asset_type="etf"
            )
            if etf_df is not None and not etf_df.is_empty():
                frames.append(etf_df.filter(pl.col("symbol").is_in(etf_syms)))
        except Exception:  # noqa: BLE001
            pass

    if not frames:
        return pl.DataFrame()
    if len(frames) == 1:
        return frames[0].sort(["symbol", "date"])
    return pl.concat(frames, how="diagonal_relaxed").sort(["symbol", "date"])


def _load_regime_map(repo: Any) -> dict[str, str]:
    if repo is None:
        return {}
    try:
        from app.services import regime_builder

        df = regime_builder.load_regime_history(repo.store.data_dir)
        if df is None or df.is_empty() or "date" not in df.columns:
            return {}
        state_col = "state" if "state" in df.columns else ("regime_state" if "regime_state" in df.columns else None)
        if not state_col:
            return {}
        out: dict[str, str] = {}
        for row in df.select(["date", state_col]).to_dicts():
            d = row.get("date")
            s = row.get(state_col)
            if d is not None and s:
                out[str(d)[:10]] = str(s)
        return out
    except Exception:  # noqa: BLE001
        return {}


def _align_single_trade(
    trade: PairedTrade,
    sym_bars: list[dict[str, Any]],
    date_to_idx: dict[str, int],
    regime_map: dict[str, str],
) -> tuple[PairedTrade, bool]:
    """Align one PairedTrade against sorted symbol daily bars. Returns (trade, is_aligned)."""
    if not sym_bars or not trade.buy_date or not trade.sell_date:
        return trade, False

    buy_idx = date_to_idx.get(trade.buy_date)
    sell_idx = date_to_idx.get(trade.sell_date)

    if buy_idx is None:
        candidates = [i for i, b in enumerate(sym_bars) if b["date_str"] >= trade.buy_date]
        if candidates and sym_bars[candidates[0]]["date_str"] <= trade.sell_date:
            buy_idx = candidates[0]
    if sell_idx is None:
        candidates = [i for i, b in enumerate(sym_bars) if b["date_str"] <= trade.sell_date]
        if candidates and (buy_idx is None or candidates[-1] >= buy_idx):
            sell_idx = candidates[-1]

    if buy_idx is None:
        return trade, False

    buy_bar = sym_bars[buy_idx]
    updated = trade.model_copy(deep=True)

    # Buy-day enriched features (explicit unit conversion!)
    chg = _finite(buy_bar.get("change_pct"))
    updated.buy_change_pct = _round_opt(chg * 100.0 if chg is not None else None, 2)

    close_v = _finite(buy_bar.get("close"))
    ma20_v = _finite(buy_bar.get("ma20"))
    if close_v is not None and ma20_v is not None and ma20_v > 0:
        updated.buy_ma20_bias_pct = _round_opt((close_v / ma20_v - 1.0) * 100.0, 2)

    updated.buy_vol_ratio_5d = _round_opt(_finite(buy_bar.get("vol_ratio_5d")), 2)

    # NOTE: enriched.turnover_rate is ALREADY percentage (e.g. 5.0 means 5%)
    updated.buy_turnover_rate_pct = _round_opt(_finite(buy_bar.get("turnover_rate")), 2)
    updated.buy_rsi_14 = _round_opt(_finite(buy_bar.get("rsi_14")), 1)

    amp = _finite(buy_bar.get("amplitude"))
    updated.buy_amplitude_pct = _round_opt(amp * 100.0 if amp is not None else None, 2)

    clu = buy_bar.get("consecutive_limit_ups")
    updated.buy_consecutive_limit_ups = int(clu) if clu is not None and not isinstance(clu, bool) else None
    updated.buy_regime_state = regime_map.get(buy_bar["date_str"])

    if sell_idx is None or sell_idx < buy_idx:
        return updated, True

    updated.hold_trading_days = max(0, sell_idx - buy_idx)

    hold_bars = sym_bars[buy_idx : sell_idx + 1]
    buy_raw_close = _finite(buy_bar.get("raw_close"))
    has_raw = buy_raw_close is not None and all(
        _finite(b.get("raw_high")) is not None and _finite(b.get("raw_low")) is not None
        for b in hold_bars
    )
    anchor: float | None = None
    highs: list[float] = []
    lows: list[float] = []

    if has_raw and updated.buy_price and updated.buy_price > 0:
        if buy_raw_close and abs(updated.buy_price - buy_raw_close) / buy_raw_close > 0.15:
            updated.price_basis_warning = "买入价与当日未复权收盘价偏差超 15%，可能涉及除权/录入误差"
        anchor = updated.buy_price
        highs = [float(b["raw_high"]) for b in hold_bars]
        lows = [float(b["raw_low"]) for b in hold_bars]
    elif close_v is not None and close_v > 0:
        h_vals = [_finite(b.get("high")) for b in hold_bars]
        l_vals = [_finite(b.get("low")) for b in hold_bars]
        if all(x is not None for x in h_vals) and all(x is not None for x in l_vals):
            anchor = close_v
            highs = [float(x) for x in h_vals if x is not None]
            lows = [float(x) for x in l_vals if x is not None]

    if anchor and anchor > 0 and highs and lows:
        updated.mfe_pct = _round_opt((max(highs) / anchor - 1.0) * 100.0, 2)
        updated.mae_pct = _round_opt((min(lows) / anchor - 1.0) * 100.0, 2)

    sell_close = _finite(sym_bars[sell_idx].get("close"))
    if sell_close is not None and sell_close > 0:
        for offset, attr in ((3, "post_3d_return_pct"), (5, "post_5d_return_pct"), (10, "post_10d_return_pct")):
            tgt_idx = sell_idx + offset
            if tgt_idx < len(sym_bars):
                fwd_close = _finite(sym_bars[tgt_idx].get("close"))
                if fwd_close is not None:
                    setattr(updated, attr, _round_opt((fwd_close / sell_close - 1.0) * 100.0, 2))

    return updated, True


def _compare_feature(winners: list[PairedTrade], losers: list[PairedTrade], attr: str, label: str, unit: str) -> dict[str, Any]:
    w_vals = [float(v) for t in winners if (v := getattr(t, attr)) is not None]
    l_vals = [float(v) for t in losers if (v := getattr(t, attr)) is not None]
    return {
        "key": attr,
        "label": label,
        "unit": unit,
        "win_mean": _mean(w_vals),
        "win_median": _median(w_vals),
        "loss_mean": _mean(l_vals),
        "loss_median": _median(l_vals),
        "win_count": len(w_vals),
        "loss_count": len(l_vals),
    }


def diagnose_trades(
    repo: Any,
    paired_trades: list[PairedTrade],
    open_lots: list[OpenPositionLot] | None = None,
) -> dict[str, Any]:
    """Run deterministic market alignment and produce full TradeDiagnosisReport dict."""
    warnings: list[str] = []
    open_count = len(open_lots or [])

    if not paired_trades:
        return {
            "sample_level": "small",
            "summary": {
                "total_paired": 0,
                "open_lots_count": open_count,
                "win_count": 0,
                "loss_count": 0,
                "flat_count": 0,
                "win_rate_pct": None,
                "avg_win_pct": None,
                "avg_loss_pct": None,
                "payoff_ratio": None,
                "profit_factor": None,
                "expectancy_pct": None,
                "total_realized_pnl": None,
                "total_fees": None,
                "fee_ratio_pct": None,
                "avg_hold_trading_days": None,
                "avg_win_hold_days": None,
                "avg_loss_hold_days": None,
            },
            "win_vs_loss_features": [],
            "mfe_mae_stats": {},
            "post_exit_stats": {},
            "monthly_breakdown": [],
            "regime_breakdown": [],
            "top_wins": [],
            "top_losses": [],
            "coverage": {
                "aligned_count": 0,
                "total_count": 0,
                "missing_date_range": None,
                "missing_symbols_sample": [],
            },
            "warnings": ["暂无已配对的完整回合交易，诊断统计为空。"],
            "aligned_trades": [],
        }

    all_dates = [d for t in paired_trades for d in (t.buy_date, t.sell_date) if d]
    symbols = sorted({t.symbol for t in paired_trades if t.symbol})
    sym_bars_map: dict[str, list[dict[str, Any]]] = {}
    sym_date_idx: dict[str, dict[str, int]] = {}
    regime_map: dict[str, str] = {}

    if all_dates and symbols and repo is not None:
        try:
            min_d = date.fromisoformat(min(all_dates))
            max_d = date.fromisoformat(max(all_dates)) + timedelta(days=25)
            bars_df = _load_market_bars(repo, symbols, min_d, max_d)
            if not bars_df.is_empty():
                bars_df = bars_df.with_columns(pl.col("date").cast(pl.Utf8).str.slice(0, 10).alias("date_str"))
                for sym_key, sub in bars_df.partition_by("symbol", as_dict=True).items():
                    s_name = sym_key[0] if isinstance(sym_key, tuple) else str(sym_key)
                    rows = sub.sort("date_str").to_dicts()
                    sym_bars_map[s_name] = rows
                    sym_date_idx[s_name] = {r["date_str"]: i for i, r in enumerate(rows)}
            regime_map = _load_regime_map(repo)
        except Exception as exc:  # noqa: BLE001
            logger.warning("market alignment load failed: %s", exc)
            warnings.append("本地行情对齐时发生异常，已仅保留交割单基础统计。")

    aligned_trades: list[PairedTrade] = []
    aligned_count = 0
    missing_symbols: set[str] = set()
    missing_dates: list[str] = []

    for trade in paired_trades:
        bars = sym_bars_map.get(trade.symbol, [])
        didx = sym_date_idx.get(trade.symbol, {})
        aligned, ok = _align_single_trade(trade, bars, didx, regime_map)
        aligned_trades.append(aligned)
        if ok:
            aligned_count += 1
        else:
            if trade.symbol:
                missing_symbols.add(trade.symbol)
            if trade.buy_date:
                missing_dates.append(trade.buy_date)
            if trade.sell_date:
                missing_dates.append(trade.sell_date)

    pnl_yuan = [t.realized_pnl for t in aligned_trades if t.realized_pnl is not None]
    pnl_pct = [t.realized_pnl_pct for t in aligned_trades if t.realized_pnl_pct is not None]
    winners = [t for t in aligned_trades if t.realized_pnl_pct is not None and t.realized_pnl_pct > 0]
    losers = [t for t in aligned_trades if t.realized_pnl_pct is not None and t.realized_pnl_pct < 0]
    flats = [t for t in aligned_trades if t.realized_pnl_pct is not None and t.realized_pnl_pct == 0]

    total_paired = len(aligned_trades)
    win_rate = _round_opt(len(winners) / len(pnl_pct) * 100.0, 2) if pnl_pct else None
    avg_win_pct = _mean([t.realized_pnl_pct for t in winners if t.realized_pnl_pct is not None])
    avg_loss_pct = _mean([t.realized_pnl_pct for t in losers if t.realized_pnl_pct is not None])

    payoff_ratio: float | None = None
    if avg_win_pct is not None and avg_loss_pct is not None and abs(avg_loss_pct) > 0:
        payoff_ratio = round(avg_win_pct / abs(avg_loss_pct), 2)

    gross_profit = sum(p for p in pnl_yuan if p > 0)
    gross_loss = abs(sum(p for p in pnl_yuan if p < 0))
    profit_factor = round(gross_profit / gross_loss, 2) if gross_profit > 0 and gross_loss > 0 else None
    expectancy_pct = _mean(pnl_pct)
    total_realized_pnl = round(sum(pnl_yuan), 2) if pnl_yuan else None
    total_fees = round(sum(t.fees for t in aligned_trades), 2)
    fee_ratio_pct = round(total_fees / gross_profit * 100.0, 2) if gross_profit > 0 else None

    all_hold = [float(t.hold_trading_days) for t in aligned_trades if t.hold_trading_days is not None]
    win_hold = [float(t.hold_trading_days) for t in winners if t.hold_trading_days is not None]
    loss_hold = [float(t.hold_trading_days) for t in losers if t.hold_trading_days is not None]

    level = _sample_level(total_paired)
    if level == "small":
        warnings.append(f"当前仅 {total_paired} 笔已配对回合（小样本），统计波动较大；策略生成应以您的自述规则为主、交割单作辅助。")
    if missing_symbols:
        warnings.append(f"有 {total_paired - aligned_count}/{total_paired} 笔交易未能对齐本地行情，相关指标保留为空（—），未伪造为 0。")

    features = [
        _compare_feature(winners, losers, "buy_change_pct", "买入日涨跌幅", "%"),
        _compare_feature(winners, losers, "buy_ma20_bias_pct", "买入日MA20乖离率", "%"),
        _compare_feature(winners, losers, "buy_vol_ratio_5d", "买入日5日量比", "倍"),
        _compare_feature(winners, losers, "buy_turnover_rate_pct", "买入日换手率", "%"),
        _compare_feature(winners, losers, "buy_rsi_14", "买入日RSI(14)", ""),
        _compare_feature(winners, losers, "hold_trading_days", "持仓交易日", "日"),
    ]

    win_mae = [t.mae_pct for t in winners if t.mae_pct is not None]
    loss_mae = [t.mae_pct for t in losers if t.mae_pct is not None]
    win_mfe = [t.mfe_pct for t in winners if t.mfe_pct is not None]
    loss_mfe = [t.mfe_pct for t in losers if t.mfe_pct is not None]
    captures = [
        (t.realized_pnl_pct / t.mfe_pct * 100.0)
        for t in aligned_trades
        if t.mfe_pct is not None and t.mfe_pct > 0.5 and t.realized_pnl_pct is not None
    ]
    mfe_mae_stats = {
        "win_mae_avg_pct": _mean(win_mae),
        "win_mae_p20_pct": _percentile(win_mae, 0.2),
        "loss_mae_avg_pct": _mean(loss_mae),
        "win_mfe_avg_pct": _mean(win_mfe),
        "loss_mfe_avg_pct": _mean(loss_mfe),
        "avg_profit_capture_pct": _mean(captures),
        "sample_count": len(win_mae) + len(loss_mae),
    }

    post3 = [t.post_3d_return_pct for t in aligned_trades if t.post_3d_return_pct is not None]
    post5 = [t.post_5d_return_pct for t in aligned_trades if t.post_5d_return_pct is not None]
    post10 = [t.post_10d_return_pct for t in aligned_trades if t.post_10d_return_pct is not None]
    sold_too_early = sum(1 for r in post5 if r >= 5.0)
    dodged_drop = sum(1 for r in post5 if r <= -5.0)
    post_exit_stats = {
        "post_3d_avg_pct": _mean(post3),
        "post_5d_avg_pct": _mean(post5),
        "post_10d_avg_pct": _mean(post10),
        "sold_too_early_rate_pct": round(sold_too_early / len(post5) * 100.0, 2) if post5 else None,
        "dodged_drop_rate_pct": round(dodged_drop / len(post5) * 100.0, 2) if post5 else None,
        "sample_5d_count": len(post5),
    }

    monthly_map: dict[str, list[PairedTrade]] = {}
    for t in aligned_trades:
        key = (t.sell_date or t.buy_date or "未知")[:7]
        monthly_map.setdefault(key, []).append(t)
    monthly_breakdown = []
    for month in sorted(monthly_map.keys()):
        items = monthly_map[month]
        m_pct = [i.realized_pnl_pct for i in items if i.realized_pnl_pct is not None]
        m_wins = sum(1 for p in m_pct if p > 0)
        m_pnl = [i.realized_pnl for i in items if i.realized_pnl is not None]
        monthly_breakdown.append({
            "month": month,
            "count": len(items),
            "win_rate_pct": round(m_wins / len(m_pct) * 100.0, 2) if m_pct else None,
            "avg_return_pct": _mean(m_pct),
            "total_pnl": round(sum(m_pnl), 2) if m_pnl else None,
        })

    regime_groups: dict[str, list[PairedTrade]] = {}
    for t in aligned_trades:
        key = t.buy_regime_state or "未对齐/未知"
        regime_groups.setdefault(key, []).append(t)
    regime_breakdown = []
    for state, items in sorted(regime_groups.items(), key=lambda kv: -len(kv[1])):
        r_pct = [i.realized_pnl_pct for i in items if i.realized_pnl_pct is not None]
        r_wins = sum(1 for p in r_pct if p > 0)
        r_pnl = [i.realized_pnl for i in items if i.realized_pnl is not None]
        regime_breakdown.append({
            "regime": state,
            "count": len(items),
            "win_rate_pct": round(r_wins / len(r_pct) * 100.0, 2) if r_pct else None,
            "avg_return_pct": _mean(r_pct),
            "total_pnl": round(sum(r_pnl), 2) if r_pnl else None,
        })

    ranked = [t for t in aligned_trades if t.realized_pnl_pct is not None]
    ranked.sort(key=lambda t: t.realized_pnl_pct or 0.0, reverse=True)
    top_wins = [t.model_dump() for t in ranked[:5]]
    top_losses = [t.model_dump() for t in sorted(ranked, key=lambda t: t.realized_pnl_pct or 0.0)[:5]]

    missing_range = f"{min(missing_dates)} ~ {max(missing_dates)}" if missing_dates else None

    return {
        "sample_level": level,
        "summary": {
            "total_paired": total_paired,
            "open_lots_count": open_count,
            "win_count": len(winners),
            "loss_count": len(losers),
            "flat_count": len(flats),
            "win_rate_pct": win_rate,
            "avg_win_pct": avg_win_pct,
            "avg_loss_pct": avg_loss_pct,
            "payoff_ratio": payoff_ratio,
            "profit_factor": profit_factor,
            "expectancy_pct": expectancy_pct,
            "total_realized_pnl": total_realized_pnl,
            "total_fees": total_fees,
            "fee_ratio_pct": fee_ratio_pct,
            "avg_hold_trading_days": _mean(all_hold),
            "avg_win_hold_days": _mean(win_hold),
            "avg_loss_hold_days": _mean(loss_hold),
        },
        "win_vs_loss_features": features,
        "mfe_mae_stats": mfe_mae_stats,
        "post_exit_stats": post_exit_stats,
        "monthly_breakdown": monthly_breakdown,
        "regime_breakdown": regime_breakdown,
        "top_wins": top_wins,
        "top_losses": top_losses,
        "coverage": {
            "aligned_count": aligned_count,
            "total_count": total_paired,
            "missing_date_range": missing_range,
            "missing_symbols_sample": sorted(missing_symbols)[:10],
        },
        "warnings": warnings,
        "aligned_trades": [t.model_dump() for t in aligned_trades],
    }
