"""叠加策略 composite_reversal_combo（内置组合策略）。"""
from _tech_helpers import TECH_BASIC_FILTER_STOCK

META = {
    "id": "composite_reversal_combo",
    "name": "底部反转共振组合",
    "description": "MACD零下回升 + 长下影反击 + 超跌反弹，关注超跌企稳修复信号",
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": TECH_BASIC_FILTER_STOCK,
    "params": [
        {
            "id": "merge_mode",
            "label": "合并模式",
            "type": "select",
            "options": ["union", "intersect"],
            "default": "intersect",
        },
        {
            "id": "min_confirm",
            "label": "交集最少确认数",
            "type": "int",
            "default": 2,
            "min": 0,
        },
    ],
    "scoring": {},
    "order_by": "score",
    "descending": True,
    "limit": 100,
    "children": [
        {"strategy_id": "macd_below_zero_revival", "weight": 0.4},
        {"strategy_id": "long_lower_shadow_reversal", "weight": 0.3},
        {"strategy_id": "oversold_bounce", "weight": 0.3},
    ],
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 35.48,
        "annual_return_pct": 5.44,
        "max_drawdown_pct": -9.52,
        "sharpe": 0.74,
        "win_rate_pct": 45.99,
        "n_trades": 237,
        "active_years": 6,
        "regime_rank": 33,
    },
}
EXECUTION_BACKEND = "composite"
STOP_LOSS = -0.08
TAKE_PROFIT = 0.20
MAX_HOLD_DAYS = 20
