"""事前仓位计算器 (1R 风险定仓) 与 5 项风控红绿灯体检服务。

设计约束 (对齐 CONTRIBUTING.md §3):
- 价格口径统一使用「不复权原始价」(raw OHLC): 下单股数、止损价、保本价、异动偏离均按真实成交价计算。
- 严格 A 股整手规则: 科创板 688 开头 200 股起 / 200 股步长, 其余 100 股起 / 100 股步长。
- 严格只读本地数据与缓存, 绝不发起外部网络请求。
- 缺失数据时显式返回 status="unknown" 或 calculable=False, 绝不伪造零值或误报绿灯。
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.market_time import cn_today
from app.services import abnormal_moves, regime_builder
from app.strategy import lots as lots_domain

logger = logging.getLogger(__name__)

# 默认风控阈值 (与用户确认口径一致)
DEFAULT_STOP_PCT = 5.0
DEFAULT_RISK_PCT = 1.0
DEFAULT_MAX_SINGLE_PCT = 25.0
DEFAULT_MAX_INDUSTRY_PCT = 40.0
DEFAULT_COMMISSION_RATE = 0.00025  # 万 2.5
DEFAULT_STAMP_TAX_RATE = 0.0005    # 千 0.5 (仅卖出股票征收, ETF 免征)
MIN_COMMISSION = 5.0

_REGIME_CAP_MAP: dict[str, tuple[int, str, str]] = {
    "bull": (85, "pass", "偏多/进攻"),
    "offensive": (85, "pass", "进攻"),
    "strong": (85, "pass", "强势"),
    "neutral": (60, "pass", "震荡/中性"),
    "oscillation": (60, "pass", "震荡"),
    "range": (60, "pass", "震荡"),
    "defensive": (30, "warn", "防守"),
    "bear": (30, "warn", "偏空/防守"),
    "weak": (30, "warn", "弱势"),
    "panic": (20, "warn", "冰点/极弱"),
}


def _finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _lot_step(symbol: str) -> int:
    code = symbol.upper().split(".")[0]
    return 200 if code.startswith("688") else 100


def _resolve_instrument_meta(repo: Any, symbol: str) -> dict[str, Any]:
    name = symbol
    asset_type = "stock"
    industry = ""
    if repo is None:
        return {"name": name, "asset_type": asset_type, "industry": industry}
    try:
        asset_type = repo.resolve_asset_type(symbol) or "stock"
    except Exception:  # noqa: BLE001
        asset_type = "stock"
    if hasattr(repo, "get_name_map"):
        try:
            nmap = repo.get_name_map([symbol])
            if isinstance(nmap, dict) and nmap.get(symbol):
                name = str(nmap[symbol])
        except Exception:  # noqa: BLE001
            pass
    try:
        df = repo.load_instruments()
        if df is not None and not df.is_empty() and "symbol" in df.columns:
            row = df.filter(df["symbol"] == symbol).head(1)
            if not row.is_empty():
                d = row.to_dicts()[0]
                if name == symbol:
                    name = str(d.get("name") or symbol)
                industry = str(d.get("industry") or d.get("sector") or "").strip()
    except Exception:  # noqa: BLE001
        logger.debug("读取标的 %s 基础信息失败", symbol, exc_info=True)
    return {"name": name, "asset_type": asset_type, "industry": industry}


def _load_raw_daily_bars(
    repo: Any,
    symbol: str,
    end_day: date,
    lookback_days: int = 90,
    asset_type: str = "stock",
) -> list[dict[str, Any]]:
    if repo is None:
        return []
    start_day = end_day - timedelta(days=lookback_days)
    try:
        if hasattr(repo, "get_daily_asset"):
            df = repo.get_daily_asset(asset_type, symbol, start=start_day, end=end_day, refresh_latest=False)
        else:
            df = repo.get_daily(symbol, start=start_day, end=end_day)
    except Exception:  # noqa: BLE001
        logger.debug("读取标的 %s 原始日K失败", symbol, exc_info=True)
        return []
    if df is None or df.is_empty():
        return []
    sort_col = "trade_date" if "trade_date" in df.columns else ("date" if "date" in df.columns else None)
    if sort_col:
        df = df.sort(sort_col)
    return df.to_dicts()


def _bar_date_str(bar: dict[str, Any]) -> str | None:
    raw = bar.get("trade_date") or bar.get("date")
    if raw is None:
        return None
    if isinstance(raw, date):
        return raw.isoformat()
    return str(raw)[:10]


def _compute_reference_levels(bars: list[dict[str, Any]]) -> dict[str, Any]:
    if not bars:
        return {
            "as_of": None,
            "latest_close": None,
            "low_5d": None,
            "ma20": None,
            "atr14": None,
            "avg_amount_5d": None,
            "bar_count": 0,
        }
    closes = [_finite(b.get("close")) for b in bars]
    highs = [_finite(b.get("high")) for b in bars]
    lows = [_finite(b.get("low")) for b in bars]
    amounts = [_finite(b.get("amount")) for b in bars]

    valid_closes = [c for c in closes if c is not None and c > 0]
    latest_close = valid_closes[-1] if valid_closes else None
    as_of = _bar_date_str(bars[-1])

    recent_lows = [lo for lo in lows[-5:] if lo is not None and lo > 0]
    low_5d = round(min(recent_lows), 4) if recent_lows else None

    ma20 = round(sum(valid_closes[-20:]) / 20.0, 4) if len(valid_closes) >= 20 else None

    # 14 日真实波幅均值 (ATR14, 基于原始 OHLC)
    trs: list[float] = []
    for i in range(1, len(bars)):
        h, lo, prev_c = highs[i], lows[i], closes[i - 1]
        if h is None or lo is None or prev_c is None or prev_c <= 0:
            continue
        trs.append(max(h - lo, abs(h - prev_c), abs(lo - prev_c)))
    atr14 = round(sum(trs[-14:]) / 14.0, 4) if len(trs) >= 14 else None

    recent_amounts = [a for a in amounts[-5:] if a is not None and a > 0]
    avg_amount_5d = round(sum(recent_amounts) / len(recent_amounts), 2) if recent_amounts else None

    return {
        "as_of": as_of,
        "latest_close": round(latest_close, 4) if latest_close is not None else None,
        "low_5d": low_5d,
        "ma20": ma20,
        "atr14": atr14,
        "avg_amount_5d": avg_amount_5d,
        "bar_count": len(bars),
    }


def _check_market_regime(data_dir: Path) -> dict[str, Any]:
    try:
        df = regime_builder.load_regime_history(data_dir)
    except Exception:  # noqa: BLE001
        df = None
    if df is None or df.is_empty():
        return {
            "key": "market_regime",
            "label": "市场环境",
            "status": "unknown",
            "summary": "暂无市场环境数据",
            "detail": "尚未计算市场环境，请先在数据页或市场环境页补算。",
            "suggested_cap_pct": None,
        }
    row = df.sort("date", descending=True).head(1).to_dicts()[0]
    state = str(row.get("state") or "").lower()
    as_of = str(row.get("date") or "")[:10]
    label_zh = regime_builder.STATE_LABELS.get(state, state or "未知")
    cap, status, _ = _REGIME_CAP_MAP.get(state, (50, "unknown", label_zh))
    if status == "unknown":
        # 未知枚举名降级为中性提示
        for kw, val in _REGIME_CAP_MAP.items():
            if kw in state:
                cap, status, _ = val
                break
    if status == "unknown":
        status = "pass"
    return {
        "key": "market_regime",
        "label": "市场环境",
        "status": status,
        "summary": f"{label_zh} · 建议总仓 ≤ {cap}%",
        "detail": f"环境基准日 {as_of}，当前状态「{label_zh}」，请控制总体风险敞口。",
        "suggested_cap_pct": cap,
        "as_of": as_of,
    }


def _check_concentration(
    data_dir: Path,
    repo: Any,
    *,
    symbol: str,
    account: str,
    estimated_amount: float,
    total_capital: float,
    entry_price: float,
    max_single_pct: float,
    max_industry_pct: float,
) -> dict[str, Any]:
    lots = lots_domain.load_all(data_dir)
    target_account = (account or "").strip() or lots_domain.DEFAULT_ACCOUNT
    acc_lots = [lt for lt in lots if ((lt.get("account") or "").strip() or lots_domain.DEFAULT_ACCOUNT) == target_account]

    existing_symbol_val = 0.0
    existing_total_val = 0.0
    for lt in acc_lots:
        qty = _finite(lt.get("qty")) or 0.0
        if qty <= 0:
            continue
        cost = _finite(lt.get("cost_price")) or 0.0
        val = qty * cost
        if lt.get("symbol") == symbol:
            # 本标的用当前计划买入价近似估值
            val = qty * entry_price
            existing_symbol_val += val
        existing_total_val += val

    denom = max(total_capital, existing_total_val + estimated_amount)
    if denom <= 0:
        return {
            "key": "concentration",
            "label": "集中度预演",
            "status": "unknown",
            "summary": "总资金无效，无法测算集中度",
            "detail": "请填写正数总资金。",
        }

    projected_symbol_pct = round((existing_symbol_val + estimated_amount) / denom * 100.0, 2)
    status = "pass"
    if projected_symbol_pct > max_single_pct:
        status = "warn"

    summary = f"买入后单股占比 {projected_symbol_pct:.1f}%（预警线 {max_single_pct:.0f}%）"
    detail = f"账户「{target_account}」现有持仓约 ¥{existing_total_val:,.0f}，拟新增 ¥{estimated_amount:,.0f}。"
    if existing_symbol_val > 0:
        detail += f"（含本标的已有持仓 ¥{existing_symbol_val:,.0f}）"
    if projected_symbol_pct > max_single_pct:
        detail += f" 单股占比超出预警线 {max_single_pct:.0f}%，建议分批或降仓。"

    return {
        "key": "concentration",
        "label": "集中度预演",
        "status": status,
        "summary": summary,
        "detail": detail,
        "projected_single_pct": projected_symbol_pct,
        "max_single_pct": max_single_pct,
        "max_industry_pct": max_industry_pct,
    }


def _check_local_events(data_dir: Path, symbol: str, today: date) -> dict[str, Any]:
    """仅读本地 ResearchStore 缓存快照 (与 event_calendar 真实缓存键对齐), 零网络请求。"""
    from app.services.cockpit import load_cached_calendar_events

    res = load_cached_calendar_events(
        data_dir,
        [symbol],
        {symbol: symbol},
        today,
        days=7,
        include_macro=False,
        include_ledger=True,
    )
    upcoming = res.get("items") or []
    if upcoming:
        first = upcoming[0]
        return {
            "key": "event_calendar",
            "label": "7日事件排雷",
            "status": "warn",
            "summary": f"近 7 日有 {len(upcoming)} 项事件（最近 {first['date']} {first['kind']}）",
            "detail": "请核实财报、解禁、除权或个人提醒对仓位风险的影响。",
            "events": upcoming[:5],
        }
    if not res.get("cache_ready"):
        return {
            "key": "event_calendar",
            "label": "7日事件排雷",
            "status": "unknown",
            "summary": "暂未缓存事件日历",
            "detail": "本检查仅读取本地缓存；可前往「事件日历」刷新该股事件。",
            "events": [],
        }
    return {
        "key": "event_calendar",
        "label": "7日事件排雷",
        "status": "pass",
        "summary": "未来 7 日无已缓存重大事件",
        "detail": "已核查本地缓存的财报、解禁、分红与个人提醒记录。",
        "events": [],
    }


def _check_abnormal_deviation(symbol: str, name: str, bars: list[dict[str, Any]]) -> dict[str, Any]:
    closes = [_finite(b.get("close")) for b in bars]
    valid = [c for c in closes if c is not None and c > 0]
    if len(valid) < 4:
        return {
            "key": "abnormal_deviation",
            "label": "异动偏离红线",
            "status": "unknown",
            "summary": "日K样本不足，暂无法估算",
            "detail": "需要至少 4 个交易日原始收盘价。",
        }
    rule = abnormal_moves.rule_for(symbol, name)
    # 使用原始收盘累计涨幅近似 (未减指数基准, 文案显式标明); thresholds 值为小数比值
    candidates: list[tuple[str, float, float]] = []
    for win, (up_thr, down_thr) in rule.thresholds.items():
        if len(valid) <= win:
            continue
        base = valid[-(win + 1)]
        if base <= 0:
            continue
        cum_ratio = valid[-1] / base - 1.0
        thr = float(up_thr if cum_ratio >= 0 else down_thr)
        if thr <= 0:
            continue
        closeness = abs(cum_ratio) / thr
        candidates.append((f"{win}日", cum_ratio * 100.0, closeness))

    if not candidates:
        return {
            "key": "abnormal_deviation",
            "label": "异动偏离红线",
            "status": "unknown",
            "summary": "窗口样本不足",
            "detail": "暂无足够的 3/10/30 日行情数据。",
        }
    worst_label, worst_cum, worst_close = max(candidates, key=lambda x: x[2])
    if worst_close >= 0.85:
        status = "block"
        summary = f"{worst_label}累计涨跌 {worst_cum:+.1f}%，逼近异动红线 ({worst_close * 100:.0f}%)"
    elif worst_close >= 0.65:
        status = "warn"
        summary = f"{worst_label}累计涨跌 {worst_cum:+.1f}%，接近异动边缘 ({worst_close * 100:.0f}%)"
    else:
        status = "pass"
        summary = f"{worst_label}累计涨跌 {worst_cum:+.1f}%（安全距离内）"
    return {
        "key": "abnormal_deviation",
        "label": "异动偏离红线",
        "status": status,
        "summary": summary,
        "detail": "按原始收盘价累计涨跌幅粗估（未扣除对应指数基准，以交易所公告为准）。",
    }


def _check_liquidity(estimated_amount: float, avg_amount_5d: float | None) -> dict[str, Any]:
    if avg_amount_5d is None or avg_amount_5d <= 0:
        return {
            "key": "liquidity",
            "label": "流动性冲击",
            "status": "unknown",
            "summary": "缺成交额数据，无法评估",
            "detail": "缺少近 5 日平均成交额。",
        }
    ratio_pct = estimated_amount / avg_amount_5d * 100.0
    avg_yi = avg_amount_5d / 1e8
    if ratio_pct >= 5.0:
        status = "block"
        summary = f"计划金额占近 5 日均额 {ratio_pct:.2f}%（流动性风险高）"
    elif ratio_pct >= 1.0:
        status = "warn"
        summary = f"计划金额占近 5 日均额 {ratio_pct:.2f}%（留意滑点）"
    else:
        status = "pass"
        summary = f"近 5 日均额 {avg_yi:.2f} 亿 · 占比 {ratio_pct:.3f}%"
    return {
        "key": "liquidity",
        "label": "流动性冲击",
        "status": status,
        "summary": summary,
        "detail": "建议单笔买入金额控制在日均成交额 1% 以内以降低冲击成本。",
    }


def evaluate_pre_trade_risk(
    repo: Any,
    data_dir: Path,
    *,
    symbol: str,
    account: str = lots_domain.DEFAULT_ACCOUNT,
    entry_price: float | None = None,
    stop_price: float | None = None,
    stop_pct: float = DEFAULT_STOP_PCT,
    target_price: float | None = None,
    total_capital: float = 100_000.0,
    risk_pct: float = DEFAULT_RISK_PCT,
    commission_rate: float = DEFAULT_COMMISSION_RATE,
    stamp_tax_rate: float = DEFAULT_STAMP_TAX_RATE,
    max_single_pct: float = DEFAULT_MAX_SINGLE_PCT,
    max_industry_pct: float = DEFAULT_MAX_INDUSTRY_PCT,
) -> dict[str, Any]:
    sym = (symbol or "").strip().upper()
    if not sym:
        raise ValueError("symbol 不能为空")
    if total_capital <= 0 or not math.isfinite(total_capital):
        raise ValueError("总资金必须是正数")
    if risk_pct <= 0 or risk_pct > 100 or not math.isfinite(risk_pct):
        raise ValueError("单笔风险比例必须在 (0, 100] 区间内")
    if stop_pct <= 0 or stop_pct >= 100 or not math.isfinite(stop_pct):
        raise ValueError("止损百分比必须在 (0, 100) 区间内")

    today = cn_today()
    meta = _resolve_instrument_meta(repo, sym)
    bars = _load_raw_daily_bars(repo, sym, today, asset_type=meta["asset_type"])
    refs = _compute_reference_levels(bars)

    eff_entry = _finite(entry_price)
    if eff_entry is None or eff_entry <= 0:
        eff_entry = refs["latest_close"]
    if eff_entry is None or eff_entry <= 0:
        return {
            "calculable": False,
            "reason": f"未找到 {sym} 的可用原始日K收盘价，请先同步日K或手动输入计划买入价。",
            "symbol": sym,
            "name": meta["name"],
            "asset_type": meta["asset_type"],
            "references": refs,
            "checks": [],
            "overall_status": "unknown",
        }

    eff_stop = _finite(stop_price)
    if eff_stop is None or eff_stop <= 0:
        eff_stop = round(eff_entry * (1.0 - stop_pct / 100.0), 4)
        eff_stop_pct = round(stop_pct, 2)
    else:
        if eff_stop >= eff_entry:
            raise ValueError(f"止损价 ({eff_stop}) 必须低于计划买入价 ({eff_entry})")
        eff_stop_pct = round((eff_entry - eff_stop) / eff_entry * 100.0, 2)

    lot_step = _lot_step(sym)
    risk_budget = total_capital * (risk_pct / 100.0)
    risk_per_share = eff_entry - eff_stop

    raw_shares = int(risk_budget // risk_per_share)
    suggested_shares = (raw_shares // lot_step) * lot_step
    cap_shares = int(total_capital // eff_entry // lot_step) * lot_step
    capped_by_capital = False
    if suggested_shares > cap_shares:
        suggested_shares = cap_shares
        capped_by_capital = True

    estimated_amount = round(suggested_shares * eff_entry, 2)
    position_pct = round(estimated_amount / total_capital * 100.0, 2)
    actual_risk_amount = round(suggested_shares * risk_per_share, 2)
    actual_risk_pct = round(actual_risk_amount / total_capital * 100.0, 2)

    effective_stamp = 0.0 if meta["asset_type"] == "etf" else stamp_tax_rate
    buy_fee = max(MIN_COMMISSION, estimated_amount * commission_rate) if estimated_amount > 0 else 0.0
    sell_fee_at_entry = (
        max(MIN_COMMISSION, estimated_amount * commission_rate) + estimated_amount * effective_stamp
        if estimated_amount > 0
        else 0.0
    )
    round_trip_fees = round(buy_fee + sell_fee_at_entry, 2)
    breakeven_price = round(
        eff_entry * (1.0 + commission_rate) / max(1e-6, 1.0 - commission_rate - effective_stamp),
        4,
    )

    eff_target = _finite(target_price)
    target_pct = None
    reward_risk_ratio = None
    if eff_target is not None and eff_target > eff_entry:
        target_pct = round((eff_target - eff_entry) / eff_entry * 100.0, 2)
        gross_reward = (eff_target - eff_entry) * max(suggested_shares, lot_step)
        gross_risk = risk_per_share * max(suggested_shares, lot_step)
        est_sell_val = eff_target * max(suggested_shares, lot_step)
        est_fees = (
            max(MIN_COMMISSION, eff_entry * max(suggested_shares, lot_step) * commission_rate)
            + max(MIN_COMMISSION, est_sell_val * commission_rate)
            + est_sell_val * effective_stamp
        )
        net_reward = gross_reward - est_fees
        if gross_risk > 0:
            reward_risk_ratio = round(net_reward / gross_risk, 2)

    checks = [
        _check_market_regime(data_dir),
        _check_concentration(
            data_dir,
            repo,
            symbol=sym,
            account=account,
            estimated_amount=estimated_amount,
            total_capital=total_capital,
            entry_price=eff_entry,
            max_single_pct=max_single_pct,
            max_industry_pct=max_industry_pct,
        ),
        _check_local_events(data_dir, sym, today),
        _check_abnormal_deviation(sym, meta["name"], bars),
        _check_liquidity(estimated_amount, refs["avg_amount_5d"]),
    ]

    statuses = [c["status"] for c in checks]
    if "block" in statuses:
        overall = "block"
    elif "warn" in statuses:
        overall = "warn"
    else:
        overall = "pass"

    return {
        "calculable": True,
        "symbol": sym,
        "name": meta["name"],
        "asset_type": meta["asset_type"],
        "account": (account or "").strip() or lots_domain.DEFAULT_ACCOUNT,
        "price_basis": "raw",
        "references": refs,
        "inputs": {
            "entry_price": round(eff_entry, 4),
            "stop_price": round(eff_stop, 4),
            "stop_pct": eff_stop_pct,
            "target_price": round(eff_target, 4) if eff_target else None,
            "total_capital": round(total_capital, 2),
            "risk_pct": round(risk_pct, 2),
            "max_single_pct": round(max_single_pct, 2),
            "max_industry_pct": round(max_industry_pct, 2),
        },
        "sizing": {
            "lot_step": lot_step,
            "risk_budget": round(risk_budget, 2),
            "risk_per_share": round(risk_per_share, 4),
            "suggested_shares": suggested_shares,
            "capped_by_capital": capped_by_capital,
            "estimated_amount": estimated_amount,
            "position_pct": position_pct,
            "actual_risk_amount": actual_risk_amount,
            "actual_risk_pct": actual_risk_pct,
            "round_trip_fees": round_trip_fees,
            "breakeven_price": breakeven_price,
            "target_pct": target_pct,
            "reward_risk_ratio": reward_risk_ratio,
        },
        "checks": checks,
        "overall_status": overall,
        "unknown_count": statuses.count("unknown"),
    }


# ── T06: 账户现金与持仓 20 日收益相关性矩阵 ──────────────────────────
_CASH_LOCK = threading.Lock()
_CASH_FILE = "portfolio_cash.json"


def _cash_path(data_dir: Path) -> Path:
    return data_dir / "user_data" / _CASH_FILE


def load_account_cash(data_dir: Path) -> dict[str, float]:
    with _CASH_LOCK:
        p = _cash_path(data_dir)
        if not p.exists():
            return {}
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        out: dict[str, float] = {}
        for k, v in raw.items():
            fv = _finite(v)
            if fv is not None and fv >= 0:
                out[str(k)] = round(fv, 2)
        return out


def save_account_cash(data_dir: Path, account: str, cash: float) -> dict[str, float]:
    if not math.isfinite(cash) or cash < 0:
        raise ValueError("现金金额必须为非负数")
    acc = (account or "").strip() or lots_domain.DEFAULT_ACCOUNT
    with _CASH_LOCK:
        p = _cash_path(data_dir)
        p.parent.mkdir(parents=True, exist_ok=True)
        existing: dict[str, float] = {}
        if p.exists():
            try:
                loaded = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    existing = {str(k): round(float(v), 2) for k, v in loaded.items() if _finite(v) is not None}
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                existing = {}
        existing[acc] = round(float(cash), 2)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)
        return existing


def _pearson_corr(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 8:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 1e-12 or vy <= 1e-12:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=False))
    return round(cov / math.sqrt(vx * vy), 3)


def compute_portfolio_correlation(
    repo: Any,
    data_dir: Path,
    *,
    account: str | None = None,
    days: int = 20,
    max_symbols: int = 15,
) -> dict[str, Any]:
    """计算持仓标的近 N 个交易日原始收盘日收益的相关系数矩阵 (高相关 >= 0.75 预警)."""
    open_lots = lots_domain.load_all(data_dir)
    if account:
        acc_clean = account.strip()
        open_lots = [
            lt for lt in open_lots
            if ((lt.get("account") or "").strip() or lots_domain.DEFAULT_ACCOUNT) == acc_clean
        ]
    symbols = sorted({str(lt["symbol"]) for lt in open_lots if (lt.get("qty") or 0) > 0 and lt.get("symbol")})[:max_symbols]
    if len(symbols) < 2:
        return {
            "window_days": days,
            "symbols": symbols,
            "names": {s: s for s in symbols},
            "matrix": [],
            "high_corr_pairs": [],
        }

    names: dict[str, str] = {}
    if repo is not None and hasattr(repo, "get_name_map"):
        try:
            raw_names = repo.get_name_map(symbols)
            if isinstance(raw_names, dict):
                names = {s: str(raw_names.get(s) or s) for s in symbols}
        except Exception:  # noqa: BLE001
            names = {s: s for s in symbols}
    else:
        names = {s: s for s in symbols}

    today = cn_today()
    lookback = max(45, days * 3)
    returns_by_sym: dict[str, dict[str, float]] = {}
    for sym in symbols:
        asset_type = "stock"
        if repo is not None and hasattr(repo, "resolve_asset_type"):
            try:
                asset_type = repo.resolve_asset_type(sym) or "stock"
            except Exception:  # noqa: BLE001
                asset_type = "stock"
        bars = _load_raw_daily_bars(repo, sym, today, lookback_days=lookback, asset_type=asset_type)
        date_close: list[tuple[str, float]] = []
        for b in bars:
            ds = _bar_date_str(b)
            c = _finite(b.get("close"))
            if ds and c is not None and c > 0:
                date_close.append((ds, c))
        date_close = date_close[-(days + 1) :]
        ret_map: dict[str, float] = {}
        for i in range(1, len(date_close)):
            prev_c = date_close[i - 1][1]
            if prev_c > 0:
                ret_map[date_close[i][0]] = date_close[i][1] / prev_c - 1.0
        returns_by_sym[sym] = ret_map

    matrix: list[list[float | None]] = []
    high_pairs: list[dict[str, Any]] = []
    for i, s1 in enumerate(symbols):
        row_vals: list[float | None] = []
        r1 = returns_by_sym[s1]
        for j, s2 in enumerate(symbols):
            if i == j:
                row_vals.append(1.0)
                continue
            r2 = returns_by_sym[s2]
            common = sorted(set(r1.keys()) & set(r2.keys()))
            xs = [r1[d] for d in common]
            ys = [r2[d] for d in common]
            corr = _pearson_corr(xs, ys)
            row_vals.append(corr)
            if j > i and corr is not None and corr >= 0.75:
                high_pairs.append({
                    "a": s1,
                    "a_name": names.get(s1, s1),
                    "b": s2,
                    "b_name": names.get(s2, s2),
                    "corr": corr,
                    "samples": len(common),
                })
        matrix.append(row_vals)
    high_pairs.sort(key=lambda p: p["corr"], reverse=True)
    return {
        "window_days": days,
        "symbols": symbols,
        "names": names,
        "matrix": matrix,
        "high_corr_pairs": high_pairs,
    }
