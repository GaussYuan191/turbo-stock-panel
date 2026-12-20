"""尾盘战法：日线连续3根K线横盘企稳 + MACD动能改善 + 温和放量 + 布林上轨留空间 + 尾盘走强，做多。
说明：规则属于多日时序逻辑（连续N根K线横盘、MACD连续改善、不创新低），
单日截面 filter() 无法表达，故使用 python_history_legacy + filter_history()。
"""
import polars as pl

META = {
    "id": "closing_flat_stabilize",
    "name": "尾盘战法",
    "description": "尾盘买横盘企稳、温和放量且布林上轨留有空间的强势票",
    "tags": ["尾盘", "横盘企稳", "MACD改善", "短线做多"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": {
        "price_min": 5,
        "price_max": 200,
        "float_cap_min": 3000000000,
        "float_cap_max": 150000000000,
        "amount_min": None,
        "amount_max": None,
        "turnover_min": 1,
        "turnover_max": None,
        "exclude_st": True,
        "boards": ["沪主板", "深主板", "创业板", "科创板"],
    },
    "params": [
        {"id": "flat_days", "label": "横盘K线根数", "type": "int", "default": 3, "min": 2, "max": 6, "step": 1},
        {"id": "max_daily_change", "label": "单日涨跌幅绝对值上限", "type": "float", "default": 0.025, "min": 0.01, "max": 0.06, "step": 0.005},
        {"id": "max_range_pct", "label": "横盘区间振幅上限", "type": "float", "default": 0.06, "min": 0.02, "max": 0.15, "step": 0.005},
        {"id": "close_pos_min", "label": "收盘位于日内区间位置下限", "type": "float", "default": 0.6, "min": 0.3, "max": 0.95, "step": 0.05},
        {"id": "max_ma20_bias", "label": "距20日线乖离上限", "type": "float", "default": 0.08, "min": 0.0, "max": 0.25, "step": 0.01},
        {"id": "macd_improve_days", "label": "MACD柱连续改善天数", "type": "int", "default": 2, "min": 1, "max": 3, "step": 1},
        {"id": "min_vol_ratio", "label": "5日量比下限", "type": "float", "default": 1.2, "min": 0.5, "max": 3.0, "step": 0.1},
        {"id": "min_boll_headroom", "label": "距布林上轨最小空间", "type": "float", "default": 0.03, "min": 0.0, "max": 0.15, "step": 0.005},
        {"id": "require_above_ma20", "label": "收盘价需站上20日线", "type": "bool", "default": True},
        {"id": "require_yang", "label": "当日需收阳线", "type": "bool", "default": True},
    ],
    "scoring": {
        "vol_ratio_5d": 0.35,
        "macd_hist": 0.25,
        "turnover_rate": 0.20,
        "ma20_bias": 0.20,
    },
    "scoring_directions": {
        "vol_ratio_5d": "high",
        "macd_hist": "high",
        "turnover_rate": "high",
        "ma20_bias": "low",
    },
    "order_by": "score",
    "descending": True,
    "limit": 50,
    "research_only": False,
    "regime_label": "熊市防守",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": -75.21,
        "annual_return_pct": -21.59,
        "max_drawdown_pct": -76.2,
        "sharpe": -2.11,
        "win_rate_pct": 43.56,
        "n_trades": 3407,
        "active_years": 6,
        "regime_rank": 6,
    },
}

EXECUTION_BACKEND = "python_history_legacy"
LOOKBACK_DAYS = 10
REQUIRED_FEATURES = {
    "open",
    "high",
    "low",
    "close",
    "ma20",
    "boll_upper",
    "vol_ratio_5d",
    "macd_hist",
    "macd_dif",
    "macd_dea",
}

ENTRY_SIGNALS = []
EXIT_SIGNALS = ["signal_ma5_breakdown"]
STOP_LOSS = -0.03
TAKE_PROFIT = 0.06
TRAILING_TAKE_PROFIT_ACTIVATE = 0.02
TRAILING_TAKE_PROFIT_DRAWDOWN = 0.015
MAX_HOLD_DAYS = 2

RULES = """
1. 横盘企稳：最近 flat_days（默认3）根K线单日涨跌幅绝对值均不超过 max_daily_change，且该区间最高最低振幅不超过 max_range_pct，形成窄幅横盘平台。
2. 企稳确认：当日收盘不低于前一日收盘、当日最低价不跌破前 flat_days 根K线的最低价（不创新低），且收盘价站上20日均线、乖离率不超过 max_ma20_bias。
3. 尾盘走强：收盘价位于当日振幅区间上部（(close-low)/(high-low) >= close_pos_min）并收阳线，代表尾盘资金回流、买盘占优。
4. MACD动能变好：macd_hist（MACD柱）连续 macd_improve_days 天放大（绿柱缩短或红柱放大），同时 macd_dif 不低于前一日，动能由弱转强。
5. 量能与空间过滤：5日量比不低于 min_vol_ratio（温和放量启动），且距布林带上轨空间不低于 min_boll_headroom（避免贴近压力位追高）。
6. 交易约束：持有期最长 MAX_HOLD_DAYS 天，止损 STOP_LOSS，止盈 TAKE_PROFIT，达到 TRAILING_TAKE_PROFIT_ACTIVATE 后启用移动止盈，跌破5日线离场。
"""


def filter_history(df: pl.DataFrame, params: dict) -> pl.DataFrame:
    if df.is_empty() or "date" not in df.columns:
        return df

    flat_days = max(2, min(6, int(params.get("flat_days", 3))))
    max_daily_change = float(params.get("max_daily_change", 0.025))
    max_range_pct = float(params.get("max_range_pct", 0.06))
    close_pos_min = float(params.get("close_pos_min", 0.6))
    max_ma20_bias = float(params.get("max_ma20_bias", 0.08))
    macd_improve_days = max(1, min(3, int(params.get("macd_improve_days", 2))))
    min_vol_ratio = float(params.get("min_vol_ratio", 1.2))
    min_boll_headroom = float(params.get("min_boll_headroom", 0.03))
    require_above_ma20 = bool(params.get("require_above_ma20", True))
    require_yang = bool(params.get("require_yang", True))

    d = df.sort(["symbol", "date"])

    # 基础前置列：前收、单日涨跌幅（自行计算，避免字段口径差异）、乖离率
    d = d.with_columns([
        pl.col("close").shift(1).over("symbol").alias("_prev_close"),
    ])
    d = d.with_columns([
        (pl.col("close") / pl.col("_prev_close") - 1).alias("_chg"),
        (pl.col("close") / pl.col("ma20") - 1).alias("_bias"),
        pl.col("high").rolling_max(flat_days).over("symbol").alias("_hh"),
        pl.col("low").rolling_min(flat_days).over("symbol").alias("_low_min"),
    ])

    # 横盘区间、前低、MACD历史值
    d = d.with_columns([
        pl.col("_chg").abs().rolling_max(flat_days).over("symbol").alias("_max_abs_chg"),
        pl.col("_low_min").shift(1).over("symbol").alias("_low_min_prev"),
        pl.col("macd_hist").shift(1).over("symbol").alias("_h1"),
        pl.col("macd_hist").shift(2).over("symbol").alias("_h2"),
        pl.col("macd_hist").shift(3).over("symbol").alias("_h3"),
        pl.col("macd_dif").shift(1).over("symbol").alias("_dif1"),
    ])

    # 收盘在日内区间中的位置（尾盘走强代理）
    pos = (
        pl.when((pl.col("high") - pl.col("low")) > 0)
        .then((pl.col("close") - pl.col("low")) / (pl.col("high") - pl.col("low")))
        .otherwise(1.0)
    )

    # 1) 横盘 + 不过度偏离20日线
    cond = (
        pl.col("_max_abs_chg").is_not_null()
        & (pl.col("_max_abs_chg") <= max_daily_change)
        & (((pl.col("_hh") - pl.col("_low_min")) / pl.col("close")) <= max_range_pct)
        & pl.col("ma20").is_not_null()
        & (pl.col("ma20") > 0)
        & (pl.col("_bias") <= max_ma20_bias)
    )

    # 2) 企稳：不破前收、不创新低
    cond = cond & (pl.col("close") >= pl.col("_prev_close"))
    cond = cond & (pl.col("low") >= pl.col("_low_min_prev"))

    # 3) 站上20日线 / 收阳线（可选）
    if require_above_ma20:
        cond = cond & (pl.col("close") >= pl.col("ma20"))
    if require_yang:
        cond = cond & (pl.col("close") > pl.col("open"))

    # 4) 尾盘走强
    cond = cond & (pos >= close_pos_min)

    # 5) MACD 动能逐日改善
    macd_cond = pl.col("macd_hist") > pl.col("_h1")
    if macd_improve_days >= 2:
        macd_cond = macd_cond & (pl.col("_h1") > pl.col("_h2"))
    if macd_improve_days >= 3:
        macd_cond = macd_cond & (pl.col("_h2") > pl.col("_h3"))
    macd_cond = macd_cond & (pl.col("macd_dif") >= pl.col("_dif1"))
    cond = cond & macd_cond

    # 6) 温和放量 + 距布林上轨保留空间
    cond = cond & pl.col("vol_ratio_5d").is_not_null() & (pl.col("vol_ratio_5d") >= min_vol_ratio)
    cond = cond & pl.col("boll_upper").is_not_null() & (
        (pl.col("boll_upper") / pl.col("close") - 1) >= min_boll_headroom
    )

    temp_cols = [
        "_prev_close",
        "_chg",
        "_bias",
        "_hh",
        "_low_min",
        "_max_abs_chg",
        "_low_min_prev",
        "_h1",
        "_h2",
        "_h3",
        "_dif1",
    ]

    return d.filter(cond.fill_null(False)).drop(temp_cols)
