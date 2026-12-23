"""缠论买卖点 — 严格因果 K线包含→分型→笔→中枢→MACD背驰 矩阵策略。"""

import numpy as np
from _tech_helpers import (
    SWING_SCORING,
    SWING_SCORING_DIRECTIONS,
    TECH_BASIC_FILTER_STOCK,
    market_breadth_above_ma,
)

from app.backtest.matrix import (
    MarketDataMatrix,
    SignalMatrix,
    make_signal_matrix,
    matrix_feature,
)

META = {
    "id": "chanlun_trading",
    "name": "缠论买卖点",
    "description": "严格因果缠论K线包含→分型→笔→中枢→MACD背驰，按一买/二买/三买建仓，一卖/二卖/三卖及顶分型破位离场",
    "tags": ["缠论", "买卖点", "分型", "中枢", "背驰"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_STOCK,
    "params": [
        {"id": "enable_buy1", "label": "启用一买(底背驰)", "type": "bool", "default": True},
        {"id": "enable_buy2", "label": "启用二买(不破前低)", "type": "bool", "default": True},
        {"id": "enable_buy3", "label": "启用三买(回踩中枢)", "type": "bool", "default": True},
        {
            "id": "min_bi_bars",
            "label": "成笔最小合并K线数",
            "type": "int",
            "default": 4,
            "min": 3,
            "max": 8,
            "step": 1,
        },
        {
            "id": "divergence_ratio",
            "label": "背驰MACD面积比上限",
            "type": "float",
            "default": 0.85,
            "min": 0.4,
            "max": 1.0,
            "step": 0.05,
        },
        {
            "id": "zhongshu_tolerance_pct",
            "label": "三买回踩中枢容差%",
            "type": "float",
            "default": 0.5,
            "min": 0.0,
            "max": 3.0,
            "step": 0.5,
        },
        {
            "id": "vol_ratio_min",
            "label": "确认日最低量比",
            "type": "float",
            "default": 0.8,
            "min": 0.0,
            "max": 3.0,
            "step": 0.1,
        },
        {"id": "use_market_regime", "label": "启用市场宽度过滤", "type": "bool", "default": True},
        {
            "id": "market_breadth_min",
            "label": "站上MA20占比下限",
            "type": "float",
            "default": 0.40,
            "min": 0.0,
            "max": 0.9,
            "step": 0.05,
        },
    ],
    "scoring": SWING_SCORING,
    "scoring_directions": SWING_SCORING_DIRECTIONS,
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "regime_label": "稳健策略",
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = [
    "signal_chanlun_buy1",
    "signal_chanlun_buy2",
    "signal_chanlun_buy3",
]
EXIT_SIGNALS = [
    "signal_chanlun_sell1",
    "signal_chanlun_sell2",
    "signal_chanlun_sell3",
    "signal_chanlun_top_break",
]
STOP_LOSS = -0.08
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 30


class ChanlunTradingMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"open", "high", "low", "close", "volume"})

    def required_warmup_bars(self, params: dict) -> int:
        return max(90, int(params.get("min_bi_bars", 4)) * 20)

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        n_time, n_assets = market.shape
        entry_ids = ("signal_chanlun_buy1", "signal_chanlun_buy2", "signal_chanlun_buy3")
        exit_ids = (
            "signal_chanlun_sell1",
            "signal_chanlun_sell2",
            "signal_chanlun_sell3",
            "signal_chanlun_top_break",
        )
        if n_time == 0 or n_assets == 0:
            return make_signal_matrix(
                market.shape,
                entry_signal_ids=entry_ids,
                exit_signal_ids=exit_ids,
            )

        enable_buy1 = bool(params.get("enable_buy1", True))
        enable_buy2 = bool(params.get("enable_buy2", True))
        enable_buy3 = bool(params.get("enable_buy3", True))
        min_bi_bars = max(3, int(params.get("min_bi_bars", 4)))
        div_ratio = float(params.get("divergence_ratio", 0.85))
        zs_tol = float(params.get("zhongshu_tolerance_pct", 0.5)) / 100.0
        vol_ratio_min = float(params.get("vol_ratio_min", 0.8))

        open_arr = np.asarray(market.open, dtype=np.float64)
        high_arr = np.asarray(market.high, dtype=np.float64)
        low_arr = np.asarray(market.low, dtype=np.float64)
        close_arr = np.asarray(market.close, dtype=np.float64)
        dif_arr = np.asarray(matrix_feature(market, "macd_dif"), dtype=np.float64)
        hist_arr = np.asarray(matrix_feature(market, "macd_hist"), dtype=np.float64)
        ma5_arr = np.asarray(matrix_feature(market, "ma5"), dtype=np.float64)
        ma20_arr = np.asarray(matrix_feature(market, "ma20"), dtype=np.float64)
        vr_arr = np.asarray(matrix_feature(market, "vol_ratio_5d"), dtype=np.float64)
        chg_arr = np.asarray(matrix_feature(market, "change_pct"), dtype=np.float64)
        locked_arr = np.asarray(market.limit_up_locked, dtype=bool)

        entry = np.zeros((n_time, n_assets), dtype=bool)
        exit_ = np.zeros((n_time, n_assets), dtype=bool)
        entry_code = np.full((n_time, n_assets), -1, dtype=np.int16)
        exit_code = np.full((n_time, n_assets), -1, dtype=np.int16)

        # 包含处理后的最近 3 根合并 K 线窗口 (m2 -> m1 -> m0)
        m2_h = np.full(n_assets, np.nan, dtype=np.float64)
        m2_l = np.full(n_assets, np.nan, dtype=np.float64)
        m1_h = np.full(n_assets, np.nan, dtype=np.float64)
        m1_l = np.full(n_assets, np.nan, dtype=np.float64)
        m0_h = np.full(n_assets, np.nan, dtype=np.float64)
        m0_l = np.full(n_assets, np.nan, dtype=np.float64)
        m_count = np.zeros(n_assets, dtype=np.int32)
        m_dir = np.ones(n_assets, dtype=np.int8)

        # 当前活跃笔端点: 0 未定, +1 顶, -1 底
        ext_type = np.zeros(n_assets, dtype=np.int8)
        ext_price = np.full(n_assets, np.nan, dtype=np.float64)
        ext_m_idx = np.full(n_assets, -100000, dtype=np.int32)

        # 最近 4 个笔端点 (p3 -> p2 -> p1 -> p0) 用于构造三笔重叠中枢
        p3 = np.full(n_assets, np.nan, dtype=np.float64)
        p2 = np.full(n_assets, np.nan, dtype=np.float64)
        p1 = np.full(n_assets, np.nan, dtype=np.float64)
        p0 = np.full(n_assets, np.nan, dtype=np.float64)
        pivot_count = np.zeros(n_assets, dtype=np.int32)

        # 上一底/顶端点与对应笔的 MACD 力度
        last_bot_price = np.full(n_assets, np.nan, dtype=np.float64)
        last_top_price = np.full(n_assets, np.nan, dtype=np.float64)
        last_down_area = np.zeros(n_assets, dtype=np.float64)
        last_up_area = np.zeros(n_assets, dtype=np.float64)
        last_min_dif = np.full(n_assets, np.nan, dtype=np.float64)
        last_max_dif = np.full(n_assets, np.nan, dtype=np.float64)
        had_sell1 = np.zeros(n_assets, dtype=bool)

        # 当前笔 MACD 力度累加器
        curr_down_area = np.zeros(n_assets, dtype=np.float64)
        curr_up_area = np.zeros(n_assets, dtype=np.float64)
        curr_min_dif = np.full(n_assets, np.nan, dtype=np.float64)
        curr_max_dif = np.full(n_assets, np.nan, dtype=np.float64)
        prev_dif = np.full(n_assets, np.nan, dtype=np.float64)
        prev_close = np.full(n_assets, np.nan, dtype=np.float64)
        prev_ma20 = np.full(n_assets, np.nan, dtype=np.float64)

        # 活跃中枢区间 [hub_zd, hub_zg]
        hub_zg = np.full(n_assets, np.nan, dtype=np.float64)
        hub_zd = np.full(n_assets, np.nan, dtype=np.float64)
        hub_valid = np.zeros(n_assets, dtype=bool)

        for t in range(n_time):
            o_t = open_arr[t]
            h_t = high_arr[t]
            l_t = low_arr[t]
            c_t = close_arr[t]
            dif_t = dif_arr[t]
            hist_t = hist_arr[t]
            ma5_t = ma5_arr[t]
            ma20_t = ma20_arr[t]
            vr_t = vr_arr[t]
            chg_t = chg_arr[t]
            locked_t = locked_arr[t]

            valid = (
                np.isfinite(o_t)
                & np.isfinite(h_t)
                & np.isfinite(l_t)
                & np.isfinite(c_t)
                & (h_t > 0.0)
                & (l_t > 0.0)
                & (c_t > 0.0)
            )
            if not np.any(valid):
                continue

            # MACD 力度累加 (严格当日因果)
            hist_fin = np.isfinite(hist_t)
            neg_hist = np.where(valid & hist_fin & (hist_t < 0.0), -hist_t, 0.0)
            pos_hist = np.where(valid & hist_fin & (hist_t > 0.0), hist_t, 0.0)
            curr_down_area += neg_hist
            curr_up_area += pos_hist

            dif_fin = valid & np.isfinite(dif_t)
            curr_min_dif = np.where(dif_fin, np.fmin(curr_min_dif, dif_t), curr_min_dif)
            curr_max_dif = np.where(dif_fin, np.fmax(curr_max_dif, dif_t), curr_max_dif)
            dif_safe = np.where(dif_fin, dif_t, np.nan)

            # K 线包含处理
            first = valid & (m_count == 0)
            sub = valid & (m_count > 0)

            incl = sub & (((h_t <= m0_h) & (l_t >= m0_l)) | ((h_t >= m0_h) & (l_t <= m0_l)))
            non_incl = sub & (~incl)

            # 首次有效 K 线初始化
            if np.any(first):
                m0_h = np.where(first, h_t, m0_h)
                m0_l = np.where(first, l_t, m0_l)
                m_count = np.where(first, 1, m_count)

            # 包含合并: 向上取高高, 向下取低低
            if np.any(incl):
                up_incl = incl & (m_dir >= 0)
                dn_incl = incl & (m_dir < 0)
                m0_h = np.where(up_incl, np.maximum(m0_h, h_t), m0_h)
                m0_l = np.where(up_incl, np.maximum(m0_l, l_t), m0_l)
                m0_h = np.where(dn_incl, np.minimum(m0_h, h_t), m0_h)
                m0_l = np.where(dn_incl, np.minimum(m0_l, l_t), m0_l)

            # 非包含: 窗口右移并更新合并方向
            if np.any(non_incl):
                dir_up = non_incl & (h_t > m0_h)
                dir_dn = non_incl & (h_t <= m0_h) & (l_t < m0_l)
                m_dir = np.where(dir_up, 1, np.where(dir_dn, -1, m_dir))

                m2_h = np.where(non_incl, m1_h, m2_h)
                m2_l = np.where(non_incl, m1_l, m2_l)
                m1_h = np.where(non_incl, m0_h, m1_h)
                m1_l = np.where(non_incl, m0_l, m1_l)
                m0_h = np.where(non_incl, h_t, m0_h)
                m0_l = np.where(non_incl, l_t, m0_l)
                m_count = np.where(non_incl, m_count + 1, m_count)

            # 分型右侧确认: 当日确认 m1 为顶/底分型
            has3 = non_incl & (m_count >= 3)
            is_bot_fx = (
                has3
                & (m1_l < m2_l)
                & (m1_l < m0_l)
                & (m1_h < m2_h)
                & (m1_h < m0_h)
            )
            is_top_fx = (
                has3
                & (m1_h > m2_h)
                & (m1_h > m0_h)
                & (m1_l > m2_l)
                & (m1_l > m0_l)
            )

            # 严格因果的结构破位: 下穿 MA20*0.97 或跌破前底分型低点
            ma20_cross_down = (
                valid
                & np.isfinite(ma20_t)
                & np.isfinite(prev_close)
                & np.isfinite(prev_ma20)
                & (c_t < ma20_t * 0.97)
                & (prev_close >= prev_ma20 * 0.97)
            )
            bot_break = (
                valid
                & np.isfinite(last_bot_price)
                & np.isfinite(prev_close)
                & (c_t < last_bot_price * 0.98)
                & (prev_close >= last_bot_price * 0.98)
            )

            if np.any(is_bot_fx) or np.any(is_top_fx) or np.any(ma20_cross_down) or np.any(bot_break):
                fx_idx = m_count - 1

                # --- 底分型: 新底笔 / 同向底延伸 / 首次初始化 ---
                new_bot = (
                    is_bot_fx
                    & (ext_type == 1)
                    & ((fx_idx - ext_m_idx) >= min_bi_bars)
                    & (m1_l < ext_price)
                )
                ext_bot = is_bot_fx & (ext_type == -1) & (m1_l < ext_price)
                init_bot = is_bot_fx & (ext_type == 0)

                if np.any(new_bot):
                    old_bot = last_bot_price
                    old_down_area = last_down_area
                    old_min_dif = last_min_dif
                    prev_top = ext_price

                    not_locked = ~locked_t
                    candle_ok = (
                        (c_t > o_t)
                        & (c_t >= m1_h * 0.995)
                        & np.isfinite(chg_t)
                        & (chg_t > -0.02)
                        & (chg_t < 0.095)
                    )
                    if vol_ratio_min <= 0.0:
                        vol_ok = True
                    else:
                        vol_ok = np.isfinite(vr_t) & (vr_t >= vol_ratio_min)
                    base_buy = new_bot & not_locked & candle_ok & vol_ok

                    buy3 = (
                        enable_buy3
                        & base_buy
                        & hub_valid
                        & (prev_top > hub_zg * 1.01)
                        & (m1_l >= hub_zg * (1.0 - zs_tol))
                        & (c_t > hub_zg)
                        & np.isfinite(ma20_t)
                        & (c_t > ma20_t)
                    )
                    buy2 = (
                        enable_buy2
                        & base_buy
                        & np.isfinite(old_bot)
                        & (m1_l > old_bot)
                        & (prev_top > old_bot * 1.04)
                        & (m1_l <= prev_top * 0.97)
                        & (
                            (np.isfinite(ma5_t) & (c_t > ma5_t))
                            | (np.isfinite(dif_t) & np.isfinite(prev_dif) & (dif_t > prev_dif))
                        )
                    )
                    buy1 = (
                        enable_buy1
                        & base_buy
                        & np.isfinite(old_bot)
                        & (m1_l < old_bot)
                        & np.isfinite(dif_t)
                        & (dif_t < 0.0)
                        & (old_down_area > 0.0)
                        & (
                            (curr_down_area < old_down_area * div_ratio)
                            | (np.isfinite(old_min_dif) & np.isfinite(curr_min_dif) & (curr_min_dif > old_min_dif))
                        )
                        & ((~hub_valid) | (m1_l < hub_zd))
                    )

                    b_code = np.where(
                        buy3,
                        2,
                        np.where(buy2, 1, np.where(buy1, 0, -1)),
                    ).astype(np.int16)
                    b_hit = b_code >= 0
                    if np.any(b_hit):
                        entry[t] = np.where(b_hit, True, entry[t])
                        entry_code[t] = np.where(b_hit, b_code, entry_code[t])

                    # 更新笔端点与历史底
                    p3 = np.where(new_bot, p2, p3)
                    p2 = np.where(new_bot, p1, p2)
                    p1 = np.where(new_bot, p0, p1)
                    p0 = np.where(new_bot, m1_l, p0)
                    pivot_count = np.where(new_bot, pivot_count + 1, pivot_count)
                    last_bot_price = np.where(new_bot, m1_l, last_bot_price)
                    last_down_area = np.where(new_bot, curr_down_area, last_down_area)
                    last_min_dif = np.where(new_bot, curr_min_dif, last_min_dif)
                    ext_type = np.where(new_bot, -1, ext_type)
                    ext_price = np.where(new_bot, m1_l, ext_price)
                    ext_m_idx = np.where(new_bot, fx_idx, ext_m_idx)
                    curr_up_area = np.where(new_bot, 0.0, curr_up_area)
                    curr_max_dif = np.where(new_bot, dif_safe, curr_max_dif)

                if np.any(ext_bot):
                    ext_price = np.where(ext_bot, m1_l, ext_price)
                    ext_m_idx = np.where(ext_bot, fx_idx, ext_m_idx)
                    p0 = np.where(ext_bot, m1_l, p0)
                    last_bot_price = np.where(ext_bot, m1_l, last_bot_price)
                    last_down_area = np.where(ext_bot, curr_down_area, last_down_area)
                    last_min_dif = np.where(ext_bot, np.fmin(last_min_dif, curr_min_dif), last_min_dif)

                if np.any(init_bot):
                    ext_type = np.where(init_bot, -1, ext_type)
                    ext_price = np.where(init_bot, m1_l, ext_price)
                    ext_m_idx = np.where(init_bot, fx_idx, ext_m_idx)
                    p0 = np.where(init_bot, m1_l, p0)
                    pivot_count = np.where(init_bot, 1, pivot_count)
                    last_bot_price = np.where(init_bot, m1_l, last_bot_price)
                    last_down_area = np.where(init_bot, curr_down_area, last_down_area)
                    last_min_dif = np.where(init_bot, curr_min_dif, last_min_dif)

                # --- 顶分型: 新顶笔 / 同向顶延伸 / 首次初始化 ---
                new_top = (
                    is_top_fx
                    & (ext_type == -1)
                    & ((fx_idx - ext_m_idx) >= min_bi_bars)
                    & (m1_h > ext_price)
                )
                ext_top = is_top_fx & (ext_type == 1) & (m1_h > ext_price)
                init_top = is_top_fx & (ext_type == 0)

                top_break = ma20_cross_down | (is_top_fx & bot_break)

                if np.any(new_top) or np.any(top_break):
                    old_top = last_top_price
                    old_up_area = last_up_area
                    old_max_dif = last_max_dif
                    prev_bot = ext_price

                    weak_candle = (c_t < o_t) | (np.isfinite(ma5_t) & (c_t < ma5_t))
                    sell3 = (
                        new_top
                        & hub_valid
                        & (prev_bot < hub_zd * 0.99)
                        & (m1_h <= hub_zd * (1.0 + zs_tol))
                    )
                    sell1 = (
                        new_top
                        & np.isfinite(old_top)
                        & (m1_h > old_top)
                        & (old_up_area > 0.0)
                        & (
                            (curr_up_area < old_up_area * div_ratio)
                            | (np.isfinite(old_max_dif) & np.isfinite(curr_max_dif) & (curr_max_dif < old_max_dif))
                        )
                        & weak_candle
                    )
                    # 真二卖: 仅在已出现一卖 (顶背驰) 后反抽不过前高, 或顶分型失守 MA20 时成立
                    sell2 = (
                        new_top
                        & np.isfinite(old_top)
                        & (m1_h < old_top)
                        & (had_sell1 | (np.isfinite(ma20_t) & (c_t < ma20_t)))
                        & weak_candle
                    )

                    s_code = np.where(
                        sell3,
                        2,
                        np.where(sell1, 0, np.where(sell2, 1, np.where(top_break, 3, -1))),
                    ).astype(np.int16)
                    s_hit = s_code >= 0
                    if np.any(s_hit):
                        exit_[t] = np.where(s_hit, True, exit_[t])
                        exit_code[t] = np.where(s_hit, s_code, exit_code[t])

                    if np.any(new_top):
                        had_sell1 = np.where(new_top, sell1, had_sell1)

                if np.any(new_top):
                    p3 = np.where(new_top, p2, p3)
                    p2 = np.where(new_top, p1, p2)
                    p1 = np.where(new_top, p0, p1)
                    p0 = np.where(new_top, m1_h, p0)
                    pivot_count = np.where(new_top, pivot_count + 1, pivot_count)
                    last_top_price = np.where(new_top, m1_h, last_top_price)
                    last_up_area = np.where(new_top, curr_up_area, last_up_area)
                    last_max_dif = np.where(new_top, curr_max_dif, last_max_dif)
                    ext_type = np.where(new_top, 1, ext_type)
                    ext_price = np.where(new_top, m1_h, ext_price)
                    ext_m_idx = np.where(new_top, fx_idx, ext_m_idx)
                    curr_down_area = np.where(new_top, 0.0, curr_down_area)
                    curr_min_dif = np.where(new_top, dif_safe, curr_min_dif)

                if np.any(ext_top):
                    ext_price = np.where(ext_top, m1_h, ext_price)
                    ext_m_idx = np.where(ext_top, fx_idx, ext_m_idx)
                    p0 = np.where(ext_top, m1_h, p0)
                    last_top_price = np.where(ext_top, m1_h, last_top_price)
                    last_up_area = np.where(ext_top, curr_up_area, last_up_area)
                    last_max_dif = np.where(ext_top, np.fmax(last_max_dif, curr_max_dif), last_max_dif)

                if np.any(init_top):
                    ext_type = np.where(init_top, 1, ext_type)
                    ext_price = np.where(init_top, m1_h, ext_price)
                    ext_m_idx = np.where(init_top, fx_idx, ext_m_idx)
                    p0 = np.where(init_top, m1_h, p0)
                    pivot_count = np.where(init_top, 1, pivot_count)
                    last_top_price = np.where(init_top, m1_h, last_top_price)
                    last_up_area = np.where(init_top, curr_up_area, last_up_area)
                    last_max_dif = np.where(init_top, curr_max_dif, last_max_dif)

                # --- 中枢更新: 最近三笔重叠区间 [ZD, ZG] ---
                pivot_upd = (new_bot | new_top) & (pivot_count >= 4)
                if np.any(pivot_upd):
                    s1_hi = np.maximum(p3, p2)
                    s1_lo = np.minimum(p3, p2)
                    s2_hi = np.maximum(p2, p1)
                    s2_lo = np.minimum(p2, p1)
                    s3_hi = np.maximum(p1, p0)
                    s3_lo = np.minimum(p1, p0)
                    cand_zg = np.minimum(np.minimum(s1_hi, s2_hi), s3_hi)
                    cand_zd = np.maximum(np.maximum(s1_lo, s2_lo), s3_lo)
                    valid_hub = (
                        pivot_upd
                        & np.isfinite(cand_zg)
                        & np.isfinite(cand_zd)
                        & (cand_zg > cand_zd)
                    )
                    if np.any(valid_hub):
                        hub_zg = np.where(valid_hub, cand_zg, hub_zg)
                        hub_zd = np.where(valid_hub, cand_zd, hub_zd)
                        hub_valid = np.where(valid_hub, True, hub_valid)

            prev_dif = np.where(dif_fin, dif_t, prev_dif)
            prev_close = np.where(valid, c_t, prev_close)
            prev_ma20 = np.where(valid & np.isfinite(ma20_t), ma20_t, prev_ma20)

        if params.get("use_market_regime", True):
            breadth_ok = market_breadth_above_ma(market, 20) >= float(
                params.get("market_breadth_min", 0.40)
            )
            entry = entry & breadth_ok
            entry_code = np.where(entry, entry_code, -1).astype(np.int16)

        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=entry_code,
            exit_signal_code=exit_code,
            entry_signal_ids=entry_ids,
            exit_signal_ids=exit_ids,
        )


MATRIX_STRATEGY = ChanlunTradingMatrixStrategy()
