"""叠加策略 comp_bear_value_turn_union（内置组合策略）。"""
from _rank_rotation import DEFAULT_BOARDS, vq_basic_filter

META = {
    "id": "comp_bear_value_turn_union",
    "name": "低估现金+换手稳定三核防守",
    "description": "低估值EP+BP(0.4) + 现金收益率三十股(0.3) + 换手率稳定八股(0.3) 并集轮动",
    "tags": ["合并优化", "熊市防守", "估值", "换手稳定"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": vq_basic_filter(boards=DEFAULT_BOARDS, exclude_new_days=120),
    "params": [
        {
            "id": "merge_mode",
            "label": "合并模式",
            "type": "select",
            "options": ["union", "intersect"],
            "default": "union",
        },
        {
            "id": "min_confirm",
            "label": "交集最少确认数",
            "type": "int",
            "default": 1,
            "min": 0,
        },
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "children": [
        {"strategy_id": "vq_value_ep_bp", "weight": 0.4},
        {"strategy_id": "vq_cash_yield_value", "weight": 0.3},
        {"strategy_id": "vq_turnover_stability", "weight": 0.3},
    ],
    "regime_label": "熊市防守",
    "prior_validation_summary": {
        "period": "2023-06-01~2024-12-31",
        "total_return_pct": 75.14,
        "annual_return_pct": 44.18,
        "max_drawdown_pct": -12.74,
        "sharpe": 1.75,
        "win_rate_pct": 63.46,
        "n_trades": 52,
        "oos_period": "2025-01-02~2026-12-25",
        "oos_annual_return_pct": 23.56,
        "oos_sharpe": 1.46,
    },
}
EXECUTION_BACKEND = "composite"
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = None
