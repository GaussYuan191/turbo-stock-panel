"""叠加策略 comp_bull_growth_value_rev_union（内置组合策略）。"""
from _rank_rotation import DEFAULT_BOARDS, vq_basic_filter

META = {
    "id": "comp_bull_growth_value_rev_union",
    "name": "成长小盘+价值反转双引擎牛市",
    "description": "双增长现金流小盘(0.5) + 小盘价值与区间反转(0.5) 并集轮动，叠加 T-1 强势/偏强开仓门控",
    "tags": ["合并优化", "牛市进攻", "成长", "小盘"],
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
        {"strategy_id": "vq_growth242_small_cap", "weight": 0.5},
        {"strategy_id": "vq_small_value_reversal", "weight": 0.5},
    ],
    "backtest_regime_states": ["strong", "lean_strong"],
    "regime_label": "牛市进攻",
    "prior_validation_summary": {
        "period": "2023-06-01~2024-12-31",
        "total_return_pct": 122.36,
        "annual_return_pct": 68.49,
        "max_drawdown_pct": -20.08,
        "sharpe": 2.0,
        "win_rate_pct": 59.77,
        "n_trades": 87,
        "oos_period": "2025-01-02~2026-12-25",
        "oos_annual_return_pct": 14.74,
        "oos_sharpe": 0.7,
    },
}
EXECUTION_BACKEND = "composite"
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = None
