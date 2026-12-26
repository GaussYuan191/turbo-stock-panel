"""择强换仓(乌江望月) — 基于复合 RS/RPS、趋势结构、双买点与周度末位淘汰的中低频波段策略。

提取“只做最强 + 止损即换仓 + 无强则空”的核心期望，剥离盘中高频与杠杆。
注：
1. 第一层“申万二级行业主线”在缺少历史行业指数时，个股模式以容量强动量核心池近似；
   ETF 模式直接以行业 ETF 本身作为板块代理（天然含真实历史价格与成交额）。
2. 第四层限售股解禁排雷需配合盘前「今日作战室 → 事件日历」人工核验，不在历史回测中伪造。
3. 账户级阶梯回撤控仓请搭配配套仓位策略「择强阶梯回撤控仓 (up_strong_leader_dd)」使用。
"""
from __future__ import annotations

from datetime import date

import numpy as np
from _rank_rotation import (
    DEFAULT_BOARDS,
    base_universe_mask,
    cross_section_percentile,
    float_cap_yi,
    safe_feature,
)
from _tech_helpers import market_breadth_above_ma

from app.backtest.matrix import (
    MarketDataMatrix,
    SignalMatrix,
    active_eval_time_index,
    make_signal_matrix,
    matrix_feature,
    valid_rolling_max,
    valid_rolling_mean,
    valid_rolling_min,
    valid_shift,
)

META = {
    "id": "strong_leader_rotation",
    "name": "择强换仓(乌江望月)",
    "description": "复合 RS/RPS 择强 + 均线多头与乖离风控 + 排雷否决 + 平台突破/回踩双买点 + 破 MA20/周五末位淘汰",
    "tags": ["择强换仓", "RPS", "动量轮动", "趋势"],
    "asset_types": ["stock", "etf"],
    "timeframes": ["1d"],
    "basic_filter": {
        "price_min": 2,
        "price_max": 300,
        "market_cap_min": None,
        "float_cap_min": 10e8,
        "amount_min": None,
        "exclude_st": True,
        "exclude_new_days": 120,
        "boards": list(DEFAULT_BOARDS),
    },
    "params": [
        {"id": "rps_min", "label": "入场 RPS 下限", "type": "float", "default": 85.0, "min": 60.0, "max": 98.0, "step": 1.0, "group": "择强与流动性"},
        {"id": "min_amount_5d_yi", "label": "个股5日均成交额下限(亿)", "type": "float", "default": 5.0, "min": 0.5, "max": 30.0, "step": 0.5, "group": "择强与流动性"},
        {"id": "min_float_cap_yi", "label": "个股流通市值下限(亿)", "type": "float", "default": 80.0, "min": 10.0, "max": 500.0, "step": 10.0, "group": "择强与流动性"},
        {"id": "etf_min_amount_5d_yi", "label": "ETF 5日均成交额下限(亿)", "type": "float", "default": 1.0, "min": 0.1, "max": 20.0, "step": 0.1, "group": "择强与流动性"},
        {"id": "max_drawdown_120d", "label": "距120日高点最大回撤", "type": "float", "default": 0.15, "min": 0.05, "max": 0.40, "step": 0.01, "group": "趋势与结构"},
        {"id": "min_rise_from_low_60d", "label": "距60日低点最小涨幅", "type": "float", "default": 0.20, "min": 0.0, "max": 0.60, "step": 0.02, "group": "趋势与结构"},
        {"id": "main_bias20_max", "label": "主板 BIAS20 上限", "type": "float", "default": 0.12, "min": 0.05, "max": 0.30, "step": 0.01, "group": "趋势与结构"},
        {"id": "gem_bias20_max", "label": "创业/科创 BIAS20 上限", "type": "float", "default": 0.15, "min": 0.05, "max": 0.35, "step": 0.01, "group": "趋势与结构"},
        {"id": "etf_bias20_max", "label": "ETF BIAS20 上限", "type": "float", "default": 0.08, "min": 0.03, "max": 0.20, "step": 0.01, "group": "趋势与结构"},
        {"id": "box_window", "label": "平台箱体窗口(日)", "type": "int", "default": 15, "min": 5, "max": 30, "step": 1, "group": "买卖点信号"},
        {"id": "box_amp_max", "label": "平台箱体最大振幅", "type": "float", "default": 0.15, "min": 0.06, "max": 0.35, "step": 0.01, "group": "买卖点信号"},
        {"id": "breakout_vol_ratio", "label": "突破放量倍数", "type": "float", "default": 1.3, "min": 1.0, "max": 3.0, "step": 0.05, "group": "买卖点信号"},
        {"id": "pullback_tol", "label": "回踩均线容忍系数", "type": "float", "default": 1.02, "min": 1.00, "max": 1.05, "step": 0.005, "group": "买卖点信号"},
        {"id": "pullback_vol_ratio", "label": "回踩缩量比例上限", "type": "float", "default": 0.85, "min": 0.4, "max": 1.5, "step": 0.05, "group": "买卖点信号"},
        {"id": "ma20_break_tol", "label": "收盘跌破MA20容忍度", "type": "float", "default": 0.02, "min": 0.0, "max": 0.06, "step": 0.005, "group": "出场与换仓"},
        {"id": "ma20_confirm_days", "label": "破MA20确认天数", "type": "int", "default": 2, "min": 1, "max": 3, "step": 1, "group": "出场与换仓"},
        {"id": "exit_rps_threshold", "label": "周五淘汰 RPS 阈值", "type": "float", "default": 70.0, "min": 40.0, "max": 85.0, "step": 1.0, "group": "出场与换仓"},
        {"id": "replace_rps_min", "label": "换仓候选 RPS 门槛", "type": "float", "default": 90.0, "min": 70.0, "max": 98.0, "step": 1.0, "group": "出场与换仓"},
        {"id": "force_exit_rps", "label": "无候选强平 RPS 阈值", "type": "float", "default": 60.0, "min": 20.0, "max": 80.0, "step": 1.0, "group": "出场与换仓"},
        {"id": "use_market_regime", "label": "启用市场状态前置阀", "type": "bool", "default": True, "group": "市场风控"},
        {"id": "market_breadth_min", "label": "退潮停开 MA20 宽度下限", "type": "float", "default": 0.45, "min": 0.0, "max": 0.70, "step": 0.05, "group": "市场风控"},
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 50,
    "regime_label": "牛市进攻",
    "validation_summary": {
        "period": "2023-12-26~2026-12-25",
        "total_return_pct": 90.01,
        "annual_return_pct": 24.92,
        "max_drawdown_pct": -48.86,
        "sharpe": 0.74,
        "win_rate_pct": 24.64,
        "n_trades": 207,
        "active_years": 3,
        "regime_rank": 1,
    },
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = ["signal_strong_leader_breakout", "signal_strong_leader_pullback"]
EXIT_SIGNALS = ["signal_ma20_breakdown", "signal_rps_rotation_exit"]
STOP_LOSS = -0.10
TAKE_PROFIT = 1.00
MAX_HOLD_DAYS = 90

RULES = """
1. 复合相对强弱：按 10/20/60 日涨幅加权 (0.25/0.45/0.30) 计算全市场截面百分位 RPS (0~100)；同步追踪相对合成市场基准的 RS 线 60 日新高与分歧日抗跌加分。
2. 趋势结构与流动性：要求收盘 > MA20 > MA60 且 MA20 向上，距 120 日高点回撤可控且已脱离 60 日底部；按主板/20cm/ETF 分别限制 BIAS20 乖离与 5 日均成交额/流通市值门槛。
3. 排雷一票否决：剔除近 5 日透支加速 (>35% / 20cm >50%) 以及近 3 日放量天量巨阴或长上影派发标的；ST/退市/新股由基础过滤排除，限售解禁请结合盘前事件日历核验。
4. 双入场买点：满足“买点 A（平台窄幅箱体右侧放量突破）”或“买点 B（强多头缩量回踩 MA10/MA20 企稳）”之一即可入场；若启用市场状态前置阀，极端退潮期禁止新开仓（无强则空）。
5. 出场与换仓：收盘跌破 MA20（或触及硬止损）触发离场；每周五检查持仓 RPS，若存在高强度替代标的且持仓 RPS 掉队则执行末位淘汰换仓。
6. 配套风控：建议在回测页面选择「自定义仓位策略 → 择强阶梯回撤控仓」协同控制账户级回撤。
"""


def _eval_time_range(total_rows: int) -> range:
    t_only = active_eval_time_index()
    if t_only is not None and 0 <= t_only < total_rows:
        return range(t_only, t_only + 1)
    return range(total_rows)


def _is_friday_mask(labels: tuple[str, ...]) -> np.ndarray:
    """识别每周最后一个交易日（优先周五，节假日退化为周内最后交易日）。"""
    n = len(labels)
    out = np.zeros(n, dtype=bool)
    if n == 0:
        return out
    weeks: list[tuple[int, int] | None] = []
    for label in labels:
        try:
            iso = date.fromisoformat(label[:10]).isocalendar()
            weeks.append((iso[0], iso[1]))
        except ValueError:
            weeks.append(None)
    for i in range(n):
        if weeks[i] is None:
            continue
        if i == n - 1:
            try:
                out[i] = date.fromisoformat(labels[i][:10]).weekday() == 4
            except ValueError:
                out[i] = False
        elif weeks[i] != weeks[i + 1]:
            out[i] = True
    return out


def _build_synthetic_benchmark(close: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """用全市场有效标的逐日涨跌幅均值复利构造严格因果合成基准净值 (T,) 与日收益 (T,)。"""
    n_time, _ = close.shape
    bench_ret = np.zeros(n_time, dtype=np.float64)
    bench = np.ones(n_time, dtype=np.float64)
    if n_time <= 1:
        return bench, bench_ret
    prev_c = valid_shift(close, 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        ret = close / prev_c - 1.0
    ok = valid & np.isfinite(prev_c) & (prev_c > 0.0) & np.isfinite(ret) & (np.abs(ret) < 0.35)
    cnt = np.sum(ok, axis=1)
    ret_sum = np.sum(np.where(ok, ret, 0.0), axis=1)
    np.divide(ret_sum, cnt, out=bench_ret, where=cnt >= 5)
    bench = np.cumprod(1.0 + bench_ret)
    return bench, bench_ret


def _sma_1d(arr: np.ndarray, window: int) -> np.ndarray:
    n = arr.shape[0]
    out = np.full(n, np.nan, dtype=np.float64)
    if n < window or window <= 0:
        return out
    csum = np.cumsum(arr, dtype=np.float64)
    out[window - 1] = csum[window - 1] / window
    if n > window:
        out[window:] = (csum[window:] - csum[:-window]) / window
    return out


def _resilience_bonus_mask(
    close: np.ndarray,
    valid: np.ndarray,
    bench_ret: np.ndarray,
    drop_threshold: float = -0.01,
    lookback: int = 15,
) -> np.ndarray:
    """分歧日抗跌加分: 最近一个合成基准跌幅超过 1% 的交易日 (回看 <=15 日), 跑赢市场均值。"""
    n_time, n_assets = close.shape
    out = np.zeros((n_time, n_assets), dtype=bool)
    if n_time <= 1:
        return out
    prev_c = valid_shift(close, 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        stock_ret = close / prev_c - 1.0
    last_drop = -1
    for t in range(1, n_time):
        if bench_ret[t] <= drop_threshold:
            last_drop = t
        if last_drop >= 1 and (t - last_drop) <= lookback:
            if active_eval_time_index() is not None and t != active_eval_time_index():
                continue
            beat = valid[last_drop] & np.isfinite(stock_ret[last_drop]) & (stock_ret[last_drop] > bench_ret[last_drop])
            out[t] = beat
    return out


class StrongLeaderRotationStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({
            "open", "high", "low", "close", "volume", "amount",
            "raw_close", "change_pct",
        })

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 125

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        n_time, n_assets = market.shape
        if n_time == 0 or n_assets == 0:
            return make_signal_matrix(
                market.shape,
                entry=np.zeros(market.shape, dtype=np.uint8),
                exit=np.zeros(market.shape, dtype=np.uint8),
                score=np.zeros(market.shape, dtype=np.float32),
                entry_signal_code=np.full(market.shape, -1, dtype=np.int16),
                exit_signal_code=np.full(market.shape, -1, dtype=np.int16),
                entry_signal_ids=("signal_strong_leader_breakout", "signal_strong_leader_pullback"),
                exit_signal_ids=("signal_ma20_breakdown", "signal_rps_rotation_exit"),
            )

        open_ = np.asarray(market.open, dtype=np.float64)
        high = np.asarray(market.high, dtype=np.float64)
        low = np.asarray(market.low, dtype=np.float64)
        close = np.asarray(market.close, dtype=np.float64)
        volume = np.asarray(market.volume, dtype=np.float64)
        amount = safe_feature(market, "amount")
        raw_close = safe_feature(market, "raw_close")
        # 成交额兜底: 部分免费数据源历史分区缺少 amount, 用 volume(手)*raw_close*100 估算
        with np.errstate(invalid="ignore"):
            est_amt = volume * np.where(np.isfinite(raw_close) & (raw_close > 0.0), raw_close, close) * 100.0
            amount_missing = ~np.isfinite(amount) | (amount <= 0.0)
            amount = np.where(amount_missing & np.isfinite(est_amt) & (est_amt > 0.0), est_amt, amount)
        change_pct = safe_feature(market, "change_pct")
        fcap = float_cap_yi(market)

        symbols = market.symbols
        is_20cm = np.fromiter(
            (s.startswith(("300", "301", "688", "689")) for s in symbols),
            dtype=bool,
            count=n_assets,
        )
        is_etf_sym = np.fromiter(
            (s.startswith(("15", "51", "56", "58")) for s in symbols),
            dtype=bool,
            count=n_assets,
        )
        has_any_fcap = bool(np.any(np.isfinite(fcap)))
        is_etf_mode = (not has_any_fcap) or (float(np.mean(is_etf_sym)) > 0.5)
        is_etf_asset = np.ones(n_assets, dtype=bool) if is_etf_mode else (is_etf_sym & ~np.any(np.isfinite(fcap), axis=0))

        # 读取参数
        rps_min = float(params.get("rps_min", 85.0))
        min_amt_5d = float(params.get("min_amount_5d_yi", 5.0))
        min_fcap = float(params.get("min_float_cap_yi", 80.0))
        etf_min_amt_5d = float(params.get("etf_min_amount_5d_yi", 1.0))
        max_dd_120d = float(params.get("max_drawdown_120d", 0.15))
        min_rise_60d = float(params.get("min_rise_from_low_60d", 0.20))
        main_bias_max = float(params.get("main_bias20_max", 0.12))
        gem_bias_max = float(params.get("gem_bias20_max", 0.15))
        etf_bias_max = float(params.get("etf_bias20_max", 0.08))
        box_window = max(5, int(params.get("box_window", 15)))
        box_amp_max = float(params.get("box_amp_max", 0.15))
        breakout_vol_ratio = float(params.get("breakout_vol_ratio", 1.3))
        pullback_tol = float(params.get("pullback_tol", 1.02))
        pullback_vol_ratio = float(params.get("pullback_vol_ratio", 0.85))
        ma20_break_tol = max(0.0, float(params.get("ma20_break_tol", 0.02)))
        ma20_confirm_days = max(1, int(params.get("ma20_confirm_days", 2)))
        exit_rps_th = float(params.get("exit_rps_threshold", 70.0))
        replace_rps_min = float(params.get("replace_rps_min", 90.0))
        force_exit_rps = float(params.get("force_exit_rps", 60.0))
        use_market_regime = bool(params.get("use_market_regime", True))
        breadth_min = float(params.get("market_breadth_min", 0.45))

        # 基础有效宇宙 (ETF 模式不强制股票板块过滤)
        boards = None if is_etf_mode else list(DEFAULT_BOARDS)
        if is_etf_mode:
            volume = np.asarray(market.volume, dtype=np.float64)
            universe = np.isfinite(close) & (close > 0.0) & np.isfinite(volume) & (volume > 0.0)
        else:
            universe = base_universe_mask(market, boards=boards, exclude_st=True)

        # 均线与动量
        ma10 = np.asarray(matrix_feature(market, "ma10"), dtype=np.float64)
        ma20 = np.asarray(matrix_feature(market, "ma20"), dtype=np.float64)
        ma60 = np.asarray(matrix_feature(market, "ma60"), dtype=np.float64)
        ma20_prev5 = np.asarray(valid_shift(ma20, 5), dtype=np.float64)

        close_prev5 = np.asarray(valid_shift(close, 5), dtype=np.float64)
        close_prev10 = np.asarray(valid_shift(close, 10), dtype=np.float64)
        close_prev20 = np.asarray(valid_shift(close, 20), dtype=np.float64)
        close_prev60 = np.asarray(valid_shift(close, 60), dtype=np.float64)

        with np.errstate(divide="ignore", invalid="ignore"):
            ret_5d = close / close_prev5 - 1.0
            ret_10d = close / close_prev10 - 1.0
            ret_20d = close / close_prev20 - 1.0
            ret_60d = close / close_prev60 - 1.0
            bias20 = close / ma20 - 1.0

        # 合成全市场基准 & 市场状态前置阀 (无强则空)
        bench, bench_ret = _build_synthetic_benchmark(close, universe)
        regime_open = np.ones((n_time, 1), dtype=bool)
        if use_market_regime and n_assets >= 20:
            bench_ma20 = _sma_1d(bench, 20)
            bench_ma60 = _sma_1d(bench, 60)
            breadth = market_breadth_above_ma(market, 20)
            with np.errstate(invalid="ignore"):
                bear = (
                    np.isfinite(bench_ma20)
                    & np.isfinite(bench_ma60)
                    & (bench < bench_ma20)
                    & (bench < bench_ma60)
                )
            regime_open[:, 0] = ~(bear & (breadth[:, 0] < breadth_min))

        # 复合 RS 与全市场 RPS (0..100)
        rs_raw = 0.25 * ret_10d + 0.45 * ret_20d + 0.30 * ret_60d
        rps = cross_section_percentile(rs_raw, universe, direction=1) * 100.0

        # RS 线 60 日新高加分 & 分歧日抗跌加分
        with np.errstate(divide="ignore", invalid="ignore"):
            rs_line = close / np.maximum(bench[:, None], 1e-12)
        rs_line_valid = np.isfinite(rs_line) & universe
        rs_line_max60 = np.asarray(valid_rolling_max(rs_line, rs_line_valid, 60), dtype=np.float64)
        with np.errstate(invalid="ignore"):
            rs_new_high = np.isfinite(rs_line) & np.isfinite(rs_line_max60) & (rs_line >= rs_line_max60 * 0.998)
        resilient = _resilience_bonus_mask(close, universe, bench_ret, drop_threshold=-0.01, lookback=15)

        # 成交额与价格结构
        amt_valid = np.isfinite(amount) & universe
        amt_ma5 = np.asarray(valid_rolling_mean(amount, amt_valid, 5), dtype=np.float64)
        amt_ma5_prev = np.asarray(valid_shift(amt_ma5, 1), dtype=np.float64)
        amt_ma20 = np.asarray(valid_rolling_mean(amount, amt_valid, 20), dtype=np.float64)
        amt_ma5_yi = amt_ma5 / 1e8

        high_valid = np.isfinite(high) & universe
        low_valid = np.isfinite(low) & universe
        high_120d = np.asarray(valid_rolling_max(high, high_valid, 120), dtype=np.float64)
        low_60d = np.asarray(valid_rolling_min(low, low_valid, 60), dtype=np.float64)
        with np.errstate(divide="ignore", invalid="ignore"):
            dd_from_high120 = (high_120d - close) / high_120d
            rise_from_low60 = (close - low_60d) / low_60d

        # 第二层: 日线趋势、结构、流动性与乖离上限
        bias_limit = np.where(is_etf_asset, etf_bias_max, np.where(is_20cm, gem_bias_max, main_bias_max))[None, :]
        amt_limit = np.where(is_etf_asset, etf_min_amt_5d, min_amt_5d)[None, :]
        liq_ok = np.isfinite(amt_ma5_yi) & (amt_ma5_yi >= amt_limit)
        if not is_etf_mode:
            stock_fcap_ok = np.isfinite(fcap) & (fcap >= min_fcap)
            liq_ok &= np.where(is_etf_asset[None, :], True, stock_fcap_ok)

        with np.errstate(invalid="ignore"):
            trend_ok = (
                universe
                & np.isfinite(ma20) & np.isfinite(ma60) & np.isfinite(ma20_prev5)
                & (close > ma20)
                & (ma20 > ma60)
                & (ma20 > ma20_prev5)
                & np.isfinite(dd_from_high120) & (dd_from_high120 <= max_dd_120d)
                & np.isfinite(rise_from_low60) & (rise_from_low60 >= min_rise_60d)
                & liq_ok
                & np.isfinite(bias20) & (bias20 <= bias_limit)
            )

        # 第四层: 排雷一票否决
        overheat_limit = np.where(is_20cm, 0.50, 0.35)[None, :]
        with np.errstate(invalid="ignore"):
            overheat = np.isfinite(ret_5d) & (ret_5d > overheat_limit)
            candle_range = np.maximum(high - low, 1e-8)
            upper_shadow = (high - np.maximum(open_, close)) / candle_range
            if not np.any(np.isfinite(change_pct)):
                prev_c1 = np.asarray(valid_shift(close, 1), dtype=np.float64)
                with np.errstate(divide="ignore", invalid="ignore"):
                    day_ret = close / prev_c1 - 1.0
            else:
                day_ret = change_pct
            big_bear = (close < open_) & np.isfinite(day_ret) & (day_ret < -0.03)
            distribution_day = (
                np.isfinite(amount) & np.isfinite(amt_ma20)
                & (amount >= 2.5 * amt_ma20)
                & (big_bear | (upper_shadow > 0.50))
            )
        dist_3d = (
            distribution_day
            | np.asarray(valid_shift(distribution_day.astype(np.float32), 1) > 0.5)
            | np.asarray(valid_shift(distribution_day.astype(np.float32), 2) > 0.5)
        )
        veto = overheat | dist_3d

        # 第三层: 候选池 (RPS >= rps_min 且未触发排雷)
        with np.errstate(invalid="ignore"):
            candidate = trend_ok & (~veto) & np.isfinite(rps) & (rps >= rps_min) & regime_open

        # 买点 A: 平台窄幅箱体右侧放量突破
        box_high = np.asarray(valid_shift(valid_rolling_max(high, high_valid, box_window), 1), dtype=np.float64)
        box_low = np.asarray(valid_shift(valid_rolling_min(low, low_valid, box_window), 1), dtype=np.float64)
        with np.errstate(divide="ignore", invalid="ignore"):
            box_amp = (box_high - box_low) / box_low
            buy_a = (
                candidate
                & np.isfinite(box_high) & np.isfinite(box_low) & (box_low > 0.0)
                & (box_amp <= box_amp_max)
                & (close > box_high)
                & np.isfinite(amount) & np.isfinite(amt_ma5_prev) & (amt_ma5_prev > 0.0)
                & (amount >= breakout_vol_ratio * amt_ma5_prev)
            )

        # 买点 B: 主升强多头首次缩量回踩 MA10 / MA20 支撑
        with np.errstate(invalid="ignore"):
            touch_ma10 = (low <= ma10 * pullback_tol) & (close >= ma10)
            touch_ma20 = (low <= ma20 * pullback_tol) & (close >= ma20)
            buy_b = (
                candidate
                & np.isfinite(ma10) & (ma10 > ma20) & (ma20 > ma60)
                & (touch_ma10 | touch_ma20)
                & np.isfinite(amount) & np.isfinite(amt_ma5_prev) & (amt_ma5_prev > 0.0)
                & (amount <= pullback_vol_ratio * amt_ma5_prev)
            )

        entry_bool = buy_a | buy_b
        entry = entry_bool.astype(np.uint8)
        entry_code = np.full(market.shape, -1, dtype=np.int16)
        entry_code[buy_b] = 1
        entry_code[buy_a] = 0

        # 出场规则 1: 日线收盘跌破 MA20 (支持容忍度与连续确认天数)
        with np.errstate(invalid="ignore"):
            below_ma20 = np.isfinite(close) & np.isfinite(ma20) & (close < ma20 * (1.0 - ma20_break_tol))
        if ma20_confirm_days <= 1:
            exit_ma20 = below_ma20
        else:
            streak = below_ma20.copy()
            for lag in range(1, ma20_confirm_days):
                streak &= np.asarray(valid_shift(below_ma20.astype(np.float32), lag) > 0.5)
            exit_ma20 = streak

        # 出场规则 2: 周五末位淘汰换仓
        is_fri = _is_friday_mask(market.timestamp_labels)
        with np.errstate(invalid="ignore"):
            strong_cand = entry_bool & np.isfinite(rps) & (rps >= replace_rps_min)
        exit_rps = np.zeros(market.shape, dtype=bool)
        for t in _eval_time_range(n_time):
            if not is_fri[t]:
                continue
            has_rep = bool(np.any(strong_cand[t]))
            th = exit_rps_th if has_rep else force_exit_rps
            with np.errstate(invalid="ignore"):
                exit_rps[t] = np.isfinite(rps[t]) & (rps[t] < th)

        exit_bool = exit_ma20 | exit_rps
        exit_arr = exit_bool.astype(np.uint8)
        exit_code = np.full(market.shape, -1, dtype=np.int16)
        exit_code[exit_rps] = 1
        exit_code[exit_ma20] = 0

        # 排序分: RPS + RS60日新高(+4) + 分歧日抗跌(+2)
        score = np.where(
            np.isfinite(rps),
            rps + rs_new_high.astype(np.float64) * 4.0 + resilient.astype(np.float64) * 2.0,
            0.0,
        ).astype(np.float32)

        return make_signal_matrix(
            market.shape,
            entry=entry,
            exit=exit_arr,
            score=score,
            entry_signal_code=entry_code,
            exit_signal_code=exit_code,
            entry_signal_ids=("signal_strong_leader_breakout", "signal_strong_leader_pullback"),
            exit_signal_ids=("signal_ma20_breakdown", "signal_rps_rotation_exit"),
        )


MATRIX_STRATEGY = StrongLeaderRotationStrategy()
