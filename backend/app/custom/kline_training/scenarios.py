"""Blind-box K-line scenario generators for daily & minute A-shares and simulated samples."""
from __future__ import annotations

import logging
import math
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from app.market_time import CN_TZ, cn_today

from .store import (
    BarInterval,
    BlindBoxBar,
    BlindBoxPayload,
    BlindBoxReveal,
    ScenarioFilter,
    SymbolPool,
)

logger = logging.getLogger(__name__)

SCENARIO_FILTER_LABELS: dict[str, str] = {
    "any": "全部随机",
    "open_divergence": "早盘分歧",
    "breakout_pullback": "突破回踩",
    "sharp_drop_rebound": "急跌承接",
    "late_surge": "尾盘异动",
}

SYMBOL_POOL_LABELS: dict[str, str] = {
    "market": "全市场",
    "watchlist": "自选池",
    "holdings": "持仓交割单",
}

_SIM_DAILY_FILTER_IDS: dict[str, tuple[str, ...]] = {
    "open_divergence": ("02", "05"),
    "breakout_pullback": ("01", "04", "06"),
    "sharp_drop_rebound": ("03", "05"),
    "late_surge": ("02", "06"),
}

_SIM_MINUTE_FILTER_IDS: dict[str, tuple[str, ...]] = {
    "open_divergence": ("m01", "m02", "m05"),
    "breakout_pullback": ("m01", "m04"),
    "sharp_drop_rebound": ("m03", "m05"),
    "late_surge": ("m04", "m06"),
}

MIN_BARS_REQUIRED = 140
PLAYABLE_BARS = 60
MIN_WARMUP_BARS = 80
MAX_WARMUP_BARS = 200
SIMULATED_WARMUP_END = 199
SIMULATED_EXTRA_WARMUP = 140
SIMULATED_TOTAL_BARS = 259  # indices 0..199 warmup (200 bars), 199..258 playable (60 steps)

MINUTE_INTERVAL_SPECS: dict[str, dict[str, int]] = {
    "1m": {
        "minutes": 1,
        "min_bars": 200,
        "target_warmup": 120,
        "target_playable": 240,
        "fallback_warmup": 60,
        "lookback_days": 7,
    },
    "5m": {
        "minutes": 5,
        "min_bars": 144,
        "target_warmup": 96,
        "target_playable": 192,
        "fallback_warmup": 48,
        "lookback_days": 22,
    },
    "15m": {
        "minutes": 15,
        "min_bars": 112,
        "target_warmup": 80,
        "target_playable": 128,
        "fallback_warmup": 48,
        "lookback_days": 65,
    },
    "30m": {
        "minutes": 30,
        "min_bars": 88,
        "target_warmup": 64,
        "target_playable": 80,
        "fallback_warmup": 40,
        "lookback_days": 130,
    },
    "60m": {
        "minutes": 60,
        "min_bars": 96,
        "target_warmup": 60,
        "target_playable": 80,
        "fallback_warmup": 40,
        "lookback_days": 260,
    },
}


class NoRealDataError(RuntimeError):
    """Raised when local/live A-share history cannot satisfy a blind-box draw."""


def _imul32(a: int, b: int) -> int:
    """Emulate JavaScript Math.imul for deterministic scenario parity."""
    a_s = ((a & 0xFFFFFFFF) ^ 0x80000000) - 0x80000000
    b_s = ((b & 0xFFFFFFFF) ^ 0x80000000) - 0x80000000
    return ((a_s * b_s) & 0xFFFFFFFF)


def _mulberry32(seed: int):
    state = seed & 0xFFFFFFFF

    def _next() -> float:
        nonlocal state
        state = (state + 0x6D2B79F5) & 0xFFFFFFFF
        t = state
        t = _imul32(t ^ (t >> 15), t | 1)
        t = (t ^ ((t + _imul32(t ^ (t >> 7), t | 61)) & 0xFFFFFFFF)) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0

    return _next


SIMULATED_SCENARIO_CONFIGS: tuple[dict[str, Any], ...] = (
    {
        "id": "01",
        "reveal_title": "模拟样本 A · 纳斯达克科技成长股（趋势突破波段）",
        "reveal_desc": "内置模拟样本 · 前期均线粘合蓄势，中段放量主升，末段高位宽幅震荡。适合检验均线多头持有与破位止盈纪律。",
        "start_price": 142.0,
        "base_vol": 1_850_000,
        "seed": 202601,
        "regimes": (
            (0, 55, 0.0005, 0.016),
            (56, 72, -0.0022, 0.018),
            (73, 102, 0.0085, 0.022),
            (103, 119, -0.0038, 0.026),
        ),
    },
    {
        "id": "02",
        "reveal_title": "模拟样本 B · A股周期蓝筹（箱体震荡与假突破）",
        "reveal_desc": "内置模拟样本 · 价格在布林带上下轨间反复拉锯，伴随一次缩量假突破。适合检验震荡市高抛低吸与控制追高。",
        "start_price": 28.5,
        "base_vol": 6_200_000,
        "seed": 202602,
        "regimes": (
            (0, 59, 0.0004, 0.017),
            (60, 75, 0.0062, 0.020),
            (76, 90, -0.0068, 0.021),
            (91, 106, 0.0058, 0.019),
            (107, 119, -0.0035, 0.020),
        ),
    },
    {
        "id": "03",
        "reveal_title": "模拟样本 C · COMEX 黄金期货波段（急跌后 V 型反转）",
        "reveal_desc": "内置模拟样本 · 开局经历连续回调与 MACD 底背离，随后受宏观预期转向走出强反弹。适合检验空仓等待与右侧介入。",
        "start_price": 2620.0,
        "base_vol": 95_000,
        "seed": 202603,
        "regimes": (
            (0, 58, 0.0012, 0.012),
            (59, 82, -0.0052, 0.016),
            (83, 119, 0.0066, 0.017),
        ),
    },
    {
        "id": "04",
        "reveal_title": "模拟样本 D · 日经半导体龙头（阶梯式慢牛）",
        "reveal_desc": "内置模拟样本 · 沿 MA20 均线温和抬升，多次缩量回踩支撑后继续新高。适合检验分批加仓与拿住趋势的能力。",
        "start_price": 385.0,
        "base_vol": 1_420_000,
        "seed": 202604,
        "regimes": (
            (0, 59, 0.0008, 0.014),
            (60, 85, 0.0042, 0.016),
            (86, 96, -0.0020, 0.015),
            (97, 119, 0.0055, 0.017),
        ),
    },
    {
        "id": "05",
        "reveal_title": "模拟样本 E · A股成长赛道（高位派发与阴跌）",
        "reveal_desc": "内置模拟样本 · 冲高回落后均线转为流畅空头排列，期间夹杂两次弱反抽。专门测试熊市空仓与止损执行力。",
        "start_price": 64.2,
        "base_vol": 4_800_000,
        "seed": 202605,
        "regimes": (
            (0, 65, 0.0028, 0.019),
            (66, 95, -0.0062, 0.022),
            (96, 105, 0.0030, 0.018),
            (106, 119, -0.0050, 0.020),
        ),
    },
    {
        "id": "06",
        "reveal_title": "模拟样本 F · 韩国权重制造（低位盘整后放量起爆）",
        "reveal_desc": "内置模拟样本 · 前半段布林带极度收口横盘，后半段连续放量突破箱体。适合测试耐心等待变盘信号。",
        "start_price": 78.0,
        "base_vol": 3_100_000,
        "seed": 202606,
        "regimes": (
            (0, 82, 0.0002, 0.011),
            (83, 119, 0.0072, 0.021),
        ),
    },
)

SIMULATED_MINUTE_SCENARIO_CONFIGS: tuple[dict[str, Any], ...] = (
    {
        "id": "m01",
        "reveal_title": "分钟剧本 1 · 早盘分歧洗盘后二波拉升",
        "reveal_desc": "内置分钟模拟 · 资金早盘急拉洗盘回踩 VWAP 均价线承接有力，午后放量二波突破。适合训练回踩均价线低吸与拿住主升。",
        "start_price": 24.8,
        "base_vol": 180_000,
        "seed": 302601,
        "day_drifts": (0.004, 0.018, 0.032, 0.025, 0.006, 0.022, -0.005, 0.016),
        "day_gaps": (0.0, 0.008, 0.014, 0.005, -0.006, 0.010, -0.004, 0.006),
        "vol_mult": 1.0,
        "pattern": "dip_then_rally",
    },
    {
        "id": "m02",
        "reveal_title": "分钟剧本 2 · 高开低走假突破与破均价线派发",
        "reveal_desc": "内置分钟模拟 · 连续小幅高开诱多后迅速跌破 VWAP 且反抽无力，午后震荡阴跌。专治早盘情绪追高与不止损死扛。",
        "start_price": 46.5,
        "base_vol": 240_000,
        "seed": 302602,
        "day_drifts": (0.012, -0.022, -0.028, -0.016, 0.004, -0.024, -0.018, -0.008),
        "day_gaps": (0.0, 0.019, 0.008, -0.005, 0.006, -0.009, -0.004, -0.003),
        "vol_mult": 1.15,
        "pattern": "gap_fade",
    },
    {
        "id": "m03",
        "reveal_title": "分钟剧本 3 · 水下放量承接午后弱转强",
        "reveal_desc": "内置分钟模拟 · 开盘低开水下急杀诱空，午盘附近放量企稳站上均价线，尾盘与次日走出强修复。",
        "start_price": 18.2,
        "base_vol": 310_000,
        "seed": 302603,
        "day_drifts": (-0.014, -0.010, 0.024, 0.036, 0.012, -0.006, 0.028, 0.018),
        "day_gaps": (0.0, -0.015, -0.012, 0.006, 0.011, -0.004, 0.003, 0.008),
        "vol_mult": 1.05,
        "pattern": "afternoon_reversal",
    },
    {
        "id": "m04",
        "reveal_title": "分钟剧本 4 · 缩量窄幅横盘尾盘起爆",
        "reveal_desc": "内置分钟模拟 · 前段全天振幅极窄缩量横盘，尾盘 14:30 后资金集中抢筹突破日内高点与 ORB 区间。",
        "start_price": 32.6,
        "base_vol": 150_000,
        "seed": 302604,
        "day_drifts": (0.002, 0.001, 0.003, 0.034, 0.028, 0.004, 0.016, 0.021),
        "day_gaps": (0.0, 0.001, -0.001, 0.002, 0.016, 0.004, -0.002, 0.005),
        "vol_mult": 0.9,
        "pattern": "late_breakout",
    },
    {
        "id": "m05",
        "reveal_title": "分钟剧本 5 · 强势冲板分歧炸板测试",
        "reveal_desc": "内置分钟模拟 · 盘中快速逼近 10% 涨停板后剧烈分歧回落，测试追板风险意识、涨停限制与回封/止损纪律。",
        "start_price": 15.4,
        "base_vol": 420_000,
        "seed": 302605,
        "day_drifts": (0.025, 0.055, 0.088, -0.042, 0.020, 0.065, -0.035, 0.012),
        "day_gaps": (0.0, 0.012, 0.028, 0.022, -0.018, 0.010, 0.015, -0.010),
        "vol_mult": 1.35,
        "pattern": "limit_board_test",
    },
    {
        "id": "m06",
        "reveal_title": "分钟剧本 6 · 箱体震荡日内做T剧本",
        "reveal_desc": "内置分钟模拟 · 围绕中枢宽幅日内往返波动，适合在「底仓做T」模式下反复练习急拉高抛、急跌回踩低吸。",
        "start_price": 54.0,
        "base_vol": 210_000,
        "seed": 302606,
        "day_drifts": (0.006, -0.008, 0.011, -0.012, 0.009, -0.007, 0.008, -0.006),
        "day_gaps": (0.0, 0.004, -0.006, 0.005, -0.005, 0.006, -0.004, 0.003),
        "vol_mult": 1.0,
        "pattern": "range_t",
    },
)


def _build_simulated_bars(cfg: dict[str, Any]) -> list[BlindBoxBar]:
    rand = _mulberry32(cfg["seed"])
    bars: list[BlindBoxBar] = []
    price = float(cfg["start_price"])
    base_vol = float(cfg["base_vol"])
    regimes = cfg["regimes"]

    for i in range(SIMULATED_TOTAL_BARS):
        drift = 0.0
        vol = 0.016
        if i < SIMULATED_EXTRA_WARMUP:
            drift = math.sin(i / 22.0) * 0.0018
            vol = 0.015
        else:
            rel_i = i - SIMULATED_EXTRA_WARMUP
            for start, end, seg_drift, seg_vol in regimes:
                if start <= rel_i <= end:
                    drift = seg_drift
                    vol = seg_vol
                    break

        shock = (rand() - 0.49) * 2.0 * vol
        open_p = price * (1.0 + (rand() - 0.5) * vol * 0.45)
        close_p = max(5.0, open_p * (1.0 + drift + shock))
        body_high = max(open_p, close_p)
        body_low = min(open_p, close_p)
        high_p = body_high * (1.0 + rand() * vol * 0.7)
        low_p = max(4.0, body_low * (1.0 - rand() * vol * 0.7))
        move_ratio = abs(close_p - open_p) / open_p
        volume = round(base_vol * (0.65 + rand() * 0.8 + move_ratio * 28.0))
        bars.append(
            BlindBoxBar(
                open=round(open_p, 4),
                high=round(high_p, 4),
                low=round(low_p, 4),
                close=round(close_p, 4),
                volume=float(volume),
            )
        )
        price = close_p

    return bars


def draw_simulated_blind_box(
    exclude_keys: set[str] | None = None,
    *,
    scenario_idx: int | None = None,
    scenario_filter: ScenarioFilter = "any",
) -> BlindBoxPayload:
    exclude = exclude_keys or set()
    total = len(SIMULATED_SCENARIO_CONFIGS)
    if scenario_idx is not None:
        chosen_idx = scenario_idx % total
    else:
        allowed_ids = _SIM_DAILY_FILTER_IDS.get(scenario_filter)
        pool_indices = [
            idx
            for idx, cfg in enumerate(SIMULATED_SCENARIO_CONFIGS)
            if allowed_ids is None or cfg["id"] in allowed_ids
        ]
        available = [
            idx
            for idx in pool_indices
            if f"sim:{SIMULATED_SCENARIO_CONFIGS[idx]['id']}" not in exclude
        ]
        chosen_idx = (
            available[0]
            if available
            else (pool_indices[len(exclude) % len(pool_indices)] if pool_indices else 0)
        )

    cfg = SIMULATED_SCENARIO_CONFIGS[chosen_idx]
    bars = _build_simulated_bars(cfg)
    filter_note = (
        f" · 专项:{SCENARIO_FILTER_LABELS[scenario_filter]}"
        if scenario_filter != "any"
        else ""
    )
    return BlindBoxPayload(
        data_source="simulated",
        bar_interval="1d",
        scenario_key=f"sim:{cfg['id']}",
        blind_box_label=f"模拟盲盒 #{cfg['id']}",
        warmup_end=SIMULATED_WARMUP_END,
        bars=bars,
        daily_context=[],
        source_note=f"内置日K模拟剧本{filter_note}",
        reveal=BlindBoxReveal(
            title=cfg["reveal_title"],
            desc=cfg["reveal_desc"],
        ),
    )


def _limit_ratio_for_symbol(symbol: str) -> float:
    sym = symbol.upper()
    if sym.endswith(".BJ"):
        return 0.30
    if sym.startswith(("300", "301", "688", "689")):
        return 0.20
    return 0.10


def _minute_session_times() -> list[str]:
    """Return 240 standard A-share 1-minute end timestamps (09:31..11:30, 13:01..15:00)."""
    stamps: list[str] = []
    for m in range(9 * 60 + 31, 11 * 60 + 31):
        stamps.append(f"{m // 60:02d}:{m % 60:02d}")
    for m in range(13 * 60 + 1, 15 * 60 + 1):
        stamps.append(f"{m // 60:02d}:{m % 60:02d}")
    return stamps


def _aggregate_1m_bars(
    raw_1m: list[BlindBoxBar],
    interval_minutes: int,
) -> list[BlindBoxBar]:
    if interval_minutes <= 1 or not raw_1m:
        return raw_1m
    buckets: dict[tuple[int, str], list[BlindBoxBar]] = {}
    order: list[tuple[int, str]] = []
    for bar in raw_1m:
        if bar.day_idx is None or not bar.hhmm:
            continue
        hh, mm = int(bar.hhmm[:2]), int(bar.hhmm[3:5])
        clock = hh * 60 + mm
        if 9 * 60 + 30 <= clock <= 11 * 60 + 30:
            s_start = 9 * 60 + 30
        elif 13 * 60 <= clock <= 15 * 60:
            s_start = 13 * 60
        else:
            continue
        elapsed = max(1, clock - s_start)
        end_min = s_start + ((elapsed + interval_minutes - 1) // interval_minutes) * interval_minutes
        end_hhmm = f"{end_min // 60:02d}:{end_min % 60:02d}"
        key = (bar.day_idx, end_hhmm)
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(bar)

    out: list[BlindBoxBar] = []
    for key in order:
        grp = buckets[key]
        out.append(
            BlindBoxBar(
                open=grp[0].open,
                high=max(b.high for b in grp),
                low=min(b.low for b in grp),
                close=grp[-1].close,
                volume=round(sum(b.volume for b in grp)),
                day_idx=key[0],
                hhmm=key[1],
                prev_close=grp[0].prev_close,
                limit_up=grp[0].limit_up,
                limit_down=grp[0].limit_down,
            )
        )
    return out


def _intraday_shape_drift(pattern: str, rel_pos: float, day_idx: int) -> float:
    """Return subtle per-minute bias implementing realistic A-share intraday structure."""
    if pattern == "dip_then_rally":
        if rel_pos < 0.14:
            return 0.0005
        if rel_pos < 0.34:
            return -0.00045
        if rel_pos < 0.72:
            return 0.00038
        return 0.00018
    if pattern == "gap_fade":
        if rel_pos < 0.08:
            return 0.0004
        if rel_pos < 0.45:
            return -0.00042
        return -0.00015
    if pattern == "afternoon_reversal":
        if rel_pos < 0.25:
            return -0.00045
        if rel_pos < 0.50:
            return 0.00008
        return 0.00042
    if pattern == "late_breakout":
        if rel_pos < 0.80:
            return 0.00002 * math.sin(rel_pos * math.pi * 6.0)
        return 0.00075
    if pattern == "limit_board_test":
        wave = 1.0 if day_idx % 2 == 0 else -1.0
        if rel_pos < 0.35:
            return 0.00065 * wave
        if rel_pos < 0.65:
            return -0.00055 * wave
        return 0.00025 * wave
    # range_t
    return math.sin(rel_pos * math.pi * 4.0 + day_idx * 0.9) * 0.00045


def _build_simulated_minute_scenario(
    cfg: dict[str, Any],
    interval: BarInterval,
) -> tuple[list[BlindBoxBar], int, list[BlindBoxBar]]:
    spec = MINUTE_INTERVAL_SPECS[interval]
    interval_min = spec["minutes"]
    bars_per_day = max(1, 240 // interval_min)
    # Generate enough days for warmup + playable window cleanly aligned on day boundary
    warmup_days = max(2, math.ceil(spec["target_warmup"] / bars_per_day))
    playable_days = max(1, math.ceil(spec["target_playable"] / bars_per_day))
    if interval == "1m":
        warmup_days = 1
        playable_days = 2
    total_days = warmup_days + playable_days

    rand = _mulberry32(cfg["seed"] + interval_min * 17)
    stamps = _minute_session_times()
    day_drifts: tuple[float, ...] = cfg["day_drifts"]
    day_gaps: tuple[float, ...] = cfg["day_gaps"]
    vol_mult = float(cfg.get("vol_mult", 1.0))
    pattern = str(cfg.get("pattern", "range_t"))
    base_vol = float(cfg["base_vol"]) / 240.0 * vol_mult
    start_price = float(cfg["start_price"])

    # Pre-window 60-bar daily_context smoothly leading into start_price
    daily_ctx: list[BlindBoxBar] = []
    ctx_prices: list[float] = [start_price]
    for _d in range(59):
        step = (rand() - 0.505) * 0.026
        prev = ctx_prices[-1]
        ctx_prices.append(max(2.0, prev / (1.0 + step)))
    ctx_prices.reverse()
    for d, close_p in enumerate(ctx_prices):
        prev_c = ctx_prices[d - 1] if d > 0 else close_p * (1.0 + (rand() - 0.5) * 0.01)
        open_p = prev_c * (1.0 + (rand() - 0.5) * 0.012)
        body_hi = max(open_p, close_p)
        body_lo = min(open_p, close_p)
        hi_p = body_hi * (1.0 + rand() * 0.014)
        lo_p = max(1.0, body_lo * (1.0 - rand() * 0.014))
        daily_ctx.append(
            BlindBoxBar(
                open=round(open_p, 4),
                high=round(hi_p, 4),
                low=round(lo_p, 4),
                close=round(close_p, 4),
                volume=float(round(float(cfg["base_vol"]) * (0.7 + rand() * 0.8))),
            )
        )

    raw_1m: list[BlindBoxBar] = []
    prev_close = daily_ctx[-1].close
    for d in range(total_days):
        gap = day_gaps[d % len(day_gaps)]
        day_drift = day_drifts[d % len(day_drifts)]
        limit_up = round(prev_close * 1.10, 4)
        limit_down = round(max(0.5, prev_close * 0.90), 4)
        price = min(limit_up, max(limit_down, prev_close * (1.0 + gap)))
        per_min_drift = day_drift / 240.0

        for idx_m, hhmm in enumerate(stamps):
            rel = idx_m / 239.0
            # Realistic A-share U-shaped intraday volume: heavy open/close, quiet midday
            u_factor = 1.0 + 1.8 * math.exp(-((rel - 0.04) / 0.09) ** 2) + 1.4 * math.exp(-((rel - 0.96) / 0.08) ** 2)
            shape = _intraday_shape_drift(pattern, rel, d)
            sigma = 0.0022 * (0.85 + 0.35 * u_factor / 2.2)
            open_p = price
            shock = (rand() - 0.5) * 2.0 * sigma
            close_p = open_p * (1.0 + per_min_drift + shape + shock)
            close_p = min(limit_up, max(limit_down, close_p))
            body_hi = max(open_p, close_p)
            body_lo = min(open_p, close_p)
            high_p = min(limit_up, body_hi * (1.0 + rand() * sigma * 0.6))
            low_p = max(limit_down, body_lo * (1.0 - rand() * sigma * 0.6))
            move = abs(close_p - open_p) / max(open_p, 0.01)
            vol = round(base_vol * u_factor * (0.65 + rand() * 0.9 + move * 260.0))
            raw_1m.append(
                BlindBoxBar(
                    open=round(open_p, 4),
                    high=round(high_p, 4),
                    low=round(low_p, 4),
                    close=round(close_p, 4),
                    volume=float(max(100, vol)),
                    day_idx=d,
                    hhmm=hhmm,
                    prev_close=round(prev_close, 4),
                    limit_up=limit_up,
                    limit_down=limit_down,
                )
            )
            price = close_p
        prev_close = price

    agg = _aggregate_1m_bars(raw_1m, interval_min)
    warmup_end = warmup_days * bars_per_day
    warmup_end = min(max(1, warmup_end), len(agg) - 1)
    return agg, warmup_end, daily_ctx


def draw_simulated_minute_blind_box(
    bar_interval: BarInterval,
    exclude_keys: set[str] | None = None,
    *,
    scenario_idx: int | None = None,
    scenario_filter: ScenarioFilter = "any",
) -> BlindBoxPayload:
    exclude = exclude_keys or set()
    total = len(SIMULATED_MINUTE_SCENARIO_CONFIGS)
    if scenario_idx is not None:
        chosen_idx = scenario_idx % total
    else:
        allowed_ids = _SIM_MINUTE_FILTER_IDS.get(scenario_filter)
        pool_indices = [
            idx
            for idx, cfg in enumerate(SIMULATED_MINUTE_SCENARIO_CONFIGS)
            if allowed_ids is None or cfg["id"] in allowed_ids
        ]
        available = [
            idx
            for idx in pool_indices
            if f"sim:{bar_interval}:{SIMULATED_MINUTE_SCENARIO_CONFIGS[idx]['id']}" not in exclude
        ]
        chosen_idx = (
            available[0]
            if available
            else (pool_indices[len(exclude) % len(pool_indices)] if pool_indices else 0)
        )

    cfg = SIMULATED_MINUTE_SCENARIO_CONFIGS[chosen_idx]
    bars, warmup_end, daily_ctx = _build_simulated_minute_scenario(cfg, bar_interval)
    filter_note = (
        f" · 专项:{SCENARIO_FILTER_LABELS[scenario_filter]}"
        if scenario_filter != "any"
        else ""
    )
    return BlindBoxPayload(
        data_source="simulated",
        bar_interval=bar_interval,
        scenario_key=f"sim:{bar_interval}:{cfg['id']}",
        blind_box_label=f"分钟模拟 #{cfg['id'][-2:]} ({bar_interval})",
        warmup_end=warmup_end,
        bars=bars,
        daily_context=daily_ctx,
        source_note=f"内置 {bar_interval} 模拟剧本{filter_note}",
        reveal=BlindBoxReveal(
            title=cfg["reveal_title"],
            desc=cfg["reveal_desc"],
        ),
    )


def _excluded_non_stocks(repo: Any) -> set[str]:
    excluded: set[str] = set()
    for method_name in ("get_index_symbol_set", "get_etf_symbol_set"):
        fn = getattr(repo, method_name, None)
        if callable(fn):
            try:
                excluded.update(str(s).upper() for s in (fn() or set()) if s)
            except Exception as exc:  # noqa: BLE001 — isolate non-stock metadata lookup
                logger.debug("跳过非股票集合读取 %s: %s", method_name, exc)
                continue
    return excluded


def _eligible_real_symbols(repo: Any, min_bars: int = MIN_BARS_REQUIRED) -> list[str]:
    if repo is None or not hasattr(repo, "execute_all"):
        return []
    try:
        rows = repo.execute_all(
            """
            SELECT symbol
            FROM kline_daily
            GROUP BY symbol
            HAVING COUNT(*) >= ?
            ORDER BY symbol
            """,
            [min_bars],
        )
    except Exception as exc:  # noqa: BLE001 — return empty when kline_daily table is absent
        logger.debug("读取本地日K候选标的失败: %s", exc)
        return []
    excluded = _excluded_non_stocks(repo)
    symbols: list[str] = []
    for row in rows:
        sym = str(row[0]).strip().upper() if row and row[0] else ""
        if sym and sym not in excluded:
            symbols.append(sym)
    return symbols


def count_real_candidates(repo: Any, min_bars: int = MIN_BARS_REQUIRED) -> int:
    return len(_eligible_real_symbols(repo, min_bars=min_bars))


def load_watchlist_symbols(data_dir: Path | None) -> list[str]:
    if data_dir is None:
        return []
    path = Path(data_dir) / "user_data" / "watchlist.parquet"
    if not path.is_file():
        return []
    try:
        df = pl.read_parquet(path, glob=False)
        if df.is_empty() or "symbol" not in df.columns:
            return []
        seen: set[str] = set()
        out: list[str] = []
        for raw in df["symbol"].to_list():
            sym = str(raw or "").strip().upper()
            if sym and sym not in seen:
                seen.add(sym)
                out.append(sym)
        return out
    except Exception as exc:  # noqa: BLE001
        logger.debug("读取自选股列表失败: %s", exc)
        return []


def load_holdings_symbols(data_dir: Path | None) -> list[str]:
    if data_dir is None:
        return []
    from app.strategy import lots as lots_domain

    seen: set[str] = set()
    out: list[str] = []
    base = Path(data_dir)
    for loader in (lots_domain.load_all, lots_domain.load_closed_trades):
        try:
            rows = loader(base)
        except Exception as exc:  # noqa: BLE001
            logger.debug("读取持仓/交割单标的失败: %s", exc)
            continue
        for item in rows:
            sym = str((item or {}).get("symbol") or "").strip().upper()
            if sym and sym not in seen:
                seen.add(sym)
                out.append(sym)
    return out


def _resolve_asset_type(repo: Any, symbol: str) -> str:
    if repo is not None and hasattr(repo, "resolve_asset_type"):
        try:
            res = repo.resolve_asset_type(symbol)
            if res in ("stock", "etf", "index"):
                return str(res)
        except Exception:  # noqa: BLE001
            pass
    if repo is not None and hasattr(repo, "get_etf_symbol_set"):
        try:
            if symbol.upper() in {str(s).upper() for s in (repo.get_etf_symbol_set() or set())}:
                return "etf"
        except Exception:  # noqa: BLE001
            pass
    return "stock"


def _read_daily_for_symbol(repo: Any, symbol: str, start: date, end: date) -> pl.DataFrame:
    if repo is None:
        return pl.DataFrame()
    asset = _resolve_asset_type(repo, symbol)
    if asset != "stock" and hasattr(repo, "get_daily_asset"):
        try:
            df = repo.get_daily_asset(asset, symbol, start, end)
            if df is not None and not df.is_empty():
                return df
        except Exception as exc:  # noqa: BLE001
            logger.debug("读取 %s %s 日K失败: %s", asset, symbol, exc)
    if hasattr(repo, "get_daily"):
        try:
            return repo.get_daily(symbol, start, end)
        except Exception as exc:  # noqa: BLE001
            logger.debug("读取 %s 日K失败: %s", symbol, exc)
    return pl.DataFrame()


def _score_window_for_filter(
    rows: list[dict[str, Any]],
    warmup_end: int,
    scenario_filter: ScenarioFilter,
    *,
    is_minute: bool,
) -> float:
    if scenario_filter == "any" or len(rows) <= warmup_end + 2:
        return 0.0
    play = rows[warmup_end:]
    warm = rows[:warmup_end]
    warm_closes = [float(r["close"]) for r in warm if float(r["close"]) > 0]
    warm_highs = [float(r["high"]) for r in warm if float(r["high"]) > 0]
    if not warm_closes or not play:
        return 0.0

    avg_vol = max(1.0, sum(float(r.get("volume") or 0) for r in rows) / len(rows))

    if scenario_filter == "open_divergence":
        score = 0.0
        for i in range(1, len(play)):
            prev_c = float(play[i - 1]["close"])
            op = float(play[i]["open"])
            hi = float(play[i]["high"])
            lo = float(play[i]["low"])
            if prev_c <= 0:
                continue
            gap = abs(op - prev_c) / prev_c
            rng = (hi - lo) / prev_c
            vol_r = float(play[i].get("volume") or 0) / avg_vol
            if is_minute:
                dt = play[i].get("datetime")
                if isinstance(dt, datetime) and (dt.hour, dt.minute) <= (10, 0):
                    score = max(score, gap * 80.0 + rng * 40.0 + min(vol_r, 4.0) * 0.6)
            else:
                score = max(score, gap * 50.0 + rng * 25.0)
        return score

    if scenario_filter == "breakout_pullback":
        recent_hi = max(warm_highs[-20:]) if warm_highs else warm_closes[-1]
        early_hi = max(float(r["high"]) for r in play[: max(1, len(play) // 2)])
        if early_hi <= recent_hi:
            return 0.0
        breakout_pct = (early_hi - recent_hi) / max(recent_hi, 0.01)
        end_c = float(play[-1]["close"])
        return breakout_pct * 30.0 + (1.5 if end_c >= recent_hi * 0.98 else 0.0)

    if scenario_filter == "sharp_drop_rebound":
        peak = max(warm_closes[-20:] + [float(r["high"]) for r in play[: max(1, len(play) // 2)]])
        trough = min(float(r["low"]) for r in play)
        end_c = float(play[-1]["close"])
        if peak <= 0 or trough <= 0:
            return 0.0
        dd = (peak - trough) / peak
        reb = (end_c - trough) / trough
        return (dd * 40.0 if dd >= 0.03 else 0.0) + (reb * 30.0 if reb >= 0.015 else 0.0)

    # late_surge
    if is_minute:
        score = 0.0
        for r in play:
            dt = r.get("datetime")
            if isinstance(dt, datetime) and (dt.hour, dt.minute) >= (14, 30):
                op = max(float(r["open"]), 0.01)
                mv = abs(float(r["close"]) - op) / op
                vol_r = float(r.get("volume") or 0) / avg_vol
                score += mv * 40.0 + min(vol_r, 4.0) * 0.4
        return score
    warm_rng = (max(warm_highs[-20:]) - min(warm_closes[-20:])) / max(warm_closes[-1], 0.01)
    play_mv = abs(float(play[-1]["close"]) - float(play[0]["open"])) / max(float(play[0]["open"]), 0.01)
    return play_mv * 30.0 + max(0.0, 0.15 - warm_rng) * 25.0


def get_minute_status_counts(repo: Any, data_dir: Path | None) -> dict[str, Any]:
    minute_local_count = 0
    minute_30m_count = 0
    if data_dir is not None:
        base = Path(data_dir)
        m_dir = base / "kline_minute"
        if m_dir.is_dir():
            minute_local_count = sum(1 for _ in m_dir.rglob("*.parquet"))
        m30_dir = base / "kline_minute_30m"
        if m30_dir.is_dir():
            minute_30m_count = sum(1 for _ in m30_dir.rglob("*.parquet"))
        cache_dir = base / "cache" / "kline_training_minute"
        if cache_dir.is_dir():
            minute_local_count += sum(1 for _ in cache_dir.rglob("*.parquet"))

    daily_ok = count_real_candidates(repo, min_bars=60) > 0 if repo is not None else False
    return {
        "minute_local_count": minute_local_count,
        "minute_30m_count": minute_30m_count,
        "minute_live_available": daily_ok,
        "watchlist_count": len(load_watchlist_symbols(data_dir)),
        "holdings_count": len(load_holdings_symbols(data_dir)),
    }


def _used_real_symbols(exclude_keys: set[str]) -> set[str]:
    used: set[str] = set()
    for key in exclude_keys:
        parts = key.split(":")
        if len(parts) >= 2 and parts[0] == "real" and parts[1]:
            used.add(parts[1].upper())
    return used


def _build_daily_context(
    repo: Any,
    symbol: str,
    first_minute_date: date,
    max_days: int = 60,
) -> tuple[list[BlindBoxBar], float | None]:
    if repo is None:
        return [], None
    df = _read_daily_for_symbol(
        repo,
        symbol,
        first_minute_date - timedelta(days=150),
        first_minute_date - timedelta(days=1),
    )
    if df is None or df.is_empty():
        return [], None
    req_cols = {"date", "open", "high", "low", "close", "volume"}
    if not req_cols.issubset(df.columns):
        return [], None
    clean = (
        df.select(["date", "open", "high", "low", "close", "volume"])
        .filter(
            (pl.col("date") < first_minute_date)
            & pl.col("open").is_finite()
            & pl.col("high").is_finite()
            & pl.col("low").is_finite()
            & pl.col("close").is_finite()
            & (pl.col("open") > 0)
            & (pl.col("high") > 0)
            & (pl.col("low") > 0)
            & (pl.col("close") > 0)
            & pl.col("volume").is_finite()
            & (pl.col("volume") >= 0)
        )
        .sort("date")
        .tail(max_days)
    )
    if clean.is_empty():
        return [], None
    rows = clean.to_dicts()
    ctx = [
        BlindBoxBar(
            open=round(float(r["open"]), 4),
            high=round(float(r["high"]), 4),
            low=round(float(r["low"]), 4),
            close=round(float(r["close"]), 4),
            volume=float(round(float(r["volume"]))),
        )
        for r in rows
    ]
    return ctx, ctx[-1].close


def _clean_minute_frame(frame: pl.DataFrame, interval_minutes: int) -> pl.DataFrame:
    if frame is None or frame.is_empty():
        return pl.DataFrame()
    req_cols = {"datetime", "open", "high", "low", "close", "volume"}
    if not req_cols.issubset(frame.columns):
        return pl.DataFrame()
    if "symbol" not in frame.columns:
        frame = frame.with_columns(pl.lit("UNKNOWN").alias("symbol"))
    clean = frame.select(["symbol", "datetime", "open", "high", "low", "close", "volume"]).filter(
        pl.col("open").is_finite()
        & pl.col("high").is_finite()
        & pl.col("low").is_finite()
        & pl.col("close").is_finite()
        & (pl.col("open") > 0)
        & (pl.col("high") > 0)
        & (pl.col("low") > 0)
        & (pl.col("close") > 0)
        & pl.col("volume").is_finite()
        & (pl.col("volume") >= 0)
    )
    if clean.is_empty():
        return pl.DataFrame()
    clock = pl.col("datetime").dt.hour().cast(pl.Int16) * 60 + pl.col("datetime").dt.minute()
    morning = clock.is_between(9 * 60 + 30, 11 * 60 + 30)
    afternoon = clock.is_between(13 * 60, 15 * 60)
    clean = clean.filter(morning | afternoon).unique(subset=["datetime"], keep="last").sort("datetime")
    if clean.is_empty():
        return pl.DataFrame()
    if interval_minutes > 1:
        from app.services.periodic_klines import minute_bars

        clean = minute_bars(clean, interval_minutes)
    return clean.sort("datetime")


def _load_cached_minute_frame(
    data_dir: Path | None,
    bar_interval: str,
    symbol: str,
) -> pl.DataFrame:
    if data_dir is None:
        return pl.DataFrame()
    path = Path(data_dir) / "cache" / "kline_training_minute" / bar_interval / f"{symbol}.parquet"
    if not path.is_file():
        return pl.DataFrame()
    try:
        return pl.read_parquet(path, glob=False)
    except (OSError, pl.exceptions.PolarsError):
        return pl.DataFrame()


def _save_cached_minute_frame(
    data_dir: Path | None,
    bar_interval: str,
    symbol: str,
    frame: pl.DataFrame,
) -> None:
    if data_dir is None or frame.is_empty():
        return
    from app.services.fs_utils import atomic_write_parquet

    path = Path(data_dir) / "cache" / "kline_training_minute" / bar_interval / f"{symbol}.parquet"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_parquet(frame, path)
    except Exception as exc:  # noqa: BLE001 — cache write is best-effort
        logger.debug("缓存分钟训练数据失败 %s: %s", symbol, exc)


def _load_local_30m_frame(data_dir: Path | None, symbol: str) -> pl.DataFrame:
    if data_dir is None:
        return pl.DataFrame()
    root = Path(data_dir) / "kline_minute_30m"
    if not root.is_dir():
        return pl.DataFrame()
    try:
        files = sorted(root.rglob("*.parquet"))
        if not files:
            return pl.DataFrame()
        df = pl.scan_parquet(str(root / "**" / "*.parquet")).filter(
            pl.col("symbol") == symbol
        ).collect()
        return df
    except Exception as exc:  # noqa: BLE001 — best-effort local 30m cache read
        logger.debug("读取本地 30m 缓存 %s 失败: %s", symbol, exc)
        return pl.DataFrame()


def _sample_local_30m_symbols(data_dir: Path | None) -> list[str]:
    if data_dir is None:
        return []
    root = Path(data_dir) / "kline_minute_30m"
    if not root.is_dir():
        return []
    try:
        df = pl.scan_parquet(str(root / "**" / "*.parquet")).select("symbol").unique().collect()
        return [str(s).upper() for s in df["symbol"].to_list() if s]
    except Exception:  # noqa: BLE001
        return []


def _project_if_possible(repo: Any, symbol: str, frame: pl.DataFrame) -> pl.DataFrame:
    if frame.is_empty() or repo is None:
        return frame
    try:
        from app.services.periodic_klines import _project_minutes

        dates = frame["datetime"].dt.date()
        start_d = dates.min()
        end_d = dates.max()
        if not isinstance(start_d, date) or not isinstance(end_d, date):
            return frame
        daily = _read_daily_for_symbol(repo, symbol, start_d, end_d)
        if daily is not None and not daily.is_empty() and {"date", "close", "raw_close"}.issubset(daily.columns):
            return _project_minutes(frame, daily.select(["date", "close", "raw_close"]))
    except Exception as exc:  # noqa: BLE001 — fall back to unadjusted prices if projection fails
        logger.debug("分钟K前复权映射失败 %s: %s", symbol, exc)
    return frame


def _fetch_minute_from_sources(
    repo: Any,
    capset: Any,
    symbol: str,
    bar_interval: BarInterval,
    *,
    data_dir: Path | None,
) -> tuple[pl.DataFrame, str]:
    spec = MINUTE_INTERVAL_SPECS[bar_interval]
    interval_min = spec["minutes"]
    min_bars = spec["min_bars"]
    asset_type = _resolve_asset_type(repo, symbol)

    # L1a: Isolated training cache
    cached = _clean_minute_frame(_load_cached_minute_frame(data_dir, bar_interval, symbol), interval_min)
    if cached.height >= min_bars:
        return cached, "本地分钟缓存"

    # L1b: Authoritative local kline_minute parquet store
    if repo is not None and hasattr(repo, "get_minute_range"):
        try:
            end_d = cn_today()
            start_d = end_d - timedelta(days=spec["lookback_days"])
            local_m = repo.get_minute_range([symbol], start_d, end_d, asset_type=asset_type)
            local_clean = _clean_minute_frame(local_m, interval_min)
            if local_clean.height >= min_bars:
                return local_clean, "本地 1m 分钟库"
        except Exception as exc:  # noqa: BLE001
            logger.debug("读取本地分钟库 %s 失败: %s", symbol, exc)

    # L1c: Local kline_minute_30m for 30m/60m
    if bar_interval in ("30m", "60m") and asset_type == "stock":
        local_30m = _clean_minute_frame(_load_local_30m_frame(data_dir, symbol), interval_min)
        if local_30m.height >= min_bars:
            return local_30m, "本地 30m 缓存"

    # L2: On-demand free public_cn fetch (or configured minute provider)
    if capset is not None:
        try:
            from app.services import kline_sync

            end_d = cn_today()
            start_d = end_d - timedelta(days=spec["lookback_days"])
            start_dt = datetime.combine(start_d, time(9, 0), CN_TZ)
            end_dt = datetime.combine(end_d, time(15, 30), CN_TZ)
            remote = kline_sync.fetch_minute_window(
                symbol,
                start_dt,
                end_dt,
                asset_type,
                capset=capset,
                raw_basis=True,
                freq=bar_interval,
            )
            if remote is not None and not remote.is_empty():
                projected = _project_if_possible(repo, symbol, remote)
                remote_clean = _clean_minute_frame(projected, interval_min)
                if remote_clean.height >= min(min_bars, 96):
                    _save_cached_minute_frame(data_dir, bar_interval, symbol, remote_clean)
                    return remote_clean, "公开源按需拉取"
        except Exception as exc:  # noqa: BLE001
            logger.debug("按需拉取 %s %s 分钟K失败: %s", symbol, bar_interval, exc)

    # L3: BaoStock 5m archive fallback for 5m interval
    if bar_interval == "5m" and repo is not None:
        try:
            from app.services import kline_sync

            end_d = cn_today()
            daily = _read_daily_for_symbol(repo, symbol, end_d - timedelta(days=20), end_d)
            if daily is not None and not daily.is_empty() and "date" in daily.columns:
                days = daily["date"].sort().tail(6).to_list()
                chunks: list[pl.DataFrame] = []
                for d in days:
                    if isinstance(d, date):
                        part = kline_sync.fetch_archived_chart_minute(symbol, d)
                        if part is not None and not part.is_empty():
                            chunks.append(part)
                if chunks:
                    merged = pl.concat(chunks, how="diagonal_relaxed")
                    projected = _project_if_possible(repo, symbol, merged)
                    arch_clean = _clean_minute_frame(projected, 5)
                    if arch_clean.height >= min(min_bars, 96):
                        _save_cached_minute_frame(data_dir, bar_interval, symbol, arch_clean)
                        return arch_clean, "BaoStock 归档补齐"
        except Exception as exc:  # noqa: BLE001
            logger.debug("BaoStock 5m 归档补齐 %s 失败: %s", symbol, exc)

    return pl.DataFrame(), ""


def _build_minute_payload_from_frame(
    repo: Any,
    symbol: str,
    bar_interval: BarInterval,
    frame: pl.DataFrame,
    source_note: str,
    exclude_keys: set[str],
    rng: random.Random,
    *,
    scenario_filter: ScenarioFilter = "any",
    pool_note: str = "",
) -> BlindBoxPayload | None:
    spec = MINUTE_INTERVAL_SPECS[bar_interval]
    total_len = frame.height
    min_required = min(spec["min_bars"], 96)
    if total_len < min_required:
        return None

    target_total = spec["target_warmup"] + spec["target_playable"]
    if total_len >= target_total:
        sample_count = 8 if scenario_filter != "any" else 1
        best_window: pl.DataFrame | None = None
        best_score = -1.0
        for _ in range(sample_count):
            end_pos = rng.randint(target_total - 1, total_len - 1)
            start_pos = end_pos - target_total + 1
            cand = frame.slice(start_pos, target_total)
            sc = _score_window_for_filter(
                cand.to_dicts(), spec["target_warmup"], scenario_filter, is_minute=True
            )
            if sc > best_score or best_window is None:
                best_score = sc
                best_window = cand
        window = best_window if best_window is not None else frame.tail(target_total)
        warmup_end = spec["target_warmup"]
    else:
        window = frame
        warmup_end = max(
            min(spec["fallback_warmup"], total_len // 2),
            min(spec["target_warmup"], total_len - max(40, total_len // 2)),
        )
        warmup_end = min(max(1, warmup_end), total_len - 1)

    rows = window.to_dicts()
    first_dt = rows[0]["datetime"]
    last_dt = rows[-1]["datetime"]
    play_start_dt = rows[warmup_end]["datetime"]
    first_date = first_dt.date() if isinstance(first_dt, datetime) else first_dt
    play_start_str = play_start_dt.strftime("%Y-%m-%d") if isinstance(play_start_dt, datetime) else str(play_start_dt)
    end_str = last_dt.strftime("%Y-%m-%d") if isinstance(last_dt, datetime) else str(last_dt)

    scenario_key = f"real:{symbol}:{bar_interval}:{play_start_str}:{end_str}"
    if scenario_key in exclude_keys:
        return None

    daily_ctx, initial_prev_close = _build_daily_context(repo, symbol, first_date, max_days=60)
    limit_ratio = _limit_ratio_for_symbol(symbol)

    bars: list[BlindBoxBar] = []
    seen_dates: list[date] = []
    date_to_idx: dict[date, int] = {}
    day_prev_close: dict[date, float] = {}

    last_close: float | None = initial_prev_close
    for r in rows:
        dt_val = r["datetime"]
        d_val = dt_val.date() if isinstance(dt_val, datetime) else dt_val
        hhmm = dt_val.strftime("%H:%M") if isinstance(dt_val, datetime) else "09:35"
        if d_val not in date_to_idx:
            date_to_idx[d_val] = len(seen_dates)
            seen_dates.append(d_val)
            day_prev_close[d_val] = last_close if (last_close and last_close > 0) else float(r["open"])
        d_idx = date_to_idx[d_val]
        p_close = day_prev_close[d_val]
        l_up = round(p_close * (1.0 + limit_ratio), 4)
        l_dn = round(max(0.01, p_close * (1.0 - limit_ratio)), 4)
        c_val = float(r["close"])
        bars.append(
            BlindBoxBar(
                open=round(float(r["open"]), 4),
                high=round(float(r["high"]), 4),
                low=round(float(r["low"]), 4),
                close=round(c_val, 4),
                volume=float(round(float(r["volume"]))),
                day_idx=d_idx,
                hhmm=hhmm,
                prev_close=round(p_close, 4),
                limit_up=l_up,
                limit_down=l_dn,
            )
        )
        last_close = c_val

    stock_name: str | None = None
    if hasattr(repo, "get_name_map"):
        try:
            name_map = repo.get_name_map([symbol]) or {}
            raw_name = name_map.get(symbol)
            if raw_name:
                stock_name = str(raw_name).strip()
        except Exception:  # noqa: BLE001
            stock_name = None

    reveal_title = f"{stock_name} ({symbol})" if stock_name else symbol
    blind_tag = rng.randint(1000, 9999)
    notes = [source_note, "已缓存"]
    if pool_note:
        notes.insert(0, pool_note)
    if scenario_filter != "any":
        notes.append(f"专项:{SCENARIO_FILTER_LABELS[scenario_filter]}")
    return BlindBoxPayload(
        data_source="real",
        bar_interval=bar_interval,
        scenario_key=scenario_key,
        blind_box_label=f"A股 {bar_interval} 盲盒 #{blind_tag}",
        warmup_end=warmup_end,
        bars=bars,
        daily_context=daily_ctx,
        source_note=" · ".join(notes),
        reveal=BlindBoxReveal(
            title=reveal_title,
            desc=(
                f"A 股真实 {bar_interval} K线（前复权）· 推演区间 {play_start_str} ~ {end_str}"
                f"（预热 {warmup_end} 根 / 推演 {len(bars) - warmup_end} 根 · 含前 {len(daily_ctx)} 日K背景）"
            ),
            symbol=symbol,
            stock_name=stock_name,
            start_date=play_start_str,
            end_date=end_str,
        ),
    )


def draw_real_minute_blind_box(
    repo: Any,
    capset: Any,
    bar_interval: BarInterval,
    exclude_keys: set[str] | None = None,
    *,
    symbol_pool: SymbolPool = "market",
    scenario_filter: ScenarioFilter = "any",
    rng: random.Random | None = None,
) -> BlindBoxPayload:
    """Sample a real A-share minute-level blind-box window using 4-tier fallback."""
    if bar_interval not in MINUTE_INTERVAL_SPECS:
        raise NoRealDataError(f"不支持的分钟周期: {bar_interval}")

    rand = rng or random.Random()
    exclude = exclude_keys or set()
    used_symbols = _used_real_symbols(exclude)
    data_dir: Path | None = None
    store = getattr(repo, "store", None)
    raw_dir = getattr(store, "data_dir", None)
    if raw_dir is not None:
        data_dir = Path(raw_dir)

    candidates: list[str] = []
    pool_note = ""
    if symbol_pool == "watchlist":
        wl = load_watchlist_symbols(data_dir)
        if not wl:
            raise NoRealDataError("当前自选股为空，请先在「自选」页添加标的，或切换回全市场盲盒。")
        fresh = [s for s in wl if s not in used_symbols]
        pool = fresh if fresh else wl
        candidates = rand.sample(pool, k=min(8, len(pool)))
        pool_note = SYMBOL_POOL_LABELS["watchlist"]
    elif symbol_pool == "holdings":
        hl = load_holdings_symbols(data_dir)
        if not hl:
            raise NoRealDataError(
                "当前尚无持仓或同花顺交割单记录，请先在「持仓提醒」导入交割单，或切换回全市场盲盒。"
            )
        fresh = [s for s in hl if s not in used_symbols]
        pool = fresh if fresh else hl
        candidates = rand.sample(pool, k=min(8, len(pool)))
        pool_note = SYMBOL_POOL_LABELS["holdings"]
    else:
        # Prefer locally cached 30m/60m symbols first for instant response
        if bar_interval in ("30m", "60m"):
            local_30m = _sample_local_30m_symbols(data_dir)
            fresh_30m = [s for s in local_30m if s not in used_symbols]
            pool_30m = fresh_30m if fresh_30m else local_30m
            if pool_30m:
                candidates.extend(rand.sample(pool_30m, k=min(4, len(pool_30m))))

        # Also check already-cached training minute parquet symbols
        if data_dir is not None:
            cache_dir = data_dir / "cache" / "kline_training_minute" / bar_interval
            if cache_dir.is_dir():
                cached_syms = [p.stem.upper() for p in cache_dir.glob("*.parquet") if p.stem]
                fresh_cached = [s for s in cached_syms if s not in used_symbols and s not in candidates]
                if fresh_cached:
                    candidates.extend(rand.sample(fresh_cached, k=min(3, len(fresh_cached))))

        # Add random eligible daily A-share symbols for on-demand fetch
        eligible = _eligible_real_symbols(repo, min_bars=60)
        fresh_eligible = [s for s in eligible if s not in used_symbols and s not in candidates]
        pool = fresh_eligible if fresh_eligible else [s for s in eligible if s not in candidates]
        if pool:
            candidates.extend(rand.sample(pool, k=min(5, len(pool))))

    if not candidates:
        raise NoRealDataError(
            "本地尚无可用 A 股标的，请先在「数据」页同步日K，或切换为内置分钟模拟剧本。"
        )

    for symbol in candidates[:8]:
        frame, note = _fetch_minute_from_sources(
            repo,
            capset,
            symbol,
            bar_interval,
            data_dir=data_dir,
        )
        if frame.is_empty():
            continue
        payload = _build_minute_payload_from_frame(
            repo,
            symbol,
            bar_interval,
            frame,
            note,
            exclude,
            rand,
            scenario_filter=scenario_filter,
            pool_note=pool_note,
        )
        if payload is not None:
            return payload

    raise NoRealDataError(
        f"暂时未能获取到足够的真实 {bar_interval} 分钟K数据，请稍后重试或切换为内置分钟模拟剧本。"
    )


def draw_real_blind_box(
    repo: Any,
    exclude_keys: set[str] | None = None,
    *,
    symbol_pool: SymbolPool = "market",
    scenario_filter: ScenarioFilter = "any",
    playable_bars: int = PLAYABLE_BARS,
    min_warmup: int = MIN_WARMUP_BARS,
    max_warmup: int = MAX_WARMUP_BARS,
    rng: random.Random | None = None,
) -> BlindBoxPayload:
    """Sample a random A-share historical window (forward-adjusted via repo.get_daily)."""
    data_dir: Path | None = None
    store = getattr(repo, "store", None)
    raw_dir = getattr(store, "data_dir", None)
    if raw_dir is not None:
        data_dir = Path(raw_dir)

    pool_note = ""
    if symbol_pool == "watchlist":
        eligible = load_watchlist_symbols(data_dir)
        if not eligible:
            raise NoRealDataError("当前自选股为空，请先在「自选」页添加标的，或切换回全市场盲盒。")
        pool_note = SYMBOL_POOL_LABELS["watchlist"]
    elif symbol_pool == "holdings":
        eligible = load_holdings_symbols(data_dir)
        if not eligible:
            raise NoRealDataError(
                "当前尚无持仓或同花顺交割单记录，请先在「持仓提醒」导入交割单，或切换回全市场盲盒。"
            )
        pool_note = SYMBOL_POOL_LABELS["holdings"]
    else:
        eligible = _eligible_real_symbols(repo, min_bars=min_warmup + playable_bars)
        if not eligible:
            raise NoRealDataError(
                "本地尚无足够的 A 股日K历史数据（至少需 140 个交易日），"
                "请先在「数据」页同步日K，或切换为内置模拟样本。"
            )

    rand = rng or random.Random()
    exclude = exclude_keys or set()
    used_symbols = _used_real_symbols(exclude)
    fresh = [sym for sym in eligible if sym not in used_symbols]
    pool = fresh if fresh else eligible
    candidates = rand.sample(pool, k=min(12, len(pool)))

    for symbol in candidates:
        df = _read_daily_for_symbol(repo, symbol, date(2015, 1, 1), date(2099, 12, 31))
        if df is None or df.is_empty():
            continue
        required_cols = {"date", "open", "high", "low", "close", "volume"}
        if not required_cols.issubset(df.columns):
            continue

        clean = (
            df.select(["date", "open", "high", "low", "close", "volume"])
            .filter(
                pl.col("open").is_finite()
                & pl.col("high").is_finite()
                & pl.col("low").is_finite()
                & pl.col("close").is_finite()
                & (pl.col("open") > 0)
                & (pl.col("high") > 0)
                & (pl.col("low") > 0)
                & (pl.col("close") > 0)
                & pl.col("volume").is_finite()
                & (pl.col("volume") >= 0)
            )
            .sort("date")
        )
        total_len = len(clean)
        min_len = min_warmup + playable_bars
        if total_len < min_len:
            continue

        sample_n = 8 if scenario_filter != "any" else 1
        best_window: pl.DataFrame | None = None
        best_score = -1.0
        for _ in range(sample_n):
            end_pos = rand.randint(min_len - 1, total_len - 1)
            start_pos = max(0, end_pos - (max_warmup + playable_bars) + 1)
            cand = clean.slice(start_pos, end_pos - start_pos + 1)
            cand_warmup = len(cand) - playable_bars
            sc = _score_window_for_filter(
                cand.to_dicts(), cand_warmup, scenario_filter, is_minute=False
            )
            if sc > best_score or best_window is None:
                best_score = sc
                best_window = cand
        window = best_window if best_window is not None else clean.tail(min_len)
        warmup_end = len(window) - playable_bars

        rows = window.to_dicts()
        play_start_date = str(rows[warmup_end]["date"])
        end_date = str(rows[-1]["date"])
        scenario_key = f"real:{symbol}:{play_start_date}:{end_date}"
        if scenario_key in exclude and len(candidates) > 1:
            continue

        bars = [
            BlindBoxBar(
                open=round(float(r["open"]), 4),
                high=round(float(r["high"]), 4),
                low=round(float(r["low"]), 4),
                close=round(float(r["close"]), 4),
                volume=float(round(float(r["volume"]))),
            )
            for r in rows
        ]

        stock_name: str | None = None
        if hasattr(repo, "get_name_map"):
            try:
                name_map = repo.get_name_map([symbol]) or {}
                raw_name = name_map.get(symbol)
                if raw_name:
                    stock_name = str(raw_name).strip()
            except Exception as exc:  # noqa: BLE001 — stock name is optional metadata
                logger.debug("读取股票名称 %s 失败: %s", symbol, exc)
                stock_name = None

        reveal_title = f"{stock_name} ({symbol})" if stock_name else symbol
        blind_tag = rand.randint(1000, 9999)
        notes = [pool_note] if pool_note else ["本地日K库"]
        if scenario_filter != "any":
            notes.append(f"专项:{SCENARIO_FILTER_LABELS[scenario_filter]}")
        return BlindBoxPayload(
            data_source="real",
            bar_interval="1d",
            scenario_key=scenario_key,
            blind_box_label=f"A股盲盒 #{blind_tag}",
            warmup_end=warmup_end,
            bars=bars,
            daily_context=[],
            source_note=" · ".join(notes),
            reveal=BlindBoxReveal(
                title=reveal_title,
                desc=(
                    f"A 股真实历史日K（前复权）· 推演区间 {play_start_date} ~ {end_date}"
                    f"（预热 {warmup_end} 日 / 推演 {playable_bars} 个交易日）"
                ),
                symbol=symbol,
                stock_name=stock_name,
                start_date=play_start_date,
                end_date=end_date,
            ),
        )

    raise NoRealDataError(
        "抽取到的本地 A 股样本有效交易日不足 140 根，请先在「数据」页同步完整日K，或切换为内置模拟样本。"
    )
