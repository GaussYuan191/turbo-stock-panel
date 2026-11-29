"""Blind-box K-line scenario generators for real local A-shares and built-in simulated samples."""
from __future__ import annotations

import logging
import math
import random
from datetime import date
from typing import Any

import polars as pl

from .store import BlindBoxBar, BlindBoxPayload, BlindBoxReveal

logger = logging.getLogger(__name__)

MIN_BARS_REQUIRED = 140
PLAYABLE_BARS = 60
MIN_WARMUP_BARS = 80
MAX_WARMUP_BARS = 200
SIMULATED_WARMUP_END = 199
SIMULATED_EXTRA_WARMUP = 140
SIMULATED_TOTAL_BARS = 259  # indices 0..199 warmup (200 bars), 199..258 playable (60 steps)


class NoRealDataError(RuntimeError):
    """Raised when local A-share history cannot satisfy a blind-box draw."""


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
) -> BlindBoxPayload:
    exclude = exclude_keys or set()
    total = len(SIMULATED_SCENARIO_CONFIGS)
    if scenario_idx is not None:
        chosen_idx = scenario_idx % total
    else:
        available = [
            idx
            for idx, cfg in enumerate(SIMULATED_SCENARIO_CONFIGS)
            if f"sim:{cfg['id']}" not in exclude
        ]
        chosen_idx = available[0] if available else (len(exclude) % total)

    cfg = SIMULATED_SCENARIO_CONFIGS[chosen_idx]
    bars = _build_simulated_bars(cfg)
    return BlindBoxPayload(
        data_source="simulated",
        scenario_key=f"sim:{cfg['id']}",
        blind_box_label=f"模拟盲盒 #{cfg['id']}",
        warmup_end=SIMULATED_WARMUP_END,
        bars=bars,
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


def _used_real_symbols(exclude_keys: set[str]) -> set[str]:
    used: set[str] = set()
    for key in exclude_keys:
        parts = key.split(":")
        if len(parts) >= 2 and parts[0] == "real" and parts[1]:
            used.add(parts[1].upper())
    return used


def draw_real_blind_box(
    repo: Any,
    exclude_keys: set[str] | None = None,
    *,
    playable_bars: int = PLAYABLE_BARS,
    min_warmup: int = MIN_WARMUP_BARS,
    max_warmup: int = MAX_WARMUP_BARS,
    rng: random.Random | None = None,
) -> BlindBoxPayload:
    """Sample a random A-share historical window (forward-adjusted via repo.get_daily)."""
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
        try:
            df = repo.get_daily(symbol, date(2015, 1, 1), date(2099, 12, 31))
        except Exception as exc:  # noqa: BLE001 — skip unreadable symbol and try next candidate
            logger.debug("读取候选日K %s 失败: %s", symbol, exc)
            continue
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

        end_pos = rand.randint(min_len - 1, total_len - 1)
        start_pos = max(0, end_pos - (max_warmup + playable_bars) + 1)
        window = clean.slice(start_pos, end_pos - start_pos + 1)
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
        return BlindBoxPayload(
            data_source="real",
            scenario_key=scenario_key,
            blind_box_label=f"A股盲盒 #{blind_tag}",
            warmup_end=warmup_end,
            bars=bars,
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
