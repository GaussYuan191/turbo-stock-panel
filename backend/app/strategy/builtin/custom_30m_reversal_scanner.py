"""A股尾盘30分钟低位企稳反抽扫描器 (V3.1)

基于 SKILL.md V3.1：
1. 日线级预筛 + 防单边下跌三门控（非光脚中阴、日线MACD动能刹车、非陡峭空头阴跌）；
2. 模式A（震荡趋势回踩）与模式B（急跌超跌反抽）双模式；
3. 30分钟级别以第7根已完成K线 (14:00-14:30) 定根，计算 MACD(12,26,9) 水下转强、近3根走稳、站上MA5、量比过滤与底背离；
4. 强制硬止损地板 (entry * 0.985) + tp1/tp2 止盈 + 盈亏比门槛 + 大盘 L1-L4 四级联动。
"""
from datetime import date, datetime, time, timedelta, timezone

import polars as pl

META = {
    "id": "custom_30m_reversal_scanner",
    "name": "尾盘30分钟低位企稳反抽 (V3.1)",
    "description": "A股日线流动性与低位预筛 + 14:30 完整30分钟K线确认 + 盈亏比与大盘风控",
    "version": "3.2.0",
    "tags": ["尾盘", "30分钟", "MACD", "反转", "底背离"],
    "asset_types": ["stock"],
    "timeframes": ["1m"],
    "minute_freq": "30m",
    "minute_history_days": 15,
    "daily_history_bars": 140,
    "basic_filter": {
        "enabled": True,
        "amount_min": None,
        "exclude_st": True,
        "exclude_new_days": 60,
    },
    "params": [
        {
            "id": "min_amount_yi",
            "label": "日成交额下限（亿元）",
            "type": "float",
            "default": 2.0,
            "min": 0.0,
            "max": 50.0,
            "step": 0.5,
            "group": "流动性与日线门控",
        },
        {
            "id": "market_regime_policy",
            "label": "大盘L1-L4联动模式",
            "type": "select",
            "default": "自适应收紧",
            "group": "大盘与模式",
            "options": ["自适应收紧", "严格按文档", "关闭联动"],
        },
        {
            "id": "mode_scope",
            "label": "选股模式",
            "type": "select",
            "default": "双模式(A+B)",
            "group": "大盘与模式",
            "options": ["双模式(A+B)", "仅模式A(趋势回踩)", "仅模式B(急跌超跌)"],
        },
        {
            "id": "stop_mode",
            "label": "硬止损基准",
            "type": "select",
            "default": "近10根30m低点",
            "group": "止损与盈亏比",
            "options": ["近10根30m低点", "第7根低点"],
        },
        {
            "id": "ret_min_pct",
            "label": "当日涨跌幅下限(%)",
            "type": "float",
            "default": -2.0,
            "min": -8.0,
            "max": 0.0,
            "step": 0.5,
            "group": "流动性与日线门控",
        },
        {
            "id": "ret_max_pct",
            "label": "当日涨跌幅上限(%)",
            "type": "float",
            "default": 4.0,
            "min": 1.0,
            "max": 9.5,
            "step": 0.5,
            "group": "流动性与日线门控",
        },
        {
            "id": "support_band_pct",
            "label": "模式A支撑带宽度(%)",
            "type": "float",
            "default": 4.0,
            "min": 1.0,
            "max": 8.0,
            "step": 0.5,
            "group": "流动性与日线门控",
        },
        {
            "id": "retr20_min_pct",
            "label": "模式A 20日最小回撤(%)",
            "type": "float",
            "default": 5.0,
            "min": 2.0,
            "max": 15.0,
            "step": 1.0,
            "group": "流动性与日线门控",
        },
        {
            "id": "retr20_max_pct",
            "label": "模式A 20日最大回撤(%)",
            "type": "float",
            "default": 25.0,
            "min": 15.0,
            "max": 40.0,
            "step": 1.0,
            "group": "流动性与日线门控",
        },
        {
            "id": "pos60_max",
            "label": "模式B 60日低位分位上限",
            "type": "float",
            "default": 0.35,
            "min": 0.2,
            "max": 0.55,
            "step": 0.05,
            "group": "流动性与日线门控",
        },
        {
            "id": "vol_ratio_min",
            "label": "30m第7根量比下限",
            "type": "float",
            "default": 1.1,
            "min": 0.8,
            "max": 2.0,
            "step": 0.1,
            "group": "30分钟形态",
        },
        {
            "id": "vol_ratio_max",
            "label": "30m第7根量比上限",
            "type": "float",
            "default": 2.5,
            "min": 1.5,
            "max": 5.0,
            "step": 0.1,
            "group": "30分钟形态",
        },
        {
            "id": "min_rr_ratio",
            "label": "最低盈亏比门槛(L1基准)",
            "type": "float",
            "default": 1.2,
            "min": 1.0,
            "max": 3.0,
            "step": 0.1,
            "group": "止损与盈亏比",
        },
        {
            "id": "tp1_cap_a_pct",
            "label": "模式A第一目标上限(%)",
            "type": "float",
            "default": 4.5,
            "min": 2.5,
            "max": 10.0,
            "step": 0.5,
            "group": "止损与盈亏比",
        },
        {
            "id": "max_stop_pct",
            "label": "最大止损幅度(%)",
            "type": "float",
            "default": 4.5,
            "min": 2.0,
            "max": 7.0,
            "step": 0.5,
            "group": "止损与盈亏比",
        },
        {
            "id": "top_n",
            "label": "最多输出标的数",
            "type": "int",
            "default": 5,
            "min": 3,
            "max": 30,
            "step": 1,
            "group": "输出控制",
        },
    ],
    "scoring": {"signal_score": 1.0},
    "order_by": "score",
    "descending": True,
    "limit": 30,
}

EXECUTION_BACKEND = "minute_filter"
ENTRY_SIGNALS = []
EXIT_SIGNALS = []
STOP_LOSS = -0.045
TAKE_PROFIT = 0.025
MAX_HOLD_DAYS = 2

RULES = """
0. 日线流动性优先使用实际成交额。缺失时用当日原始最低价 × 成交量（手）× 100 验证成交额下限，结果仅用于筛选。
1. 日K防单边下跌三门控：非光脚中阴大阴线、日线最低未大幅击穿前低、日线MACD绿柱不再放大(>=-1.05x或翻红)、非陡峭空头发散贴MA5阴跌。
2. 双模式位置准入：模式A为趋势未破(MA20/MA60走平或向上)且回踩MA20/MA60/60日低点支撑带(默认±4%)、20日回撤5%-25%(可调)；模式B为负乖离>=4%的急跌超跌反抽(靠近MA120/60日低点且60日分位<=0.35)。
3. 30分钟第7根(14:00-14:30)定根确认：MACD水下(DIF<0且DEA<0)绿柱连续缩短或刚翻红，近3根低点抬升、收盘走高、站上30m MA5且量比落在1.1-2.5。
4. 硬止损压在入场价下方至少1.5%，模式A tp1 取 max(0.382回撤位, 入场价+2.5%) 并受上限参数(默认4.5%)约束，按最低盈亏比(默认1.2)与大盘L1-L4联动门槛校验后输出Top候选与建议仓位。
"""

_EMPTY_SCHEMA = {
    "symbol": pl.Utf8,
    "close": pl.Float64,
    "last_datetime": pl.Datetime("us"),
    "signal_score": pl.Float64,
    "mode": pl.Utf8,
    "grade": pl.Utf8,
    "market_level": pl.Utf8,
    "stop_loss": pl.Float64,
    "stop_pct": pl.Float64,
    "tp1": pl.Float64,
    "tp2": pl.Float64,
    "rr_ratio": pl.Float64,
    "suggested_pos_pct": pl.Float64,
    "has_divergence": pl.Boolean,
    "vol_ratio_30m": pl.Float64,
}


def _prepare_daily_features(daily: pl.DataFrame) -> pl.DataFrame:
    """在日线 enriched 帧上补齐均线、MACD、区间高低点与前低等中间列。"""
    if daily.is_empty() or "symbol" not in daily.columns or "date" not in daily.columns:
        return pl.DataFrame()
    work = daily.sort(["symbol", "date"])
    exprs = [
        pl.col("close").cast(pl.Float64),
        pl.col("open").cast(pl.Float64),
        pl.col("high").cast(pl.Float64),
        pl.col("low").cast(pl.Float64),
        pl.col("amount").cast(pl.Float64),
        pl.len().over("symbol").alias("_bars_cnt"),
        pl.col("close").shift(1).over("symbol").alias("_prev_close"),
        pl.col("low").shift(1).over("symbol").alias("_prev_low"),
    ]
    work = work.with_columns(exprs)
    if "change_pct" not in work.columns:
        work = work.with_columns(
            pl.when(pl.col("_prev_close") > 0)
            .then(pl.col("close") / pl.col("_prev_close") - 1.0)
            .otherwise(None)
            .alias("change_pct")
        )
    work = (
        work.with_columns([
            pl.col("close").rolling_mean(5, min_samples=5).over("symbol").alias("_ma5"),
            pl.col("close").rolling_mean(10, min_samples=10).over("symbol").alias("_ma10"),
            pl.col("close").rolling_mean(20, min_samples=20).over("symbol").alias("_ma20"),
            pl.col("close").rolling_mean(60, min_samples=60).over("symbol").alias("_ma60"),
            pl.col("close").rolling_mean(120, min_samples=60).over("symbol").alias("_ma120"),
            pl.col("high").shift(1).rolling_max(20, min_samples=10).over("symbol").alias("_high20"),
            pl.col("low").shift(1).rolling_min(20, min_samples=10).over("symbol").alias("_low20"),
            pl.col("high").shift(1).rolling_max(60, min_samples=20).over("symbol").alias("_high60"),
            pl.col("low").shift(1).rolling_min(60, min_samples=20).over("symbol").alias("_low60"),
            pl.col("close").ewm_mean(span=12, adjust=False).over("symbol").alias("_e12"),
            pl.col("close").ewm_mean(span=26, adjust=False).over("symbol").alias("_e26"),
        ])
        .with_columns([
            (pl.col("_e12") - pl.col("_e26")).alias("_dif_d"),
            pl.col("_ma20").shift(5).over("symbol").alias("_ma20_5ago"),
            pl.col("_ma60").shift(10).over("symbol").alias("_ma60_10ago"),
        ])
        .with_columns([
            pl.col("_dif_d").ewm_mean(span=9, adjust=False).over("symbol").alias("_dea_d"),
        ])
        .with_columns([
            ((pl.col("_dif_d") - pl.col("_dea_d")) * 2.0).alias("_macd_d"),
        ])
        .with_columns([
            pl.col("_macd_d").shift(1).over("symbol").alias("_macd_d_prev"),
        ])
    )
    return work


def _normalize_policy(v: object) -> str:
    s = str(v or "自适应收紧").strip()
    return {
        "自适应收紧": "adaptive",
        "adaptive": "adaptive",
        "严格按文档": "strict",
        "strict": "strict",
        "关闭联动": "off",
        "off": "off",
    }.get(s, "adaptive")


def _normalize_mode_scope(v: object) -> str:
    s = str(v or "双模式(A+B)").strip()
    return {
        "仅模式A(趋势回踩)": "A",
        "A": "A",
        "仅模式B(急跌超跌)": "B",
        "B": "B",
    }.get(s, "both")


def _normalize_stop_mode(v: object) -> str:
    s = str(v or "近10根30m低点").strip()
    return {"第7根低点": "bar7", "bar7": "bar7"}.get(s, "window_10")


def _daily_candidates_frame(daily: pl.DataFrame, params: dict) -> pl.DataFrame:
    work = _prepare_daily_features(daily)
    if work.is_empty():
        return work
    latest_date = work["date"].max()
    today = work.filter(pl.col("date") == latest_date)
    if today.is_empty():
        return today

    min_amt = float(params.get("min_amount_yi", 2.0)) * 1e8
    ret_min = float(params.get("ret_min_pct", -2.0)) / 100.0
    ret_max = float(params.get("ret_max_pct", 4.0)) / 100.0
    support_band = float(params.get("support_band_pct", 4.0)) / 100.0
    retr20_min = float(params.get("retr20_min_pct", 5.0)) / 100.0
    retr20_max = max(float(params.get("retr20_max_pct", 25.0)) / 100.0, retr20_min)
    pos60_max = float(params.get("pos60_max", 0.35))
    mode_scope = _normalize_mode_scope(params.get("mode_scope", "双模式(A+B)"))

    rng = (pl.col("high") - pl.col("low")).clip(lower_bound=1e-9)
    body_pct = (pl.col("close") - pl.col("open")) / pl.col("_prev_close")
    lower_sh = pl.min_horizontal("open", "close") - pl.col("low")
    not_barefoot_yin = ~((body_pct <= -0.015) & (lower_sh <= 0.15 * rng))
    not_break_prev_low = pl.col("low") >= pl.col("_prev_low") * 0.995
    macd_brake = (pl.col("_macd_d") > 0) | (pl.col("_macd_d") >= pl.col("_macd_d_prev") * 1.05)
    not_steep_bear = ~(
        (pl.col("_ma5") < pl.col("_ma10"))
        & (pl.col("_ma10") < pl.col("_ma20"))
        & (pl.col("_ma5") < pl.col("_ma20") * 0.97)
        & (pl.col("close") < pl.col("_ma5"))
    )

    lim_up = (
        pl.col("consecutive_limit_ups").fill_null(0) == 0
        if "consecutive_limit_ups" in today.columns
        else pl.lit(True)
    )
    lim_dn = (
        pl.col("consecutive_limit_downs").fill_null(0) == 0
        if "consecutive_limit_downs" in today.columns
        else pl.lit(True)
    )

    retr20 = (pl.col("_high20") - pl.col("close")) / pl.col("_high20")
    dist_sup_a = pl.min_horizontal(
        (pl.col("close") / pl.col("_ma20") - 1.0).abs(),
        (pl.col("close") / pl.col("_ma60") - 1.0).abs(),
        (pl.col("close") / pl.col("_low60") - 1.0).abs(),
    )
    trend_ok = (pl.col("_ma20") >= pl.col("_ma20_5ago") * 0.99) | (
        pl.col("_ma60") >= pl.col("_ma60_10ago") * 0.995
    )
    is_mode_a = trend_ok & (dist_sup_a <= support_band) & retr20.is_between(retr20_min, retr20_max)

    neg5 = (pl.col("_ma5") - pl.col("close")) / pl.col("_ma5")
    pos60 = (pl.col("close") - pl.col("_low60")) / (pl.col("_high60") - pl.col("_low60")).clip(
        lower_bound=1e-9
    )
    dist_sup_b = pl.min_horizontal(
        (pl.col("close") / pl.col("_ma120") - 1.0).abs(),
        (pl.col("close") / pl.col("_low60") - 1.0).abs(),
    )
    is_mode_b = (
        (neg5 >= 0.04)
        & (pos60 <= pos60_max)
        & retr20.is_between(0.1, 0.3)
        & (dist_sup_b <= 0.05)
    )

    if mode_scope == "A":
        mode_ok = is_mode_a
    elif mode_scope == "B":
        mode_ok = is_mode_b
    else:
        mode_ok = is_mode_a | is_mode_b

    amount_bound = pl.col("amount")
    if {"raw_low", "volume"}.issubset(today.columns):
        raw_low = pl.col("raw_low").cast(pl.Float64)
        volume = pl.col("volume").cast(pl.Float64)
        amount_bound = (
            pl.when(amount_bound.is_finite() & (amount_bound >= 0))
            .then(amount_bound)
            .when(raw_low.is_finite() & (raw_low > 0) & volume.is_finite() & (volume > 0))
            .then(raw_low * volume * 100.0)
            .otherwise(None)
        )

    amt_ok = (
        amount_bound.is_finite() & (amount_bound >= min_amt)
        if min_amt > 0
        else pl.lit(True)
    )

    filtered = today.filter(
        (pl.col("_bars_cnt") >= 60)
        & amt_ok
        & pl.col("change_pct").is_between(ret_min, ret_max)
        & lim_up
        & lim_dn
        & pl.col("_ma5").is_finite()
        & pl.col("_ma20").is_finite()
        & pl.col("_ma60").is_finite()
        & pl.col("_macd_d_prev").is_finite()
        & not_barefoot_yin
        & not_break_prev_low
        & macd_brake
        & not_steep_bear
        & mode_ok
    )

    return filtered.with_columns([
        pl.when(is_mode_a).then(pl.lit("A")).otherwise(pl.lit("B")).alias("_candidate_mode"),
        (
            pl.min_horizontal(
                (pl.col("close") / pl.col("_ma60") - 1.0).abs(),
                (pl.col("close") / pl.col("_ma120") - 1.0).abs(),
                (pl.col("close") / pl.col("_low60") - 1.0).abs(),
            )
            <= support_band
        ).alias("_near_deep_sup"),
    ])


def preselect_symbols(daily: pl.DataFrame, params: dict) -> list[str]:
    """在拉取/聚合 30 分钟 K 线前，先用日线门控缩小全市场标的池。"""
    cand = _daily_candidates_frame(daily, params)
    if cand.is_empty():
        return []
    return cand["symbol"].cast(pl.Utf8).unique().to_list()


def _compute_market_level(daily: pl.DataFrame | None) -> tuple[int, float, int]:
    """依据全市场最新日线计算大盘等级 L1-L4 (返回 level, up_ratio, non_st_limit_down_cnt)。"""
    if daily is None or daily.is_empty() or "date" not in daily.columns:
        return (3, 0.25, 0)
    latest_date = daily["date"].max()
    if (
        "change_pct" not in daily.columns
        and "prev_close" not in daily.columns
        and daily["date"].n_unique() >= 2
        and "symbol" in daily.columns
    ):
        snap_source = daily.sort(["symbol", "date"]).with_columns(
            pl.col("close").cast(pl.Float64).shift(1).over("symbol").alias("prev_close")
        )
        snap = snap_source.filter(pl.col("date") == latest_date)
    else:
        snap = daily.filter(pl.col("date") == latest_date)
    if snap.is_empty():
        return (3, 0.25, 0)

    if "change_pct" not in snap.columns and "prev_close" in snap.columns:
        snap = snap.with_columns(
            pl.when(pl.col("prev_close") > 0)
            .then(pl.col("close") / pl.col("prev_close") - 1.0)
            .otherwise(None)
            .alias("change_pct")
        )

    if "change_pct" in snap.columns:
        valid = snap.filter(pl.col("change_pct").is_finite())
        total = valid.height
        up_cnt = valid.filter(pl.col("change_pct") > 0).height
        up_ratio = up_cnt / total if total > 0 else 0.5
    else:
        up_ratio = 0.5

    if "consecutive_limit_downs" in snap.columns:
        ld_snap = snap.filter(pl.col("consecutive_limit_downs").fill_null(0) >= 1)
        if "name" in ld_snap.columns:
            ld_snap = ld_snap.filter(
                ~pl.col("name")
                .cast(pl.Utf8)
                .fill_null("")
                .str.to_uppercase()
                .str.contains("ST|退")
            )
        limit_down_cnt = ld_snap.height
    else:
        limit_down_cnt = 0

    if up_ratio < 0.12 or limit_down_cnt >= 60:
        return (4, up_ratio, limit_down_cnt)
    if 0.12 <= up_ratio < 0.25 or 25 <= limit_down_cnt < 60:
        return (3, up_ratio, limit_down_cnt)
    if 0.25 <= up_ratio < 0.4:
        return (2, up_ratio, limit_down_cnt)
    return (1, up_ratio, limit_down_cnt)


def _to_30m_bars(df: pl.DataFrame) -> pl.DataFrame:
    """若传入的是 1m 帧则聚合为 30m；若已是 30m 帧则仅标准化时间与排序。"""
    if df.is_empty():
        return df
    ts_expr = pl.col("datetime")
    if df.schema["datetime"].time_zone is not None:
        ts_expr = ts_expr.dt.convert_time_zone("Asia/Shanghai").dt.replace_time_zone(None)
    work = df.with_columns(ts_expr.cast(pl.Datetime("us")).alias("datetime"))
    cutoff = datetime.now(timezone(timedelta(hours=8))).replace(
        tzinfo=None, second=0, microsecond=0
    )

    t = pl.col("datetime").dt.time()
    work = work.filter(
        t.is_between(time(9, 30), time(11, 30)) | t.is_between(time(13, 0), time(15, 0))
    )
    if work.is_empty():
        return work

    max_per_day = (
        work.group_by(["symbol", pl.col("datetime").dt.date()])
        .agg(pl.len().alias("n"))["n"]
        .max()
    )
    if max_per_day is not None and max_per_day <= 10:
        return (
            work.filter(pl.col("datetime") <= cutoff)
            .unique(subset=["symbol", "datetime"], keep="last")
            .sort(["symbol", "datetime"])
        )

    work = work.filter(pl.col("datetime") < cutoff) if work["datetime"].max() > cutoff else work
    mins = pl.col("datetime").dt.hour().cast(pl.Int32) * 60 + pl.col("datetime").dt.minute().cast(
        pl.Int32
    )
    bucket_min = (
        pl.when(mins <= 600).then(600)
        .when(mins <= 630).then(630)
        .when(mins <= 660).then(660)
        .when(mins <= 690).then(690)
        .when(mins <= 810).then(810)
        .when(mins <= 840).then(840)
        .when(mins <= 870).then(870)
        .otherwise(900)
    )
    work = work.with_columns(
        (pl.col("datetime").dt.date().cast(pl.Datetime("us")) + pl.duration(minutes=bucket_min)).alias("_bdt")
    ).sort(["symbol", "datetime"])

    return (
        work.group_by(["symbol", "_bdt"])
        .agg([
            pl.col("open").cast(pl.Float64).first().alias("open"),
            pl.col("high").cast(pl.Float64).max().alias("high"),
            pl.col("low").cast(pl.Float64).min().alias("low"),
            pl.col("close").cast(pl.Float64).last().alias("close"),
            pl.col("volume").cast(pl.Float64).sum().alias("volume"),
            (
                pl.col("amount").cast(pl.Float64).sum()
                if "amount" in work.columns
                else pl.lit(None, dtype=pl.Float64)
            ).alias("amount"),
        ])
        .rename({"_bdt": "datetime"})
        .filter(pl.col("datetime") <= cutoff)
        .sort(["symbol", "datetime"])
    )


def _ema_series(values: list[float], span: int) -> list[float]:
    if not values:
        return []
    alpha = 2.0 / (span + 1.0)
    out = [values[0]]
    cur = values[0]
    for v in values[1:]:
        cur = alpha * v + (1.0 - alpha) * cur
        out.append(cur)
    return out


def _macd_30m(closes: list[float]) -> tuple[list[float], list[float], list[float]]:
    e12 = _ema_series(closes, 12)
    e26 = _ema_series(closes, 26)
    dif = [a - b for a, b in zip(e12, e26, strict=True)]
    dea = _ema_series(dif, 9)
    hist = [(d - a) * 2.0 for d, a in zip(dif, dea, strict=True)]
    return (dif, dea, hist)


def _has_bottom_divergence(
    lows: list[float], hists: list[float], end: int, win: int = 40
) -> bool:
    lo = max(2, end - win)
    troughs: list[int] = []
    for i in range(lo + 1, end):
        if hists[i] < 0 and hists[i] < hists[i - 1] and hists[i] <= hists[i + 1]:
            troughs.append(i)
    if len(troughs) < 2:
        return False
    i, j = troughs[-2], troughs[-1]
    return lows[j] <= lows[i] * 1.002 and hists[j] > hists[i]


def filter_minute_history(
    df: pl.DataFrame,
    params: dict,
    *,
    daily: pl.DataFrame | None = None,
    as_of: date | None = None,
) -> pl.DataFrame:
    """多日 30 分钟 K 线 + 日线门控筛选，返回符合条件且通过盈亏比门槛的 Top 标的。"""
    empty = pl.DataFrame(schema=_EMPTY_SCHEMA)
    if df.is_empty() or daily is None or daily.is_empty():
        return empty
    if not {"symbol", "datetime", "open", "high", "low", "close", "volume"}.issubset(df.columns):
        raise ValueError("30分钟K线缺少必需列 (symbol/datetime/open/high/low/close/volume)")

    bars_30m = _to_30m_bars(df)
    if bars_30m.is_empty():
        return empty
    target_date = as_of if as_of is not None else daily["date"].max()
    confirmation_time = datetime.combine(target_date, time(14, 30))
    bars_30m = bars_30m.filter(pl.col("datetime").dt.date() <= target_date)

    policy = _normalize_policy(params.get("market_regime_policy", "自适应收紧"))
    stop_mode = _normalize_stop_mode(params.get("stop_mode", "近10根30m低点"))
    vol_lo = float(params.get("vol_ratio_min", 1.1))
    vol_hi = float(params.get("vol_ratio_max", 2.5))
    base_rr = float(params.get("min_rr_ratio", 1.2))
    tp1_cap_a = max(float(params.get("tp1_cap_a_pct", 4.5)) / 100.0, 0.025)
    max_stop_pct = float(params.get("max_stop_pct", 4.5)) / 100.0
    top_n = max(1, int(params.get("top_n", 5)))

    market_lv, _up_ratio, _ld_cnt = _compute_market_level(daily)
    lv_label = f"L{market_lv}"

    cand = _daily_candidates_frame(daily, params)
    if cand.is_empty():
        return empty

    daily_map = {
        str(row["symbol"]): row
        for row in cand.select([
            "symbol", "change_pct", "_ma5", "_high20", "_candidate_mode", "_near_deep_sup"
        ]).iter_rows(named=True)
    }

    bars_30m = bars_30m.filter(pl.col("symbol").is_in(list(daily_map)))

    hits: list[dict] = []
    for key, frame in bars_30m.partition_by("symbol", as_dict=True).items():
        sym = str(key[0])
        rows = frame.sort("datetime").to_dicts()
        if len(rows) < 20:
            continue

        pos = next(
            (idx for idx, row in enumerate(rows) if row["datetime"] == confirmation_time),
            None,
        )
        if pos is None or pos < 12:
            continue

        closes = [float(r["close"]) for r in rows]
        opens = [float(r["open"]) for r in rows]
        highs = [float(r["high"]) for r in rows]
        lows = [float(r["low"]) for r in rows]
        vols = [float(r["volume"] or 0.0) for r in rows]

        latest_idx = len(rows) - 1
        entry = closes[latest_idx]
        if latest_idx > pos and closes[pos] > 0 and (entry / closes[pos] - 1.0) < -0.015:
            continue

        dif, dea, hist = _macd_30m(closes)
        if not (dif[pos] < 0 and dea[pos] < 0):
            continue
        water_up = ((hist[pos] > hist[pos - 1] > hist[pos - 2]) and hist[pos] < 0) or (
            hist[pos] > 0
        )
        if not water_up:
            continue
        if not (lows[pos] > lows[pos - 1] * 0.997 and lows[pos - 1] > lows[pos - 2] * 0.997):
            continue
        if closes[pos] <= closes[pos - 2]:
            continue
        bullish = (closes[pos] > opens[pos]) or (
            min(opens[pos], closes[pos]) - lows[pos] > abs(closes[pos] - opens[pos])
        )
        if not bullish:
            continue

        ma5_30 = sum(closes[pos - 4 : pos + 1]) / 5.0
        if closes[pos] < ma5_30:
            continue

        avg_prev_vol = sum(vols[pos - 3 : pos]) / 3.0
        if avg_prev_vol <= 0:
            continue
        vr = vols[pos] / avg_prev_vol
        if not (vol_lo <= vr <= vol_hi):
            continue
        if highs[pos] - closes[pos] >= abs(closes[pos] - opens[pos]) * 1.2:
            continue

        dinfo = daily_map.get(sym)
        mode = str(dinfo["_candidate_mode"]) if dinfo else "A"
        if mode == "B":
            tail_v = vols[max(0, pos - 23) : pos + 1]
            panic = False
            for k in range(max(0, len(tail_v) - 9), len(tail_v)):
                base_win = tail_v[max(0, k - 8) : k]
                if base_win and tail_v[k] > 2.0 * (sum(base_win) / len(base_win)):
                    panic = True
                    break
            if not panic:
                continue

        if stop_mode == "bar7":
            raw_stop = lows[pos] * 0.99
        else:
            raw_stop = min(lows[max(0, pos - 9) : pos + 1]) * 0.99
        floor_stop = entry * 0.985
        stop_loss = min(raw_stop, floor_stop)
        if stop_loss >= entry or entry <= 0:
            continue
        stop_pct = (entry - stop_loss) / entry
        if stop_pct < 0.01 or stop_pct > max_stop_pct:
            continue

        if mode == "A":
            base_tp1 = entry * 1.025
            cap_tp1 = entry * (1.0 + tp1_cap_a)
            if dinfo and dinfo["_high20"]:
                drop_20 = max(0.0, float(dinfo["_high20"]) - entry)
                retr_level = entry + 0.382 * drop_20
                raw_tp1 = max(retr_level, base_tp1)
            else:
                raw_tp1 = base_tp1
            tp1 = min(raw_tp1, cap_tp1)
            ma60_30 = sum(closes[max(0, pos - 59) : pos + 1]) / min(60, pos + 1)
            tp2 = max(ma60_30, entry * 1.04, tp1 * 1.015)
        else:
            if dinfo and dinfo["_ma5"]:
                ma5_d = float(dinfo["_ma5"])
                tp1 = min(ma5_d if ma5_d > entry else entry * 1.03, entry * 1.03)
            else:
                tp1 = entry * 1.03
            ma60_30 = sum(closes[max(0, pos - 59) : pos + 1]) / min(60, pos + 1)
            tp2 = max(ma60_30, entry * 1.05)

        if (tp1 - entry) / entry < 0.015:
            continue

        rr = (tp1 - entry) / (entry - stop_loss)
        has_div = _has_bottom_divergence(lows, hist, pos, win=40)

        if policy == "off":
            need_rr = base_rr
        elif policy == "strict":
            if market_lv == 4:
                if not (dinfo and float(dinfo.get("change_pct") or 0.0) > 0 and has_div):
                    continue
                need_rr = base_rr
            elif market_lv == 3:
                if mode == "B":
                    continue
                if not has_div:
                    continue
                need_rr = max(base_rr, 2.0)
            elif market_lv == 2:
                need_rr = max(base_rr, 1.8) if mode == "A" else base_rr
            else:
                need_rr = base_rr
        else:
            if market_lv >= 3:
                need_rr = max(base_rr, 1.8) if mode == "B" else max(base_rr, 1.5)
            elif market_lv == 2:
                need_rr = max(base_rr, 1.45)
            else:
                need_rr = base_rr

        if rr < need_rr:
            continue

        score = 0.0
        if has_div:
            score += 30.0
        if dinfo and dinfo.get("_near_deep_sup"):
            score += 25.0
        elif not dinfo:
            score += 15.0
        score += 10.0
        if vr >= vol_lo and closes[pos] > closes[max(0, pos - 3)]:
            score += 15.0
        score += {1: 10.0, 2: 8.0, 3: 4.0, 4: 0.0}.get(market_lv, 0.0)
        if not has_div and score >= 75.0:
            score = 74.0

        if has_div and score >= 75.0:
            grade = "S"
        elif score >= 50.0:
            grade = "A"
        else:
            grade = "B"

        if policy == "strict" and market_lv == 3 and grade != "S":
            continue
        if policy == "strict" and market_lv == 2 and mode == "B" and grade != "S":
            continue

        risk_budget = 0.008 if mode == "A" else 0.005
        mode_cap_map = {
            (1, "A"): 0.2,
            (2, "A"): 0.15,
            (3, "A"): 0.1,
            (4, "A"): 0.05,
            (1, "B"): 0.1,
            (2, "B"): 0.08,
            (3, "B"): 0.05,
            (4, "B"): 0.05,
        }
        mode_cap = mode_cap_map.get((market_lv, mode), 0.1)
        suggested_pos = min(mode_cap, risk_budget / stop_pct)
        if suggested_pos < 0.02:
            continue

        sort_score = score + (0.01 if mode == "A" else 0.0)
        hits.append({
            "symbol": sym,
            "close": round(entry, 4),
            "last_datetime": rows[latest_idx]["datetime"],
            "signal_score": round(sort_score, 2),
            "mode": mode,
            "grade": grade,
            "market_level": lv_label,
            "stop_loss": round(stop_loss, 4),
            "stop_pct": round(stop_pct * 100.0, 2),
            "tp1": round(tp1, 4),
            "tp2": round(tp2, 4),
            "rr_ratio": round(rr, 2),
            "suggested_pos_pct": round(suggested_pos * 100.0, 1),
            "has_divergence": bool(has_div),
            "vol_ratio_30m": round(vr, 2),
        })

    if not hits:
        return empty
    hits.sort(key=lambda r: (r["signal_score"], r["rr_ratio"]), reverse=True)
    hits = hits[:3] if policy == "strict" and market_lv == 4 else hits[:top_n]
    return pl.DataFrame(hits, schema=_EMPTY_SCHEMA)
