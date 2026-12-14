"""研究评分 v1，仅供个股诊断。"""
from datetime import timedelta
from math import isfinite

import polars as pl

from app.backtest.fundamentals import load_fundamental_snapshot
from app.market_time import cn_now
from app.services.ext_data import ExtConfigStore
from app.services.market_mainline import _industry_member, mainline_metrics
from app.services.regime_builder import load_regime_history
from app.services.rps_rotation import _load_concept_map_df

WEIGHTS = (20, 20, 15, 15, 10, 10, 10)


def total(scores):
    if len(scores) != len(WEIGHTS) or None in scores:
        return None
    return round(sum(s * w for s, w in zip(scores, WEIGHTS, strict=True)) / 100, 2)


def industry(repo, symbol, day):
    mapping, _ = _load_concept_map_df(repo, "industry")
    if mapping.is_empty():
        return "", None
    names = {_industry_member(name, "industry") for name in
             mapping.filter(pl.col("_sym_up") == symbol)["industry"].drop_nulls()}
    if len(names) != 1:
        return "", None
    name = names.pop()
    return name, mainline_metrics(repo, day, "industry", [name]).get(name, {}).get("relative_pp")


def flow_value(root, symbol, day, field):
    if not field:
        return None
    key, _, col = field.partition(".")
    config = ExtConfigStore(root).get(key)
    if not config or config.mode != "timeseries" or config.market_level or not any(
        f.name == col and f.dtype in ("int", "float") for f in config.fields
    ):
        return None
    path = root / "ext_data" / key / "timeseries" / f"date={day}" / "part.parquet"
    if not path.is_file():
        return None
    values = pl.read_parquet(path, columns=["symbol", col], glob=False).filter(pl.col("symbol") == symbol)
    return values[col][0] if values.height == 1 else None


def _optional(fn, *args):
    try:
        return fn(*args)
    except (OSError, ValueError, pl.exceptions.PolarsError):
        return None


def _finite(x):
    return x is not None and isfinite(x)


def diagnose(repo, symbol, field):
    now = cn_now()
    end = now.date() if now.hour >= 15 else now.date() - timedelta(days=1)
    day = repo.latest_enriched_date("stock", through=end)
    root = repo.store.data_dir
    result = {"symbol": symbol, "version": "v1", "date": str(day) if day else None, "items": [], "total": None}
    if not day:
        return result
    bars = repo.get_daily_asset("stock", symbol, day - timedelta(days=100), day, refresh_latest=False)
    if bars.is_empty():
        return result
    bars = bars.filter(pl.col("date") <= day).sort("date").tail(20)
    if bars.is_empty() or bars["date"][-1] != day:
        return result
    items = result["items"]

    def add(name, value, evidence, reason):
        score = round(min(100., max(0., value)), 2) if _finite(value) else None
        weight = WEIGHTS[len(items)]
        items.append({"name": name, "score": score, "weight": weight,
                      "contribution": round(score * weight / 100, 4) if score is not None else None,
                      "evidence": evidence if score is not None else reason, "invalid": reason})

    close = bars["close"][-1]
    valid = bars.height == 20 and all(_finite(x) and x > 0 for x in bars["close"])
    ma = bars["close"].mean() if valid else None
    add("趋势", 50 + (close / ma - 1) * 500 if ma else None,
        f"收盘 {close} · MA20 {ma:.3f}" if ma else "", "缺少20根有效收盘价")
    amount = bars["amount"][-1]
    prior = bars["amount"][-6:-1]
    avg = prior.mean() if len(prior) == 5 and all(_finite(x) and x >= 0 for x in prior) else None
    ratio = amount / avg if avg and _finite(amount) and amount > 0 else None
    previous = bars["close"][-2] if bars.height >= 2 else None
    direction = (close > previous) - (close < previous) if _finite(previous) and _finite(close) else None
    add("量价", 50 + 50 * (ratio - 1) * direction if ratio and direction is not None else None,
        f"成交额 / 前5日均额 {ratio:.2f} 倍 · 方向 {direction}" if ratio else "", "缺少成交额、前5日均额或收盘价")
    name, pp = _optional(industry, repo, symbol, day) or ("", None)
    add("板块", 50 + pp * 10 if _finite(pp) else None,
        f"{name} 相对强度 {pp:+.2f} 个百分点" if _finite(pp) else "", "缺少唯一行业映射或同期基准")
    flow = _optional(flow_value, root, symbol, day, field)
    add("资金", 50 + 500 * flow / amount if _finite(flow) and _finite(amount) and amount > 0 else None,
        f"净流入 {flow} 元 · 成交额 {amount} 元", "请选择日频净流入额（元），需同日唯一值及正成交额")
    financial = _optional(load_fundamental_snapshot, root)
    roe = announced = None
    if financial is not None:
        known = financial.filter((pl.col("symbol") == symbol) & (pl.col("_announce") < day)).sort("_announce")
        if known.height:
            roe, announced = known["roe"][-1], known["_announce"][-1]
    add("基本面", 50 + 2 * roe if _finite(roe) else None, f"ROE {roe}% · 公告 {announced}", "缺少此前已公告的 ROE")
    regime = _optional(load_regime_history, root)
    env = None
    if regime is not None and not regime.is_empty():
        match = regime.filter(pl.col("date") == day)
        if match.height:
            env = match["score"][-1]
    add("市场环境", env, f"同日市场环境 {env} 分", "无同日市场环境")
    high, low = bars["high"].max(), bars["low"].min()
    ready = valid and all(_finite(x) and x > 0 for c in ("high", "low") for x in bars[c]) and high > low
    add("风险与盈亏比", 100 * (high - close) / (high - low) if ready else None,
        f"20根区间 {low} 至 {high} · 收盘 {close}", "历史区间不完整或振幅为零")
    result["total"] = total([item["score"] for item in items])
    return result
