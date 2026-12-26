"""内置量化盯盘计算引擎 — 聚合自选盯盘票、多维共振评分、策略命中与盘中微观信号。

遵循 CONTRIBUTING.md 口径约束:
- change_pct 统一为小数制 (0.032 表示 +3.20%)
- 价格与涨跌停判定使用未复权原始价口径
- 缺失分钟维度时显式标记 missing_dims 并按可用维度等比归一化，绝不伪装成 0 分
- 仅针对 personal_watch 小规模盯盘池计算，不阻塞 QuoteService 回调线程
"""
from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import polars as pl

from app.market_time import CN_TZ, cn_now, cn_today
from app.services import alert_store, kline_sync, personal_watch, trading_day
from app.services.quote_freshness import QuoteFreshness
from app.services.watchlist_quotes import read_symbol_quotes

logger = logging.getLogger(__name__)

QuantWatchScope = Literal["personal", "focused", "holdings"]
QuantAction = Literal["buy", "sell", "watch", "risk_warn"]
QuantVerdict = Literal["buy", "watch", "hold", "sell", "risk_warn", "insufficient"]

DEFAULT_QUANT_STRATEGIES: tuple[str, ...] = (
    "quant_watch_resonance",
    "active_limit_gene",
    "trend_breakout",
    "platform_consolidation_breakout",
    "volume_price_surge",
)

# 进程内短 TTL 快照缓存与桌宠播报冷却表
_CACHE_LOCK = threading.Lock()
_SNAPSHOT_CACHE: dict[tuple, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_S = 3.0
_PET_COOLDOWN_LOCK = threading.Lock()
_PET_SIGNAL_COOLDOWNS: dict[str, float] = {}
_PET_COOLDOWN_S = 600.0

_DIM_MAX = {
    "trend": 25.0,
    "volume_price": 25.0,
    "momentum": 20.0,
    "intraday": 15.0,
    "risk": 15.0,
}

_VERDICT_PRIORITY = {
    "risk_warn": 0,
    "sell": 1,
    "buy": 2,
    "watch": 3,
    "hold": 4,
    "insufficient": 5,
}


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2.0 / (period + 1.0)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _sma_last(values: list[float], period: int, offset: int = 0) -> float | None:
    end = len(values) - offset
    if end < period or period <= 0:
        return None
    window = values[end - period : end]
    return sum(window) / period


def _merge_realtime_daily_tail(
    daily_rows: list[dict[str, Any]],
    quote: dict[str, Any] | None,
    today: date,
) -> list[dict[str, Any]]:
    """当实时行情比本地最新一根日 K 更新时，仅在内存中追加当日临时尾行，绝不落盘。"""
    rows = list(daily_rows)
    if not quote:
        return rows
    live_price = _finite(quote.get("price"))
    if live_price is None or live_price <= 0:
        return rows
    freshness = quote.get("quote_freshness") or {}
    q_date_raw = freshness.get("data_date")
    if not q_date_raw:
        return rows
    try:
        q_date = date.fromisoformat(str(q_date_raw)[:10])
    except ValueError:
        return rows
    if q_date > today:
        return rows

    if rows:
        last = rows[-1]
        last_d = last.get("date")
        if isinstance(last_d, datetime):
            last_date = last_d.date()
        elif isinstance(last_d, date):
            last_date = last_d
        else:
            try:
                last_date = date.fromisoformat(str(last_d)[:10])
            except ValueError:
                last_date = None
        if last_date == q_date:
            updated = dict(last)
            updated["raw_close"] = live_price
            if _finite(quote.get("change_pct")) is not None:
                updated["change_pct"] = _finite(quote.get("change_pct"))
            prev_c = _finite(last.get("raw_close") or last.get("close"))
            last_adj_c = _finite(last.get("close"))
            if prev_c and prev_c > 0 and last_adj_c and last_adj_c > 0:
                updated["close"] = last_adj_c * (live_price / prev_c)
            updated["high"] = max(_finite(updated.get("high")) or updated["close"], updated["close"])
            updated["low"] = min(_finite(updated.get("low")) or updated["close"], updated["close"])
            rows[-1] = updated
            return rows
        if last_date is not None and q_date < last_date:
            return rows

    prev_close = _finite(rows[-1].get("close")) if rows else None
    chg = _finite(quote.get("change_pct"))
    est_open = (prev_close * (1.0 + chg) if (prev_close and chg is not None) else live_price)
    rows.append({
        "date": q_date,
        "open": est_open,
        "high": max(est_open, live_price),
        "low": min(est_open, live_price),
        "close": live_price,
        "raw_close": live_price,
        "volume": 0.0,
        "change_pct": chg,
        "consecutive_limit_ups": 0,
        "is_live_tail": True,
    })
    return rows


def _compute_intraday_metrics(
    minute_rows: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """从当日已排序 1 分钟线提取 VWAP、涨速、回落、量比和迷你分时序列。"""
    if not minute_rows:
        return None, [], []

    pts: list[dict[str, Any]] = []
    cum_pv = 0.0
    cum_v = 0.0
    for row in minute_rows:
        dt = row.get("datetime")
        price = _finite(row.get("close"))
        if price is None or price <= 0:
            continue
        vol = max(0.0, _finite(row.get("volume")) or 0.0)
        amt = _finite(row.get("amount"))
        if amt is not None and amt > 0 and vol > 0:
            cum_pv += amt
            cum_v += vol * 100.0 if (amt / (vol * price)) > 20.0 else vol
        else:
            high = _finite(row.get("high")) or price
            low = _finite(row.get("low")) or price
            typical = (high + low + price) / 3.0
            cum_pv += typical * vol
            cum_v += vol
        vwap = cum_pv / cum_v if cum_v > 0 else price
        label = dt.strftime("%H:%M") if isinstance(dt, datetime) else (str(dt)[11:16] if dt else "")
        pts.append({
            "time": label,
            "price": price,
            "vwap": vwap,
            "volume": vol,
            "amount": amt if (amt is not None and amt > 0) else (price * vol * 100.0),
        })

    if not pts:
        return None, [], []

    latest = pts[-1]
    prev = pts[-2] if len(pts) >= 2 else None
    vwap = latest["vwap"]
    price_vs_vwap = (latest["price"] - vwap) / vwap if vwap > 0 else None

    ret_5m = None
    if len(pts) >= 6 and pts[-6]["price"] > 0:
        ret_5m = latest["price"] / pts[-6]["price"] - 1.0

    pullback_10m = None
    if len(pts) >= 3:
        window = pts[max(0, len(pts) - 11) : -1]
        if window:
            hi = max(p["price"] for p in window)
            if hi > 0:
                pullback_10m = 1.0 - latest["price"] / hi

    vol_ratio_3_20 = None
    if len(pts) >= 23:
        recent_amt = sum(p["amount"] for p in pts[-3:])
        base_amt = sum(p["amount"] for p in pts[-23:-3]) / 20.0
        if base_amt > 0:
            vol_ratio_3_20 = recent_amt / (3.0 * base_amt)

    micro_signals: list[dict[str, Any]] = []
    ts_ms = int(time.time() * 1000)
    if prev and prev["vwap"] > 0 and vwap > 0:
        if prev["price"] <= prev["vwap"] and latest["price"] > vwap:
            micro_signals.append({
                "signal_id": "intraday_vwap_cross_up",
                "source": "intraday",
                "provider": "tsp.intraday",
                "action": "buy",
                "strength": 72,
                "timeframe": "1m",
                "title": "上穿分时均价",
                "reason": f"{latest['time']} 站上 VWAP {vwap:.2f}（现价 {latest['price']:.2f}）",
                "ts": ts_ms,
            })
        elif prev["price"] >= prev["vwap"] and latest["price"] < vwap:
            micro_signals.append({
                "signal_id": "intraday_vwap_cross_down",
                "source": "intraday",
                "provider": "tsp.intraday",
                "action": "sell",
                "strength": 72,
                "timeframe": "1m",
                "title": "下穿分时均价",
                "reason": f"{latest['time']} 跌破 VWAP {vwap:.2f}（现价 {latest['price']:.2f}）",
                "ts": ts_ms,
            })

    if ret_5m is not None and ret_5m >= 0.018:
        micro_signals.append({
            "signal_id": "intraday_rapid_rise",
            "source": "intraday",
            "provider": "tsp.intraday",
            "action": "buy",
            "strength": 78,
            "timeframe": "5m",
            "title": "5分钟快拉",
            "reason": f"5 分钟上涨 {ret_5m * 100:.2f}%",
            "ts": ts_ms,
        })
    elif ret_5m is not None and ret_5m <= -0.018:
        micro_signals.append({
            "signal_id": "intraday_rapid_fall",
            "source": "intraday",
            "provider": "tsp.intraday",
            "action": "risk_warn",
            "strength": 82,
            "timeframe": "5m",
            "title": "5分钟快跌",
            "reason": f"5 分钟下跌 {abs(ret_5m) * 100:.2f}%",
            "ts": ts_ms,
        })

    if pullback_10m is not None and pullback_10m >= 0.02:
        micro_signals.append({
            "signal_id": "intraday_pullback",
            "source": "intraday",
            "provider": "tsp.intraday",
            "action": "sell",
            "strength": 74,
            "timeframe": "10m",
            "title": "冲高回落",
            "reason": f"距近 10 分钟高点回落 {pullback_10m * 100:.2f}%",
            "ts": ts_ms,
        })

    if vol_ratio_3_20 is not None and vol_ratio_3_20 >= 2.0:
        micro_signals.append({
            "signal_id": "intraday_vol_surge",
            "source": "intraday",
            "provider": "tsp.intraday",
            "action": "watch",
            "strength": 66,
            "timeframe": "3m",
            "title": "盘中放量",
            "reason": f"近 3 分钟量额为前 20 分钟均值的 {vol_ratio_3_20:.2f} 倍",
            "ts": ts_ms,
        })

    # 采样最多 48 个点供前端迷你分时图渲染
    step = max(1, math.ceil(len(pts) / 48))
    sparkline = [
        {"time": pts[i]["time"], "price": round(pts[i]["price"], 4), "vwap": round(pts[i]["vwap"], 4)}
        for i in range(0, len(pts), step)
    ]
    if sparkline[-1]["time"] != pts[-1]["time"]:
        sparkline.append({
            "time": pts[-1]["time"],
            "price": round(pts[-1]["price"], 4),
            "vwap": round(pts[-1]["vwap"], 4),
        })

    metrics = {
        "vwap": round(vwap, 4),
        "price_vs_vwap_pct": round(price_vs_vwap, 5) if price_vs_vwap is not None else None,
        "ret_5m": round(ret_5m, 5) if ret_5m is not None else None,
        "pullback_10m": round(pullback_10m, 5) if pullback_10m is not None else None,
        "vol_ratio_3_20": round(vol_ratio_3_20, 3) if vol_ratio_3_20 is not None else None,
        "bar_count": len(pts),
        "latest_time": latest["time"],
    }
    return metrics, micro_signals, sparkline


def evaluate_symbol_history(
    *,
    symbol: str,
    name: str | None,
    asset_type: str,
    watch_roles: list[str],
    qty: float,
    avg_cost: float | None,
    daily_rows: list[dict[str, Any]],
    minute_rows: list[dict[str, Any]] | None = None,
    quote: dict[str, Any] | None = None,
    strategy_hits: list[dict[str, Any]] | None = None,
    recent_alerts: list[dict[str, Any]] | None = None,
    today: date | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """对单只盯盘标的执行严格因果的多维度量化共振评估。"""
    ref_today = today or cn_today()
    ts_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    rows = _merge_realtime_daily_tail(daily_rows, quote, ref_today)

    q_price = _finite((quote or {}).get("price"))
    q_chg = _finite((quote or {}).get("change_pct"))
    q_freshness = (quote or {}).get("quote_freshness") or {
        "state": "missing",
        "message": "暂无行情",
        "checked_at": ts_ms,
        "data_date": None,
        "quote_ts": None,
    }

    intraday_metrics, intraday_signals, sparkline = _compute_intraday_metrics(minute_rows or [])
    minute_status = "ok" if intraday_metrics is not None else "unavailable"

    pnl_pct = None
    if qty > 0 and avg_cost is not None and avg_cost > 0 and q_price is not None and q_price > 0:
        pnl_pct = (q_price - avg_cost) / avg_cost

    # 日 K 不足 20 根时显式返回 insufficient，绝不伪造 0 分
    if len(rows) < 20:
        missing_dims = ["trend", "volume_price", "momentum", "risk"]
        if minute_status != "ok":
            missing_dims.append("intraday")
        return {
            "symbol": symbol,
            "name": name or symbol,
            "asset_type": asset_type,
            "watch_roles": watch_roles,
            "qty": qty,
            "avg_cost": avg_cost,
            "pnl_pct": round(pnl_pct, 5) if pnl_pct is not None else None,
            "price": q_price,
            "change_pct": q_chg,
            "quote_freshness": q_freshness,
            "score": None,
            "score_breakdown": {},
            "missing_dims": missing_dims,
            "minute_status": minute_status,
            "verdict": "insufficient",
            "primary_signal": {
                "signal_id": "data_insufficient",
                "source": "builtin_quant",
                "provider": "tsp.quant_watch",
                "action": "watch",
                "strength": 0,
                "timeframe": "1d",
                "title": "日K样本不足",
                "reason": f"当前仅 {len(rows)} 根日K（需 ≥20 根），暂不评分",
                "ts": ts_ms,
            },
            "signals": list(intraday_signals),
            "strategy_hits": list(strategy_hits or []),
            "references": {
                "ma20": None,
                "ma60": None,
                "prior_high_10d": None,
                "stop_loss_ref": round(avg_cost * 0.90, 4) if (avg_cost and avg_cost > 0) else None,
                "take_profit_ref": round(avg_cost * 1.25, 4) if (avg_cost and avg_cost > 0) else None,
                "vwap": intraday_metrics["vwap"] if intraday_metrics else None,
                "bias20_pct": None,
                "vol_ratio_5d": None,
                "box_amp_pct": None,
                "limit_up_count_60d": 0,
            },
            "sparkline": sparkline,
        }

    closes = [_finite(r.get("close")) or 0.0 for r in rows]
    opens = [_finite(r.get("open")) or closes[i] for i, r in enumerate(rows)]
    highs = [_finite(r.get("high")) or closes[i] for i, r in enumerate(rows)]
    lows = [_finite(r.get("low")) or closes[i] for i, r in enumerate(rows)]
    vols = [max(0.0, _finite(r.get("volume")) or 0.0) for r in rows]
    raw_closes = [_finite(r.get("raw_close")) or closes[i] for i, r in enumerate(rows)]

    last_close = closes[-1]
    last_open = opens[-1]
    last_high = highs[-1]
    last_raw = raw_closes[-1]
    scale_to_raw = (last_raw / last_close) if (last_close > 0 and last_raw > 0) else 1.0
    display_price = q_price if (q_price is not None and q_price > 0) else last_raw

    # 当日涨跌幅 (小数制)
    last_chg = _finite(rows[-1].get("change_pct"))
    if last_chg is None and len(closes) >= 2 and closes[-2] > 0:
        last_chg = last_close / closes[-2] - 1.0
    if q_chg is None:
        q_chg = last_chg

    ma5 = _sma_last(closes, 5)
    ma20 = _sma_last(closes, 20)
    ma20_prev3 = _sma_last(closes, 20, offset=3)
    ma60 = _sma_last(closes, 60)
    ma20_up = (ma20 is not None and ma20_prev3 is not None and ma20 >= ma20_prev3)
    bias20 = ((last_close - ma20) / ma20) if (ma20 and ma20 > 0) else None

    # 量比 (若尾行是临时实时占位且 volume==0，则退回倒数第二根已完成日线)
    vol_idx = -1 if vols[-1] > 0 or len(vols) < 2 else -2
    vol_end = len(vols) if vol_idx == -1 else len(vols) - 1
    vr5 = None
    if vol_end >= 6:
        base_vol = sum(vols[vol_end - 6 : vol_end - 1]) / 5.0
        if base_vol > 0:
            vr5 = vols[vol_end - 1] / base_vol
    pre_vr5 = _finite(rows[vol_idx].get("vol_ratio_5d"))
    if pre_vr5 is not None and pre_vr5 > 0:
        vr5 = pre_vr5

    # 近 10 日箱体 (不含当日)
    prior_hi_10 = max(highs[-11:-1]) if len(highs) >= 11 else max(highs[:-1])
    prior_lo_10 = min(lows[-11:-1]) if len(lows) >= 11 else min(lows[:-1])
    box_amp = ((prior_hi_10 - prior_lo_10) / last_close) if last_close > 0 else None

    # 近 60 日涨停基因计数
    lu_window = rows[-60:]
    lu60 = sum(1 for r in lu_window if (_finite(r.get("consecutive_limit_ups")) or 0.0) >= 1.0)
    pre_lu60 = _finite(rows[-1].get("limit_up_count_60d"))
    if pre_lu60 is not None:
        lu60 = max(lu60, int(pre_lu60))

    # MACD (12, 26, 9)
    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    dif_series = [ema12[i] - ema26[i] for i in range(len(closes))]
    dea_series = _ema(dif_series, 9)
    dif = dif_series[-1]
    dea = dea_series[-1]
    hist = (dif - dea) * 2.0
    prev_dif = dif_series[-2] if len(dif_series) >= 2 else dif
    prev_dea = dea_series[-2] if len(dea_series) >= 2 else dea
    macd_golden = prev_dif <= prev_dea and dif > dea
    macd_dead = prev_dif >= prev_dea and dif < dea

    signals: list[dict[str, Any]] = []

    # ── 与 builtin/quant_watch_resonance.py 完全同口径的因果信号 ──
    box_breakout = (
        box_amp is not None and box_amp <= 0.10
        and last_close > prior_hi_10
        and ma20 is not None and last_close > ma20
        and ma60 is not None and ma20 > ma60
        and ma20_up
        and vr5 is not None and vr5 >= 1.5
        and last_chg is not None and 0.005 <= last_chg <= 0.055
        and bias20 is not None and bias20 <= 0.10
    )
    active_pullback = (
        lu60 >= 3
        and ma20 is not None and last_close > ma20
        and vr5 is not None and vr5 <= 1.15
        and last_chg is not None and -0.03 <= last_chg <= 0.06
    )
    body = abs(last_close - last_open)
    upper_shadow = last_high - max(last_close, last_open)
    blowoff = (
        bias20 is not None and bias20 >= 0.18
        and vr5 is not None and vr5 >= 2.2
        and (last_close < last_open or upper_shadow > body * 1.5)
    )
    ma20_break = ma20 is not None and ma20 > 0 and last_close < ma20 * 0.96

    if box_breakout:
        signals.append({
            "signal_id": "signal_qw_box_breakout",
            "source": "builtin_quant",
            "provider": "quant_watch_resonance",
            "action": "buy",
            "strength": 88,
            "timeframe": "1d",
            "title": "量化平台放量突破",
            "reason": (
                f"10日箱体振幅 {box_amp * 100:.1f}% 收敛后放量突破前高 {prior_hi_10 * scale_to_raw:.2f}，"
                f"量比 {vr5:.2f}x，乖离 {(bias20 or 0) * 100:.1f}%"
            ),
            "ts": ts_ms,
        })
    if active_pullback:
        signals.append({
            "signal_id": "signal_qw_active_pullback",
            "source": "builtin_quant",
            "provider": "quant_watch_resonance",
            "action": "buy",
            "strength": 82,
            "timeframe": "1d",
            "title": "量化活跃缩量回踩",
            "reason": (
                f"近60日涨停 {lu60} 次，守住 MA20 ({ma20 * scale_to_raw:.2f})，"
                f"缩量休整量比 {vr5:.2f}x"
            ),
            "ts": ts_ms,
        })
    if blowoff:
        signals.append({
            "signal_id": "signal_qw_blowoff",
            "source": "builtin_quant",
            "provider": "quant_watch_resonance",
            "action": "risk_warn",
            "strength": 92,
            "timeframe": "1d",
            "title": "高位放量派发预警",
            "reason": f"MA20 乖离高达 {bias20 * 100:.1f}% 且量比 {vr5:.2f}x 伴随长上影/阴线",
            "ts": ts_ms,
        })
    if ma20_break:
        signals.append({
            "signal_id": "signal_qw_ma20_break",
            "source": "builtin_quant",
            "provider": "quant_watch_resonance",
            "action": "sell",
            "strength": 86,
            "timeframe": "1d",
            "title": "跌破MA20止损离场",
            "reason": f"现价低于 MA20 ({ma20 * scale_to_raw:.2f}) 的 96% 防线",
            "ts": ts_ms,
        })

    if macd_golden:
        signals.append({
            "signal_id": "macd_golden_cross",
            "source": "builtin_quant",
            "provider": "tsp.momentum",
            "action": "buy",
            "strength": 68 if dif >= 0 else 60,
            "timeframe": "1d",
            "title": "MACD 金叉",
            "reason": f"DIF {dif:.3f} 上穿 DEA {dea:.3f}",
            "ts": ts_ms,
        })
    elif macd_dead:
        signals.append({
            "signal_id": "macd_dead_cross",
            "source": "builtin_quant",
            "provider": "tsp.momentum",
            "action": "sell",
            "strength": 66,
            "timeframe": "1d",
            "title": "MACD 死叉",
            "reason": f"DIF {dif:.3f} 下穿 DEA {dea:.3f}",
            "ts": ts_ms,
        })

    # 策略命中叠加
    hits = list(strategy_hits or [])
    for hit in hits:
        ann = _finite((hit.get("validation_summary") or {}).get("annual_return_pct"))
        sh = _finite((hit.get("validation_summary") or {}).get("sharpe"))
        hit_day = str(hit.get("as_of") or "")[:10]
        detail = (
            f"策略「{hit.get('name') or hit.get('strategy_id')}」日线入选（数据日 {hit_day}）"
            if hit_day else f"策略「{hit.get('name') or hit.get('strategy_id')}」日线入选（数据日未知）"
        )
        if ann is not None:
            detail += f"（历史回测年化 {ann:.1f}% / 夏普 {sh:.2f}）" if sh is not None else f"（年化 {ann:.1f}%）"
        signals.append({
            "signal_id": f"strategy_hit:{hit.get('strategy_id')}",
            "source": "strategy",
            "provider": str(hit.get("strategy_id") or "strategy"),
            "action": "buy" if hit.get("strategy_id") in ("quant_watch_resonance", "active_limit_gene") else "watch",
            "strength": 76 if hit.get("strategy_id") == "quant_watch_resonance" else 70,
            "timeframe": "1d",
            "title": f"策略命中 · {hit.get('name') or hit.get('strategy_id')}",
            "reason": detail,
            "ts": ts_ms,
        })

    # 盘中微观信号
    signals.extend(intraday_signals)

    # 持仓风控叠加
    stop_loss_ref = None
    take_profit_ref = None
    if qty > 0 and avg_cost and avg_cost > 0:
        stop_loss_ref = avg_cost * 0.90
        take_profit_ref = avg_cost * 1.25
        if pnl_pct is not None and pnl_pct <= -0.08:
            signals.append({
                "signal_id": "holding_stop_loss_warn",
                "source": "builtin_quant",
                "provider": "tsp.risk",
                "action": "risk_warn",
                "strength": 95,
                "timeframe": "1d",
                "title": "持仓逼近止损线",
                "reason": f"浮亏 {pnl_pct * 100:.2f}%（成本 {avg_cost:.2f}，-10% 止损位 {stop_loss_ref:.2f}）",
                "ts": ts_ms,
            })
        elif pnl_pct is not None and pnl_pct >= 0.20:
            signals.append({
                "signal_id": "holding_take_profit_watch",
                "source": "builtin_quant",
                "provider": "tsp.risk",
                "action": "watch",
                "strength": 70,
                "timeframe": "1d",
                "title": "持仓接近止盈目标",
                "reason": f"浮盈 {pnl_pct * 100:.2f}%（+25% 参考止盈位 {take_profit_ref:.2f}）",
                "ts": ts_ms,
            })
    elif ma20 is not None and ma20 > 0:
        stop_loss_ref = ma20 * scale_to_raw * 0.96
        take_profit_ref = display_price * 1.20 if display_price else None

    # 合并最近站内告警（最多保留 2 条最新）
    for ev in (recent_alerts or [])[:2]:
        ev_source = str(ev.get("source") or "alert")
        if ev_source == "quant":
            continue
        signals.append({
            "signal_id": f"alert:{ev.get('rule_id') or ev_source}:{ev.get('ts')}",
            "source": ev_source,
            "provider": str(ev.get("rule_name") or ev_source),
            "action": "risk_warn" if ev.get("severity") == "critical" else "watch",
            "strength": 72 if ev.get("severity") == "critical" else 58,
            "timeframe": "1m" if ev_source == "intraday" else "1d",
            "title": str(ev.get("rule_name") or "监控提醒"),
            "reason": str(ev.get("message") or ""),
            "ts": int(ev.get("ts") or ts_ms),
        })

    # ── 5 维量化共振评分 (0..100，缺失维度按可用权重等比归一化) ──
    trend_score = 0.0
    if ma20 is not None and last_close > ma20:
        trend_score += 9.0
    if ma20_up:
        trend_score += 6.0
    if ma60 is not None and ma20 is not None and ma20 > ma60:
        trend_score += 6.0
    if ma5 is not None and ma20 is not None and ma5 > ma20:
        trend_score += 4.0
    if ma60 is None:
        trend_score = min(25.0, trend_score * (25.0 / 19.0))

    vp_score = 8.0
    if box_breakout:
        vp_score = 25.0
    elif active_pullback:
        vp_score = 22.0
    elif box_amp is not None and box_amp <= 0.12 and last_close >= prior_hi_10 * 0.97:
        vp_score = 18.0
    elif ma20 is not None and last_close > ma20 and vr5 is not None and vr5 <= 1.25:
        vp_score = 16.0
    elif ma20_break:
        vp_score = 3.0
    elif vr5 is not None and vr5 >= 2.0 and (last_chg or 0.0) < -0.02:
        vp_score = 4.0

    mom_score = 6.0
    if dif > dea:
        mom_score += 6.0
    if hist > 0:
        mom_score += 3.0
    if lu60 >= 3:
        mom_score += 5.0
    elif lu60 >= 1:
        mom_score += 2.5
    mom_score = min(20.0, mom_score)

    risk_score = 15.0
    if bias20 is not None:
        if bias20 >= 0.18:
            risk_score = 3.0
        elif bias20 >= 0.12:
            risk_score = 7.0
        elif bias20 < -0.06:
            risk_score = 6.0
        elif -0.01 <= bias20 <= 0.08:
            risk_score = 15.0
        else:
            risk_score = 11.0
    if blowoff:
        risk_score = min(risk_score, 2.0)
    if pnl_pct is not None and pnl_pct <= -0.08:
        risk_score = min(risk_score, 3.0)

    breakdown: dict[str, float] = {
        "trend": round(trend_score, 1),
        "volume_price": round(vp_score, 1),
        "momentum": round(mom_score, 1),
        "risk": round(risk_score, 1),
    }
    missing_dims: list[str] = []

    if intraday_metrics is not None:
        id_score = 7.5
        p_vs_v = intraday_metrics.get("price_vs_vwap_pct")
        if p_vs_v is not None:
            if p_vs_v > 0.002:
                id_score += 4.5
            elif p_vs_v < -0.005:
                id_score -= 4.0
        if (intraday_metrics.get("ret_5m") or 0.0) >= 0.01:
            id_score += 3.0
        elif (intraday_metrics.get("ret_5m") or 0.0) <= -0.01:
            id_score -= 3.5
        if (intraday_metrics.get("pullback_10m") or 0.0) >= 0.02:
            id_score -= 3.0
        breakdown["intraday"] = round(max(0.0, min(15.0, id_score)), 1)
        avail_max = sum(_DIM_MAX.values())
    else:
        missing_dims.append("intraday")
        avail_max = sum(v for k, v in _DIM_MAX.items() if k != "intraday")

    raw_sum = sum(breakdown.values())
    score = round(max(0.0, min(100.0, raw_sum / avail_max * 100.0)))

    # 策略共振微加分（上限 100）
    if hits:
        score = min(100, score + min(8, len(hits) * 4))

    signals.sort(key=lambda s: int(s.get("strength") or 0), reverse=True)
    has_risk = any(s["action"] == "risk_warn" for s in signals)
    has_sell = any(s["action"] == "sell" for s in signals)
    has_buy = any(s["action"] == "buy" and int(s.get("strength") or 0) >= 75 for s in signals)

    if has_risk:
        verdict: QuantVerdict = "risk_warn"
    elif has_sell and (ma20_break or score < 55):
        verdict = "sell"
    elif has_buy or score >= 74:
        verdict = "buy"
    elif score >= 58 or any(s["action"] == "watch" for s in signals):
        verdict = "watch"
    elif qty > 0:
        verdict = "hold"
    else:
        verdict = "watch"

    primary_signal = signals[0] if signals else {
        "signal_id": "state_neutral",
        "source": "builtin_quant",
        "provider": "tsp.quant_watch",
        "action": "watch",
        "strength": score,
        "timeframe": "1d",
        "title": "常态跟踪" if qty == 0 else "持仓观察",
        "reason": f"量化共振分 {score}，暂无极端突破或风险信号",
        "ts": ts_ms,
    }

    return {
        "symbol": symbol,
        "name": name or symbol,
        "asset_type": asset_type,
        "watch_roles": watch_roles,
        "qty": qty,
        "avg_cost": round(avg_cost, 4) if avg_cost is not None else None,
        "pnl_pct": round(pnl_pct, 5) if pnl_pct is not None else None,
        "price": display_price,
        "change_pct": round(q_chg, 5) if q_chg is not None else None,
        "quote_freshness": q_freshness,
        "score": score,
        "score_breakdown": breakdown,
        "missing_dims": missing_dims,
        "minute_status": minute_status,
        "verdict": verdict,
        "primary_signal": primary_signal,
        "signals": signals,
        "strategy_hits": hits,
        "references": {
            "ma20": round(ma20 * scale_to_raw, 4) if ma20 is not None else None,
            "ma60": round(ma60 * scale_to_raw, 4) if ma60 is not None else None,
            "prior_high_10d": round(prior_hi_10 * scale_to_raw, 4) if prior_hi_10 is not None else None,
            "stop_loss_ref": round(stop_loss_ref, 4) if stop_loss_ref is not None else None,
            "take_profit_ref": round(take_profit_ref, 4) if take_profit_ref is not None else None,
            "vwap": intraday_metrics["vwap"] if intraday_metrics else None,
            "bias20_pct": round(bias20, 5) if bias20 is not None else None,
            "vol_ratio_5d": round(vr5, 3) if vr5 is not None else None,
            "box_amp_pct": round(box_amp, 5) if box_amp is not None else None,
            "limit_up_count_60d": lu60,
        },
        "sparkline": sparkline,
    }


def _load_strategy_catalog(strategy_engine) -> list[dict[str, Any]]:
    if strategy_engine is None:
        return []
    out: list[dict[str, Any]] = []
    for meta in strategy_engine.list_strategies():
        if "1d" not in (meta.get("timeframes") or ["1d"]):
            continue
        vs = meta.get("validation_summary") or {}
        sid = str(meta.get("id") or "")
        out.append({
            "id": sid,
            "name": str(meta.get("name") or sid),
            "source": str(meta.get("source") or "builtin"),
            "description": str(meta.get("description") or ""),
            "tags": list(meta.get("tags") or []),
            "is_default": sid in DEFAULT_QUANT_STRATEGIES,
            "validation_summary": {
                "annual_return_pct": vs.get("annual_return_pct"),
                "total_return_pct": vs.get("total_return_pct"),
                "max_drawdown_pct": vs.get("max_drawdown_pct"),
                "sharpe": vs.get("sharpe"),
                "win_rate_pct": vs.get("win_rate_pct"),
                "n_trades": vs.get("n_trades"),
                "period": vs.get("period"),
                "oos_annual_return_pct": vs.get("oos_annual_return_pct"),
            } if vs else None,
        })

    def _sort_key(item: dict[str, Any]):
        is_def = item["id"] in DEFAULT_QUANT_STRATEGIES
        def_idx = DEFAULT_QUANT_STRATEGIES.index(item["id"]) if is_def else 999
        ann = _finite((item.get("validation_summary") or {}).get("annual_return_pct"))
        return (0 if is_def else 1, def_idx, -(ann if ann is not None else -999.0), item["id"])

    out.sort(key=_sort_key)
    return out


def _load_holding_costs(data_dir: Path) -> dict[str, tuple[float, float]]:
    """返回 {symbol: (total_qty, weighted_avg_cost)}。"""
    try:
        from app.strategy import lots
        all_lots = lots.load_all(data_dir)
    except Exception:  # noqa: BLE001
        return {}
    acc: dict[str, list[float]] = {}
    for lot in all_lots:
        sym = str(lot.get("symbol") or "")
        qty = _finite(lot.get("qty"))
        cost = _finite(lot.get("cost"))
        if not sym or qty is None or qty <= 0:
            continue
        bucket = acc.setdefault(sym, [0.0, 0.0])
        bucket[0] += qty
        if cost is not None and cost > 0:
            bucket[1] += qty * cost
    return {
        sym: (q, (c / q if c > 0 else 0.0))
        for sym, (q, c) in acc.items()
    }


def _collect_daily_rows_batch(repo, symbols: list[str], lookback_days: int = 160) -> dict[str, list[dict[str, Any]]]:
    if not symbols:
        return {}
    today = cn_today()
    cutoff = today - timedelta(days=lookback_days)
    placeholders = ", ".join("?" for _ in symbols)
    # kline_enriched is a narrow persisted schema: change_pct is a runtime
    # indicator, not a stored column. Derive it from consecutive adjusted
    # closes exactly as the daily indicator pipeline does (decimal ratio).
    # The first observed close has no predecessor within this warmup window.
    sql = f"""
        SELECT symbol, date, open, high, low, close, raw_close, volume,
               CASE WHEN isfinite(close) AND close > 0
                         AND isfinite(prior_close) AND prior_close > 0
                    THEN close / prior_close - 1 END AS change_pct,
               consecutive_limit_ups
        FROM (
            SELECT symbol, date, open, high, low, close, raw_close, volume,
                   consecutive_limit_ups,
                   LAG(close) OVER (PARTITION BY symbol ORDER BY date) AS prior_close
            FROM kline_enriched
            WHERE symbol IN ({placeholders}) AND date >= ? AND date <= ?
        ) observed
        ORDER BY symbol, date ASC
    """
    params = [*symbols, cutoff, today]
    try:
        tuples = repo.execute_all(sql, params)
    except Exception as exc:  # noqa: BLE001
        logger.debug("quant_watch batch daily query failed: %s", exc)
        return {}
    cols = (
        "symbol", "date", "open", "high", "low", "close", "raw_close",
        "volume", "change_pct", "consecutive_limit_ups",
    )
    by_sym: dict[str, list[dict[str, Any]]] = {}
    for row in tuples:
        rec = dict(zip(cols, row, strict=True))
        by_sym.setdefault(rec["symbol"], []).append(rec)
    return by_sym


def _collect_minute_rows_batch(
    repo,
    capabilities,
    symbols: list[str],
    today: date,
) -> tuple[dict[str, list[dict[str, Any]]], bool, str]:
    """批量读取当日分钟数据。无可用数据源或本地分区为空时显式降级。"""
    if not symbols:
        return {}, False, "当前无盯盘标的"
    support = kline_sync.intraday_monitor_support(capabilities)
    capable = bool(support.get("available") or support.get("max_symbols", 0) > 0)
    by_sym: dict[str, list[dict[str, Any]]] = {}
    try:
        frame = repo.get_minute_for_backtest(symbols, [today])
    except Exception as exc:  # noqa: BLE001
        logger.debug("quant_watch minute load failed: %s", exc)
        frame = pl.DataFrame()
    if frame is not None and not frame.is_empty():
        sort_cols = [c for c in ("symbol", "datetime") if c in frame.columns]
        if sort_cols:
            frame = frame.sort(sort_cols)
        for rec in frame.iter_rows(named=True):
            sym = rec.get("symbol")
            if sym:
                by_sym.setdefault(str(sym), []).append(rec)
        return by_sym, True, f"已载入 {len(by_sym)}/{len(symbols)} 只标的当日分钟线"
    if capable:
        return {}, True, "分钟能力已就绪，等待当日分钟线落盘"
    return {}, False, "当前数据源未提供分钟线能力，已自动切换为日线共振模式"


def _watch_breadth_ma20(repo, day: date) -> tuple[int, int]:
    """Count above-MA20 names in a dated, independently observed stock slice.

    MA20 is a runtime indicator, not normally a stored Parquet column. Read
    the already-computed market cache without warming it and match its actual
    close/volume to the bounded persisted stock partition. The stored read
    follows the repository's generation/health guards. Never scan/recompute an
    entire market history or use a future session to repair a cold cache.
    """
    if repo is None:
        return 0, 0
    try:
        page, snapshot_day = repo.get_enriched_latest_asset("stock", refresh=False)
        columns = ["symbol", "date", "close", "ma20", "volume"]
        if snapshot_day != day or page is None or not set(columns).issubset(page.columns) or page.is_empty():
            return 0, 0
        persisted = repo.get_persisted_enriched_range(
            # Canonical schema inserts null for a legacy missing quote_ts.
            day, day, ["symbol", "date", "close", "volume", "quote_ts"], asset_type="stock"
        )
        if persisted is None or not {"symbol", "date", "close", "volume"}.issubset(persisted.columns):
            return 0, 0
        for frame in (page, persisted):
            # Ambiguous duplicate rows must not artificially create enough samples.
            if frame["symbol"].null_count() or frame["symbol"].n_unique() != frame.height:
                return 0, 0
            if frame["date"].null_count() or frame.filter(pl.col("date") != day).height:
                return 0, 0
        # Explicitly timestamped intraday bars cannot confirm a daily signal,
        # even if they linger in the cache/partition after the close. Official
        # vendor daily bars without an intraday quote timestamp remain eligible.
        close_ts = int(datetime(day.year, day.month, day.day, 15, tzinfo=CN_TZ).timestamp() * 1000)
        next_day_ts = int((datetime(day.year, day.month, day.day, tzinfo=CN_TZ) + timedelta(days=1)).timestamp() * 1000)

        def completed_quotes(frame: pl.DataFrame) -> pl.DataFrame:
            if "quote_ts" not in frame.columns:
                return frame
            ts = pl.col("quote_ts").cast(pl.Float64, strict=False)
            # Only actual null means no intraday timestamp. A non-null bad
            # string, out-of-date quote, or partial session is not unknown-ok.
            return frame.filter(pl.col("quote_ts").is_null() | (
                ts.is_finite() & (ts >= close_ts) & (ts < next_day_ts)
            ))

        # A partition may have been revised while the in-memory cache still
        # has identical OHLC/volume. Contradictory timestamps on either side
        # make the row ineligible, not a completed market-wide observation.
        page, persisted = completed_quotes(page), completed_quotes(persisted)
        raw = persisted.select("symbol", pl.col("close").cast(pl.Float64, strict=False).alias("saved_close"),
                              pl.col("volume").cast(pl.Float64, strict=False).alias("saved_volume"))
        valid = page.select(columns).with_columns([
            pl.col(col).cast(pl.Float64, strict=False) for col in ("close", "ma20", "volume")
        ]).join(raw, on="symbol", how="inner").filter(
            pl.all_horizontal([
                pl.col(col).is_finite() & (pl.col(col) > 0.0)
                for col in ("close", "ma20", "volume", "saved_close", "saved_volume")
            ])
            & ((pl.col("close") - pl.col("saved_close")).abs() <= pl.col("saved_close") * 1e-6)
            & ((pl.col("volume") - pl.col("saved_volume")).abs() <= pl.col("saved_volume") * 1e-6)
        )
        return valid.filter(pl.col("close") > pl.col("ma20")).height, valid.height
    except Exception:  # noqa: BLE001 — missing/stale/malformed data must not bypass the gate
        logger.debug("quant_watch market-wide breadth unavailable", exc_info=True)
        return 0, 0


def _collect_strategy_hits(
    monitor_engine,
    strategy_engine,
    selected_ids: list[str],
    target_symbols: set[str],
    daily_by_sym: dict[str, list[dict[str, Any]]] | None = None,
    as_of: str | None = None,
    *,
    repo=None,
    completed_through: date | None = None,
    evaluation_notes: list[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Prefer monitor results; inline daily signals use a separate completed market reference."""
    hits_by_sym: dict[str, list[dict[str, Any]]] = {}
    if not target_symbols:
        return hits_by_sym
    latest: dict[str, Any] = {}
    if monitor_engine is not None:
        try:
            latest = monitor_engine.latest_strategy_results() or {}
        except Exception:  # noqa: BLE001
            latest = {}
    sdef_by_id: dict[str, Any] = {}
    if strategy_engine is not None:
        for sid in selected_ids:
            try:
                sdef_by_id[sid] = strategy_engine.get(sid)
            except Exception:  # noqa: BLE001
                continue

    missing_ids: list[str] = []
    for sid in selected_ids:
        entry = latest.get(sid)
        if not isinstance(entry, dict):
            missing_ids.append(sid)
            continue
        rows = entry.get("rows") or []
        meta = getattr(sdef_by_id.get(sid), "meta", None) or {}
        for row in rows:
            sym = row.get("symbol")
            if sym not in target_symbols:
                continue
            hits_by_sym.setdefault(sym, []).append({
                "strategy_id": sid,
                "name": meta.get("name") or sid,
                "score": _finite(row.get("score")),
                "as_of": entry.get("as_of"),
                "validation_summary": meta.get("validation_summary"),
            })

    # 对尚未进入监控引擎缓存的 matrix_native 策略，使用内存中盯盘池日线切片即时评估（≤50 只，毫秒级）
    if missing_ids and daily_by_sym and strategy_engine is not None and len(target_symbols) <= 50:
        cutoff = completed_through
        if as_of is not None:
            requested_day = date.fromisoformat(as_of[:10])
            cutoff = min(cutoff, requested_day) if cutoff is not None else requested_day
        panel_rows: list[dict[str, Any]] = []
        for sym in sorted(target_symbols):
            for rec in daily_by_sym.get(sym, []):
                try:
                    rec_day = date.fromisoformat(str(rec.get("date"))[:10])
                except ValueError:
                    continue
                if cutoff is None or rec_day <= cutoff:
                    panel_rows.append(rec)
        if not panel_rows and evaluation_notes is not None:
            evaluation_notes.append("没有可用的已结束日线；策略未即时确认")
        if panel_rows:
            try:
                from app.backtest.matrix import build_market_data_matrix

                frame = pl.DataFrame(panel_rows)
                field_cols = {
                    c for c in ("open", "high", "low", "close", "volume", "amount", "raw_close", "change_pct", "consecutive_limit_ups")
                    if c in frame.columns
                }
                matrix = build_market_data_matrix(frame, field_columns=field_cols)
                if matrix.shape[0] < 20 and evaluation_notes is not None:
                    evaluation_notes.append("日线历史不足20根；策略未即时确认")
                if matrix.shape[0] >= 20 and matrix.shape[1] >= 1:
                    last_t = matrix.shape[0] - 1
                    signal_date = matrix.timestamp_labels[last_t][:10]
                    # A 30-name personal pool can be just as biased as a one-name
                    # pool. The explicit empty reference blocks market-dependent
                    # formulas until the separate stock snapshot is verified.
                    breadth_reference = None
                    for sid in missing_ids:
                        sdef = sdef_by_id.get(sid)
                        if (
                            sdef is None
                            or getattr(sdef, "execution_backend", None) != "matrix_native"
                            or getattr(sdef, "matrix_strategy", None) is None
                        ):
                            continue
                        try:
                            params = strategy_engine.resolve_params(sdef)
                            needs_breadth = bool(params.get("use_market_regime")) and "market_breadth_min" in params
                            if needs_breadth and breadth_reference is None:
                                above, valid = _watch_breadth_ma20(repo, date.fromisoformat(signal_date))
                                breadth_reference = (signal_date, above, valid)
                                if evaluation_notes is not None:
                                    evaluation_notes.append(
                                        f"{signal_date} 本地股票日线宽度 {above}/{valid}（独立于盯盘池）"
                                        if valid >= 20
                                        else f"{signal_date} 市场宽度数据不足：有效股票 {valid}/至少20；依赖宽度的策略未即时确认"
                                    )
                            # Never infer market breadth from personal targets. For
                            # other formulas preserve the existing local signal path.
                            inline = replace(matrix, watch_market_breadth_ma20=(
                                breadth_reference if breadth_reference is not None else (signal_date, 0, 0)
                            ))
                            sig = sdef.matrix_strategy.compute_signals(inline, params)
                            meta = getattr(sdef, "meta", None) or {}
                            for s_idx, sym in enumerate(matrix.symbols):
                                if sym not in target_symbols:
                                    continue
                                if sig.entry[last_t, s_idx] == 1:
                                    sc = None
                                    if sig.score is not None:
                                        sc = _finite(sig.score[last_t, s_idx])
                                    hits_by_sym.setdefault(sym, []).append({
                                        "strategy_id": sid,
                                        "name": meta.get("name") or sid,
                                        "score": sc,
                                        "as_of": signal_date,
                                        "validation_summary": meta.get("validation_summary"),
                                    })
                        except Exception:  # noqa: BLE001 - 单策略缺字段/评估异常隔离跳过
                            continue
            except Exception:  # noqa: BLE001 - 矩阵构建失败时优雅降级
                logger.debug("quant_watch inline matrix eval skipped", exc_info=True)
    return hits_by_sym


def _maybe_broadcast_pet_signals(
    quote_service,
    items: list[dict[str, Any]],
    now_s: float,
) -> int:
    if quote_service is None:
        return 0
    alerts: list[dict[str, Any]] = []
    with _PET_COOLDOWN_LOCK:
        expired = [k for k, exp in _PET_SIGNAL_COOLDOWNS.items() if exp <= now_s]
        for k in expired:
            _PET_SIGNAL_COOLDOWNS.pop(k, None)
        for item in items:
            sig = item.get("primary_signal") or {}
            action = sig.get("action")
            strength = int(sig.get("strength") or 0)
            if action not in ("buy", "sell", "risk_warn") or strength < 72:
                continue
            key = f"{item['symbol']}:{sig.get('signal_id')}"
            if key in _PET_SIGNAL_COOLDOWNS:
                continue
            _PET_SIGNAL_COOLDOWNS[key] = now_s + _PET_COOLDOWN_S
            alerts.append({
                "ts": int(now_s * 1000),
                "source": "quant",
                "type": action,
                "symbol": item["symbol"],
                "name": item["name"],
                "message": sig.get("reason") or sig.get("title") or "",
                "title": sig.get("title") or "量化信号",
                "strength": strength,
                "price": item.get("price"),
                "change_pct": item.get("change_pct"),
                "held": bool((item.get("qty") or 0) > 0),
                "severity": "critical" if action == "risk_warn" else ("warn" if action == "sell" else "info"),
                "signals": [sig.get("signal_id")] if sig.get("signal_id") else [],
            })
    if alerts:
        try:
            quote_service.push_alerts(alerts)
        except Exception:  # noqa: BLE001
            logger.debug("quant_watch pet broadcast failed", exc_info=True)
    return len(alerts)


def build_snapshot(
    state,
    *,
    scope: QuantWatchScope = "personal",
    strategies: list[str] | None = None,
    notify_pet: bool = False,
    freshness: QuoteFreshness | None = None,
) -> dict[str, Any]:
    """构建量化盯盘完整快照。"""
    repo = getattr(state, "repo", None)
    if repo is None:
        return {
            "scope": scope,
            "selected_strategies": list(DEFAULT_QUANT_STRATEGIES),
            "strategy_catalog": [],
            "summary": {
                "total": 0,
                "holdings_count": 0,
                "focused_count": 0,
                "buy_count": 0,
                "watch_count": 0,
                "risk_count": 0,
                "avg_score": None,
            },
            "items": [],
            "signals": [],
            "minute_capable": False,
            "minute_note": "仓库尚未初始化",
            "as_of": cn_now().isoformat(),
            "is_trading_hours": False,
        }

    data_dir = repo.store.data_dir
    strategy_engine = getattr(state, "strategy_engine", None)
    monitor_engine = getattr(state, "monitor_engine", None)
    quote_service = getattr(state, "quote_service", None)
    capabilities = getattr(state, "capabilities", None)

    catalog = _load_strategy_catalog(strategy_engine)
    known_ids = {item["id"] for item in catalog}
    if strategies:
        selected = [sid for sid in dict.fromkeys(strategies) if sid in known_ids] or [
            sid for sid in DEFAULT_QUANT_STRATEGIES if not known_ids or sid in known_ids
        ]
    else:
        selected = [sid for sid in DEFAULT_QUANT_STRATEGIES if not known_ids or sid in known_ids]

    last_fetch = getattr(quote_service, "last_fetch_ms", None) if quote_service else None
    cache_key = (
        str(data_dir),
        scope,
        personal_watch.revision(data_dir),
        tuple(selected),
        int(last_fetch or 0),
    )
    now_mono = time.monotonic()
    if not notify_pet:
        with _CACHE_LOCK:
            hit = _SNAPSHOT_CACHE.get(cache_key)
            if hit is not None and now_mono - hit[0] < _CACHE_TTL_S:
                return hit[1]

    pw = personal_watch.read(data_dir)
    if scope == "focused":
        targets = [t for t in pw.targets if t.focused]
    elif scope == "holdings":
        targets = [t for t in pw.targets if t.qty > 0]
    else:
        targets = list(pw.targets)

    symbols = [t.symbol for t in targets]
    target_set = set(symbols)
    today = cn_today()
    now_dt = cn_now()
    now_ms = int(time.time() * 1000)

    is_td = trading_day.is_trading_day(now_dt)
    hhmm = now_dt.strftime("%H:%M")
    is_trading_hours = bool(is_td is True and (("09:15" <= hhmm <= "11:30") or ("13:00" <= hhmm <= "15:05")))

    names = repo.get_name_map(symbols) if symbols else {}
    quotes_list = (
        read_symbol_quotes(repo, quote_service, symbols, freshness)
        if symbols and freshness is not None
        else []
    )
    quote_by_sym = {q["symbol"]: q for q in quotes_list}
    daily_by_sym = _collect_daily_rows_batch(repo, symbols)
    minute_by_sym, minute_capable, minute_note = _collect_minute_rows_batch(repo, capabilities, symbols, today)
    # Live intraday OHLC is not a completed daily bar. Inline daily
    # confirmation before 15:05 must use an earlier completed session.
    strategy_notes: list[str] = []
    completed_through = today if hhmm >= "15:05" else today - timedelta(days=1)
    strategy_hits_by_sym = _collect_strategy_hits(
        monitor_engine,
        strategy_engine,
        selected,
        target_set,
        daily_by_sym=daily_by_sym,
        as_of=today.isoformat(),
        repo=repo,
        completed_through=completed_through,
        evaluation_notes=strategy_notes,
    )
    holding_costs = _load_holding_costs(data_dir)

    recent_alerts_by_sym: dict[str, list[dict[str, Any]]] = {}
    if symbols:
        try:
            for ev in alert_store.list_recent(data_dir, days=2, limit=200):
                sym = ev.get("symbol")
                if sym in target_set:
                    recent_alerts_by_sym.setdefault(sym, []).append(ev)
        except Exception:  # noqa: BLE001
            pass

    items: list[dict[str, Any]] = []
    all_signals: list[dict[str, Any]] = []
    for t in targets:
        roles = []
        if t.qty > 0:
            roles.append("holdings")
        if t.focused:
            roles.append("focused")
        lot_info = holding_costs.get(t.symbol)
        avg_cost = lot_info[1] if lot_info and lot_info[1] > 0 else None
        asset_type = repo.resolve_asset_type(t.symbol)
        item = evaluate_symbol_history(
            symbol=t.symbol,
            name=names.get(t.symbol),
            asset_type=asset_type,
            watch_roles=roles,
            qty=t.qty,
            avg_cost=avg_cost,
            daily_rows=daily_by_sym.get(t.symbol, []),
            minute_rows=minute_by_sym.get(t.symbol, []),
            quote=quote_by_sym.get(t.symbol),
            strategy_hits=strategy_hits_by_sym.get(t.symbol, []),
            recent_alerts=recent_alerts_by_sym.get(t.symbol, []),
            today=today,
            now_ms=now_ms,
        )
        items.append(item)
        for sig in item["signals"][:5]:
            all_signals.append({
                **sig,
                "symbol": item["symbol"],
                "name": item["name"],
                "price": item["price"],
                "change_pct": item["change_pct"],
                "held": bool(t.qty > 0),
            })

    items.sort(key=lambda x: (
        _VERDICT_PRIORITY.get(x["verdict"], 9),
        0 if (x.get("qty") or 0) > 0 else 1,
        -(x["score"] if x["score"] is not None else -1),
        x["symbol"],
    ))
    all_signals.sort(key=lambda s: (int(s.get("ts") or 0), int(s.get("strength") or 0)), reverse=True)

    scores = [x["score"] for x in items if x["score"] is not None]
    summary = {
        "total": len(items),
        "holdings_count": sum(1 for x in items if (x.get("qty") or 0) > 0),
        "focused_count": sum(1 for x in items if "focused" in x["watch_roles"]),
        "buy_count": sum(1 for x in items if x["verdict"] == "buy"),
        "watch_count": sum(1 for x in items if x["verdict"] == "watch"),
        "risk_count": sum(1 for x in items if x["verdict"] in ("sell", "risk_warn")),
        "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
    }

    if notify_pet and items:
        _maybe_broadcast_pet_signals(quote_service, items, time.time())

    snapshot = {
        "scope": scope,
        "selected_strategies": selected,
        "strategy_catalog": catalog,
        "summary": summary,
        "items": items,
        "signals": all_signals[:60],
        "minute_capable": minute_capable,
        "minute_note": minute_note,
        "strategy_notes": strategy_notes,
        "as_of": now_dt.astimezone(CN_TZ).isoformat(),
        "is_trading_hours": is_trading_hours,
    }
    with _CACHE_LOCK:
        if len(_SNAPSHOT_CACHE) >= 32:
            _SNAPSHOT_CACHE.clear()
        _SNAPSHOT_CACHE[cache_key] = (now_mono, snapshot)
    return snapshot
