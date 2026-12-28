"""共享技术策略因果辅助模块 (供 builtin/*.py 复用)。

只依赖受控白名单模块 (__future__ / numpy / app.backtest.matrix),
并通过 AST 安全校验。所有计算严格逐交易日因果执行, 无未来函数。
"""
from __future__ import annotations

import numpy as np

from app.backtest.matrix import MarketDataMatrix, matrix_feature

TECH_BASIC_FILTER_STOCK: dict = {
    "price_min": 2,
    "price_max": 150,
    "exclude_st": True,
    "exclude_new_days": 60,
    "boards": ["沪主板", "深主板", "创业板", "科创板"],
}

# 适用于 ["stock", "etf"] 通用技术策略: 省略 boards 过滤, 避免误伤 ETF 选股与回测
TECH_BASIC_FILTER_ANY: dict = {
    "price_min": 1,
    "price_max": 200,
    "exclude_st": True,
    "exclude_new_days": 60,
}

SWING_SCORING: dict[str, float] = {
    "log_float_mv": 0.40,
    "turnover_rate": 0.25,
    "annual_vol_20d": 0.20,
    "distance_from_low_60d": 0.15,
}
SWING_SCORING_DIRECTIONS: dict[str, str] = {
    "log_float_mv": "low",
    "turnover_rate": "low",
    "annual_vol_20d": "low",
    "distance_from_low_60d": "low",
}

REVERSAL_SCORING: dict[str, float] = {
    "log_float_mv": 0.40,
    "turnover_rate": 0.30,
    "annual_vol_20d": 0.30,
}
REVERSAL_SCORING_DIRECTIONS: dict[str, str] = {
    "log_float_mv": "low",
    "turnover_rate": "low",
    "annual_vol_20d": "low",
}

ACTIVE_SCORING: dict[str, float] = {
    "log_float_mv": 0.45,
    "distance_from_low_60d": 0.30,
    "annual_vol_20d": 0.25,
}
ACTIVE_SCORING_DIRECTIONS: dict[str, str] = {
    "log_float_mv": "low",
    "distance_from_low_60d": "low",
    "annual_vol_20d": "low",
}


def close_in_upper_third(market: MarketDataMatrix) -> np.ndarray:
    """A flat or malformed bar provides no evidence of a strong close."""
    high = np.asarray(market.high, dtype=np.float64)
    low = np.asarray(market.low, dtype=np.float64)
    close = np.asarray(market.close, dtype=np.float64)
    return (
        np.isfinite(high) & np.isfinite(low) & np.isfinite(close)
        & (high > low) & (low > 0) & (close <= high)
        & (3 * (high - close) <= high - low)
    )


def market_breadth_above_ma(
    market: MarketDataMatrix,
    ma_period: int = 20,
    min_stocks: int = 20,
) -> np.ndarray:
    """计算逐交易日站上 MA 的有效股票占比 (T, 1), 严格当日因果。

    样本不足或停牌时不猜测市场状态: 返回 NaN。小池若无需市场过滤应显式关闭。
    """
    n_time, n_assets = market.shape
    reference = market.watch_market_breadth_ma20
    if reference is not None:
        # On a personal-watch matrix, even a pool of 20+ selected stocks is
        # not a market sample. Only the date-matched, independently observed
        # reference is allowed; never backfill an earlier or future row.
        out = np.full((n_time, 1), np.nan, dtype=np.float64)
        day, above, valid = reference
        if int(ma_period) == 20 and valid >= min_stocks and 0 <= above <= valid:
            for i, label in enumerate(market.timestamp_labels):
                if label[:10] == day:
                    out[i, 0] = above / valid
        return out
    if n_assets < min_stocks or n_time == 0:
        return np.full((n_time, 1), np.nan, dtype=np.float64)
    close = np.asarray(market.close, dtype=np.float64)
    ma = np.asarray(matrix_feature(market, f"ma{int(ma_period)}"), dtype=np.float64)
    valid = np.isfinite(close) & (close > 0.0) & np.isfinite(ma) & (ma > 0.0)
    volume = np.asarray(market.volume, dtype=np.float64)
    valid &= np.isfinite(volume) & (volume > 0.0)
    above = valid & (close > ma)
    valid_cnt = np.sum(valid, axis=1, keepdims=True)
    above_cnt = np.sum(above, axis=1, keepdims=True)
    out = np.full((n_time, 1), np.nan, dtype=np.float64)
    enough = valid_cnt >= min_stocks
    np.divide(above_cnt, valid_cnt, out=out, where=enough)
    return out
