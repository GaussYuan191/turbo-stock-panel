"""叠加策略 comp_bear_div_lowturn_union（内置组合策略）。"""
from _rank_rotation import DEFAULT_BOARDS, vq_basic_filter

META = {
    "id": "comp_bear_div_lowturn_union",
    "name": "红利低波+低换手防守合并",
    "description": "红利低波防守(0.5) + 低换手冷门股(0.5) 并集轮动，兼顾高股息低波与冷门低换手抗跌",
    "tags": ["合并优化", "熊市防守", "红利", "低换手"],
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
        {"strategy_id": "dividend_low_vol", "weight": 0.5},
        {"strategy_id": "vq_low_turnover_20d", "weight": 0.5},
    ],
    "regime_label": "熊市防守",
    "prior_validation_summary": {
        "period": "2023-06-01~2024-12-31",
        "total_return_pct": 50.84,
        "annual_return_pct": 30.78,
        "max_drawdown_pct": -10.15,
        "sharpe": 1.6,
        "win_rate_pct": 51.52,
        "n_trades": 33,
        "oos_period": "2025-01-02~2026-12-25",
        "oos_annual_return_pct": 12.66,
        "oos_sharpe": 0.94,
    },
}
EXECUTION_BACKEND = "composite"
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = None
