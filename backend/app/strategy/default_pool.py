"""内置策略默认策略池与分组模板。

仅在全新环境 (无 user_data/strategy_pool.json 且无旧偏好 ui_prefs.strategy_pool)
首次初始化时写入种子。已有用户配置绝不覆盖; 用户后续自行添加的策略仅保留本地。
"""
from __future__ import annotations

DEFAULT_BUILTIN_GROUPS: list[dict[str, str]] = [
    {"id": "00b04cdf3c3b4493bbf2d871fc12fc7f", "name": "趋势均线"},
    {"id": "16829237b35b44a8b1a5f2914e7c0b9a", "name": "放量突破"},
    {"id": "882b702f0760403996f11a6522a8d283", "name": "回调低吸"},
    {"id": "1abb54a313134dda940c25b958c97b94", "name": "指标反转"},
    {"id": "2a3d6bfadd5b4d2aab78899c63d7edf9", "name": "涨停短线"},
    {"id": "22d0d7a2306c407babbaf737730f0adf", "name": "叠加组合"},
    {"id": "vq_group_pv_rotation", "name": "量价低波轮动"},
    {"id": "vq_group_fundamental_mf", "name": "基本面多因子"},
]

# Ordered research shortlist (not a performance ranking). Keep the full catalog for
# existing monitors/backtests and manual unarchiving; never rewrite persisted choices.
DEFAULT_ACTIVE_STRATEGIES = (
    "quant_watch_resonance",
    "bullish_alignment",
    "platform_consolidation_breakout",
    "low_volatility_leader",
    "vq_low_turnover_20d",
    "breakout_new_high_60d",
    "comp_bull_growth_value_rev_union",
    "vq_small_cap_low_price",
    "vq_low_vol_high_activity",
    "trend_breakout",
    "comp_bear_value_turn_union",
    "comp_bear_div_lowturn_union",
    "vq_turnover_stability",
    "vq_value_ep_bp",
    "active_limit_gene",
)

DEFAULT_BUILTIN_POOL: list[str] = [
    "vq_small_cap_low_price",
    "vq_small_cap_low_turnover",
    "vq_small_cap_ma_reversion",
    "active_limit_gene",
    "trend_breakout",
    "strong_open",
    "vq_main_small_low_shrink",
    "vq_cash_yield_value",
    "vq_low_turnover_20d",
    "macd_golden",
    "dividend_high_yield",
    "platform_consolidation_breakout",
    "ma_golden_cross",
    "vq_turnover_stability",
    "pullback_ma20_bounce",
    "volume_price_surge",
    "dividend_low_vol",
    "vq_low_leverage",
    "n_day_low_reversal",
    "vq_growth242_small_cap",
    "composite_breakout_resonance",
    "ma_convergence_breakout",
    "composite_trend_pullback",
    "near_limit_up",
    "high_turnover_surge",
    "oversold_reversal",
    "pullback_to_support",
    "dividend_quality_value",
    "vq_low_ps_value",
    "bullish_alignment",
    "vq_low_vol_60d",
    "rsi_midline_pullback",
    "composite_reversal_combo",
    "low_volatility_leader",
    "vq_small_cap_rotation",
    "vq_price_turn_divergence",
    "vq_micro_profit_growth",
    "boll_breakout",
    "vq_pv_divergence_60d",
    "breakout_new_high_60d",
    "vq_small_value_reversal",
    "vq_four_factor_quality_value",
    "vq_low_vol_high_activity",
    "vq_quarterly_dual_growth",
    "vq_seven_factor_quality",
    "long_lower_shadow_reversal",
    "vq_small_cap_profitable",
    "oversold_bounce",
    "vq_value_ep_bp",
    "vq_positive_roe_low_pb",
    "limit_up_momentum",
    "closing_flat_stabilize",
    "broken_board_recovery",
    "macd_below_zero_revival",
    "consecutive_limit_ups",
    "chanlun_trading",
    "custom_30m_reversal_scanner",
    "strong_leader_rotation",
    "quant_watch_resonance",
    "comp_bull_growth_value_rev_union",
    "comp_bear_value_turn_union",
    "comp_bear_div_lowturn_union",
]

DEFAULT_BUILTIN_GROUP_MAP: dict[str, str | None] = {
    # 趋势均线
    "trend_breakout": "00b04cdf3c3b4493bbf2d871fc12fc7f",
    "ma_golden_cross": "00b04cdf3c3b4493bbf2d871fc12fc7f",
    "ma_convergence_breakout": "00b04cdf3c3b4493bbf2d871fc12fc7f",
    "bullish_alignment": "00b04cdf3c3b4493bbf2d871fc12fc7f",
    "low_volatility_leader": "00b04cdf3c3b4493bbf2d871fc12fc7f",
    "strong_leader_rotation": "00b04cdf3c3b4493bbf2d871fc12fc7f",
    # 放量突破
    "quant_watch_resonance": "16829237b35b44a8b1a5f2914e7c0b9a",
    "platform_consolidation_breakout": "16829237b35b44a8b1a5f2914e7c0b9a",
    "volume_price_surge": "16829237b35b44a8b1a5f2914e7c0b9a",
    "high_turnover_surge": "16829237b35b44a8b1a5f2914e7c0b9a",
    "boll_breakout": "16829237b35b44a8b1a5f2914e7c0b9a",
    "breakout_new_high_60d": "16829237b35b44a8b1a5f2914e7c0b9a",
    # 回调低吸
    "pullback_ma20_bounce": "882b702f0760403996f11a6522a8d283",
    "pullback_to_support": "882b702f0760403996f11a6522a8d283",
    "rsi_midline_pullback": "882b702f0760403996f11a6522a8d283",
    "long_lower_shadow_reversal": "882b702f0760403996f11a6522a8d283",
    # 指标反转
    "macd_golden": "1abb54a313134dda940c25b958c97b94",
    "n_day_low_reversal": "1abb54a313134dda940c25b958c97b94",
    "oversold_reversal": "1abb54a313134dda940c25b958c97b94",
    "oversold_bounce": "1abb54a313134dda940c25b958c97b94",
    "macd_below_zero_revival": "1abb54a313134dda940c25b958c97b94",
    "chanlun_trading": "1abb54a313134dda940c25b958c97b94",
    "custom_30m_reversal_scanner": "1abb54a313134dda940c25b958c97b94",
    # 涨停短线
    "active_limit_gene": "2a3d6bfadd5b4d2aab78899c63d7edf9",
    "strong_open": "2a3d6bfadd5b4d2aab78899c63d7edf9",
    "near_limit_up": "2a3d6bfadd5b4d2aab78899c63d7edf9",
    "limit_up_momentum": "2a3d6bfadd5b4d2aab78899c63d7edf9",
    "broken_board_recovery": "2a3d6bfadd5b4d2aab78899c63d7edf9",
    "consecutive_limit_ups": "2a3d6bfadd5b4d2aab78899c63d7edf9",
    # 叠加组合
    "composite_breakout_resonance": "22d0d7a2306c407babbaf737730f0adf",
    "composite_trend_pullback": "22d0d7a2306c407babbaf737730f0adf",
    "composite_reversal_combo": "22d0d7a2306c407babbaf737730f0adf",
    "comp_bull_growth_value_rev_union": "22d0d7a2306c407babbaf737730f0adf",
    "comp_bear_value_turn_union": "22d0d7a2306c407babbaf737730f0adf",
    "comp_bear_div_lowturn_union": "22d0d7a2306c407babbaf737730f0adf",
    # 量价低波轮动
    "vq_small_cap_low_price": "vq_group_pv_rotation",
    "vq_small_cap_low_turnover": "vq_group_pv_rotation",
    "vq_small_cap_ma_reversion": "vq_group_pv_rotation",
    "vq_main_small_low_shrink": "vq_group_pv_rotation",
    "vq_low_turnover_20d": "vq_group_pv_rotation",
    "vq_turnover_stability": "vq_group_pv_rotation",
    "vq_low_vol_60d": "vq_group_pv_rotation",
    "vq_small_cap_rotation": "vq_group_pv_rotation",
    "vq_price_turn_divergence": "vq_group_pv_rotation",
    "vq_pv_divergence_60d": "vq_group_pv_rotation",
    "vq_low_vol_high_activity": "vq_group_pv_rotation",
    # 基本面多因子
    "vq_cash_yield_value": "vq_group_fundamental_mf",
    "vq_low_leverage": "vq_group_fundamental_mf",
    "vq_growth242_small_cap": "vq_group_fundamental_mf",
    "vq_low_ps_value": "vq_group_fundamental_mf",
    "vq_micro_profit_growth": "vq_group_fundamental_mf",
    "vq_small_value_reversal": "vq_group_fundamental_mf",
    "vq_four_factor_quality_value": "vq_group_fundamental_mf",
    "vq_quarterly_dual_growth": "vq_group_fundamental_mf",
    "vq_seven_factor_quality": "vq_group_fundamental_mf",
    "vq_small_cap_profitable": "vq_group_fundamental_mf",
    "vq_value_ep_bp": "vq_group_fundamental_mf",
    "vq_positive_roe_low_pb": "vq_group_fundamental_mf",
    # 未分组
    "dividend_high_yield": None,
    "dividend_low_vol": None,
    "dividend_quality_value": None,
    "closing_flat_stabilize": None,
}


def build_default_pool_state(added_at: str) -> dict:
    """构造全新环境默认策略池快照 (v2)。"""
    return {
        "version": 2,
        "revision": 0,
        "groups": [dict(g) for g in DEFAULT_BUILTIN_GROUPS],
        "pool": list(DEFAULT_ACTIVE_STRATEGIES),
        "meta": {
            sid: {
                "group": DEFAULT_BUILTIN_GROUP_MAP.get(sid),
                "archived": sid not in DEFAULT_ACTIVE_STRATEGIES,
                "archived_at": added_at if sid not in DEFAULT_ACTIVE_STRATEGIES else None,
                "added_at": added_at,
            }
            for sid in DEFAULT_BUILTIN_POOL
        },
    }
