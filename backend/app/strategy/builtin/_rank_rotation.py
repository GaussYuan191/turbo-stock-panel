"""共享截面轮动与排序辅助模块 (供 builtin/vq_*.py 复用)。

只依赖受控白名单模块 (__future__ / datetime / numpy / app.backtest.matrix),
并通过 AST 安全校验。所有截面计算严格逐交易日 (axis=0) 执行, 无未来函数。
"""
from __future__ import annotations

from datetime import date

import numpy as np

from app.backtest.matrix import (
    MarketDataMatrix,
    SignalMatrix,
    active_eval_time_index,
    build_basic_filter_mask,
    make_signal_matrix,
    matrix_feature,
    rank_filter_mask,
)

DEFAULT_BOARDS = ["沪主板", "深主板", "创业板", "科创板"]
MAIN_GEM_BOARDS = ["沪主板", "深主板", "创业板"]
MAIN_BOARDS = ["沪主板", "深主板"]


def vq_basic_filter(
    boards: list[str] | None = None,
    exclude_new_days: int = 60,
) -> dict:
    """显式清空引擎默认价格/市值/成交额下限, 仅保留 ST 与板块规则。"""
    return {
        "price_min": None,
        "price_max": None,
        "market_cap_min": None,
        "market_cap_max": None,
        "float_cap_min": None,
        "float_cap_max": None,
        "amount_min": None,
        "amount_max": None,
        "turnover_min": None,
        "turnover_max": None,
        "exclude_st": True,
        "exclude_new_days": exclude_new_days,
        "boards": list(boards) if boards is not None else list(DEFAULT_BOARDS),
    }


def safe_feature(market: MarketDataMatrix, name: str) -> np.ndarray:
    """读取矩阵特征并广播到 (T, N) float64 数组; 缺列返回全 NaN。"""
    if name in market.fields:
        arr = market.fields[name]
    elif name == "open":
        arr = market.open
    elif name == "high":
        arr = market.high
    elif name == "low":
        arr = market.low
    elif name == "close":
        arr = market.close
    elif name == "volume":
        arr = market.volume
    else:
        try:
            arr = matrix_feature(market, name)
        except ValueError:
            return np.full(market.shape, np.nan, dtype=np.float64)
    out = np.asarray(arr, dtype=np.float64)
    if out.ndim == 1 and out.shape[0] == market.shape[1]:
        return np.broadcast_to(out.reshape(1, -1), market.shape)
    if out.shape == market.shape:
        return out
    return np.full(market.shape, np.nan, dtype=np.float64)


def raw_close_matrix(market: MarketDataMatrix) -> np.ndarray:
    """未复权收盘价矩阵 (缺 raw_close 时回退 close)。"""
    if "raw_close" in market.fields:
        return np.asarray(market.fields["raw_close"], dtype=np.float64)
    return np.asarray(market.close, dtype=np.float64)


def _cap_yi(market: MarketDataMatrix, shares_field: str) -> np.ndarray:
    close = raw_close_matrix(market)
    shares = safe_feature(market, shares_field)
    with np.errstate(invalid="ignore"):
        cap = close * shares / 1e8
    cap[~np.isfinite(cap) | (cap <= 0.0)] = np.nan
    return cap


def total_cap_yi(market: MarketDataMatrix) -> np.ndarray:
    """总市值 (亿元), 非正或缺失返回 NaN。"""
    return _cap_yi(market, "total_shares")


def float_cap_yi(market: MarketDataMatrix) -> np.ndarray:
    """流通市值 (亿元), 非正或缺失返回 NaN。"""
    return _cap_yi(market, "float_shares")


def base_universe_mask(
    market: MarketDataMatrix,
    *,
    boards: list[str] | None = None,
    exclude_st: bool = True,
    basic_filter: dict | None = None,
) -> np.ndarray:
    """在有效行情中先筛选再排名，避免不合格标的挤占买入和保留名额。"""
    close = np.asarray(market.close, dtype=np.float64)
    volume = np.asarray(market.volume, dtype=np.float64)
    mask = np.isfinite(close) & (close > 0.0) & np.isfinite(volume) & (volume > 0.0)
    if basic_filter is not None:
        return mask & rank_filter_mask(market, basic_filter)
    filter_mask = build_basic_filter_mask(
        market,
        {
            "exclude_st": exclude_st,
            "boards": list(boards) if boards is not None else list(DEFAULT_BOARDS),
        },
    )
    return mask & filter_mask


def rebalance_dates_mask(
    labels: tuple[str, ...],
    mode: str = "monthly",
    interval: int = 5,
) -> np.ndarray:
    """按交易日序列生成调仓日布尔掩码。

    支持: daily / weekly / monthly / every_n。
    """
    length = len(labels)
    if length == 0:
        return np.zeros(0, dtype=bool)
    if mode == "daily":
        return np.ones(length, dtype=bool)
    if mode == "every_n":
        step = max(1, int(interval))
        mask = np.zeros(length, dtype=bool)
        mask[::step] = True
        return mask

    mask = np.zeros(length, dtype=bool)
    prev_bucket: tuple[int, int] | None = None
    for idx, label in enumerate(labels):
        day_str = label[:10]
        try:
            dt = date.fromisoformat(day_str)
        except ValueError:
            mask[idx] = True
            continue
        if mode == "weekly":
            iso = dt.isocalendar()
            bucket = (iso[0], iso[1])
        else:
            bucket = (dt.year, dt.month)
        if bucket != prev_bucket:
            mask[idx] = True
            prev_bucket = bucket
    return mask


def _eval_time_range(total_rows: int) -> range:
    """选股单日模式仅计算 target_time 一行; 回测模式计算完整 [0, T)。"""
    t_only = active_eval_time_index()
    if t_only is not None and 0 <= t_only < total_rows:
        return range(t_only, t_only + 1)
    return range(total_rows)


def _row_average_percentiles(vals: np.ndarray, direction: int) -> np.ndarray:
    """对一维有效数组计算平均并列名次百分位 (0, 1], 方向越大越靠前。

    使用向量化 NumPy 边界检测替代纯 Python while 循环，数值结果完全一致。
    """
    count = vals.size
    if count == 0:
        return np.empty(0, dtype=np.float64)
    if count == 1:
        return np.ones(1, dtype=np.float64)
    key = vals if direction >= 0 else -vals
    order = np.argsort(key, kind="stable")
    sorted_key = key[order]
    diff = np.empty(count, dtype=bool)
    diff[0] = True
    diff[1:] = sorted_key[1:] != sorted_key[:-1]
    starts = np.flatnonzero(diff)
    ends = np.empty_like(starts)
    ends[:-1] = starts[1:]
    ends[-1] = count
    group_avg = (starts + 1 + ends) * 0.5
    avg_ranks = np.repeat(group_avg, ends - starts)
    ranks = np.empty(count, dtype=np.float64)
    ranks[order] = avg_ranks
    return ranks / float(count)


def cross_section_percentile(
    values: np.ndarray,
    mask: np.ndarray,
    direction: int = 1,
) -> np.ndarray:
    """逐日截面平均并列名次百分位 (0, 1]; 无效样本保持 NaN。"""
    out = np.full(values.shape, np.nan, dtype=np.float64)
    for t in _eval_time_range(values.shape[0]):
        idx = np.flatnonzero(mask[t] & np.isfinite(values[t]))
        if idx.size == 0:
            continue
        out[t, idx] = _row_average_percentiles(values[t, idx], direction)
    return out


def cross_section_zscore(values: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """逐日截面总体标准分 (std==0 时返回 0.0); 无效样本保持 NaN。"""
    out = np.full(values.shape, np.nan, dtype=np.float64)
    for t in _eval_time_range(values.shape[0]):
        idx = np.flatnonzero(mask[t] & np.isfinite(values[t]))
        if idx.size == 0:
            continue
        row = values[t, idx]
        scale = float(np.max(np.abs(row)))
        if scale == 0.0:
            out[t, idx] = 0.0
            continue
        scaled = row / scale
        center = float(np.mean(scaled))
        spread = float(np.std(scaled, ddof=0))
        out[t, idx] = (scaled - center) / spread if spread > 0.0 else 0.0
    return out


def apply_shortlist_mask(
    eligible: np.ndarray,
    values: np.ndarray,
    direction: int,
    limit: int,
) -> np.ndarray:
    """逐日按指定因子截断前 limit 只股票作为候选短名单。"""
    cap = max(1, int(limit))
    out = np.zeros(eligible.shape, dtype=bool)
    for t in _eval_time_range(eligible.shape[0]):
        idx = np.flatnonzero(eligible[t] & np.isfinite(values[t]))
        if idx.size == 0:
            continue
        if idx.size <= cap:
            out[t, idx] = True
            continue
        key = -values[t, idx] if direction >= 0 else values[t, idx]
        pick = np.argsort(key, kind="stable")[:cap]
        out[t, idx[pick]] = True
    return out


def equal_weight_rank_score(
    eligible: np.ndarray,
    terms: list[tuple[np.ndarray, int]],
) -> np.ndarray:
    """等权百分位合成评分 (0..100, float32); 任一项缺值则剔除。"""
    if not terms:
        return np.full(eligible.shape, np.nan, dtype=np.float32)
    valid = eligible.copy()
    for arr, _ in terms:
        valid &= np.isfinite(arr)
    total = np.zeros(eligible.shape, dtype=np.float64)
    for arr, direction in terms:
        pct = cross_section_percentile(arr, valid, direction)
        total += np.where(np.isfinite(pct), pct, 0.0)
    score = np.full(eligible.shape, np.nan, dtype=np.float32)
    score[valid] = (total[valid] / float(len(terms)) * 100.0).astype(np.float32)
    return score


def zscore_blend_score(
    eligible: np.ndarray,
    terms: list[tuple[np.ndarray, int]],
) -> np.ndarray:
    """按截面 z-score 等权加权后, 再按截面百分位映射到 0..100 (float32)。"""
    valid = eligible.copy()
    for arr, _ in terms:
        valid &= np.isfinite(arr)
    blend = np.zeros(eligible.shape, dtype=np.float64)
    for arr, direction in terms:
        z = cross_section_zscore(arr, valid)
        blend += direction * np.where(np.isfinite(z), z, 0.0)
    raw = np.full(eligible.shape, np.nan, dtype=np.float64)
    raw[valid] = blend[valid]
    pct = cross_section_percentile(raw, valid, 1)
    score = np.full(eligible.shape, np.nan, dtype=np.float32)
    score[valid] = (pct[valid] * 100.0).astype(np.float32)
    return score


def build_rotation_signal_matrix(
    market: MarketDataMatrix,
    eligible: np.ndarray,
    score: np.ndarray,
    *,
    top_n: int,
    keep_n: int,
    rebalance_mode: str = "monthly",
    rebalance_interval: int = 5,
    rebalance_only_entry: bool = False,
    entry_signal_id: str,
    exit_signal_id: str,
) -> SignalMatrix:
    """构造带缓冲带 (top_n 入 / keep_n 留) 与定期调仓的 SignalMatrix。"""
    n_entry = max(1, int(top_n))
    n_keep = max(n_entry, int(keep_n))
    reb_mask = rebalance_dates_mask(
        market.timestamp_labels,
        mode=str(rebalance_mode),
        interval=int(rebalance_interval),
    )

    finite_score = np.asarray(score, dtype=np.float32)
    valid = eligible & np.isfinite(finite_score)
    entry = np.zeros(market.shape, dtype=np.uint8)
    exit_ = np.zeros(market.shape, dtype=np.uint8)

    for t in _eval_time_range(market.shape[0]):
        is_reb = bool(reb_mask[t]) if t < reb_mask.size else True
        idx = np.flatnonzero(valid[t])
        top_entry = np.empty(0, dtype=np.int64)
        top_keep = np.empty(0, dtype=np.int64)
        if idx.size > 0:
            order = np.argsort(-finite_score[t, idx], kind="stable")
            ranked = idx[order]
            top_entry = ranked[:n_entry]
            top_keep = ranked[:n_keep]
        if (is_reb or not rebalance_only_entry) and top_entry.size > 0:
            entry[t, top_entry] = 1
        if is_reb:
            exit_[t, :] = 1
            if top_keep.size > 0:
                exit_[t, top_keep] = 0

    safe_score = np.where(valid, finite_score, np.float32(0.0)).astype(np.float32)

    return make_signal_matrix(
        market.shape,
        entry=entry,
        exit=exit_,
        score=safe_score,
        entry_signal_code=np.where(entry > 0, 0, -1).astype(np.int16),
        exit_signal_code=np.where(exit_ > 0, 0, -1).astype(np.int16),
        entry_signal_ids=(entry_signal_id,),
        exit_signal_ids=(exit_signal_id,),
    )
