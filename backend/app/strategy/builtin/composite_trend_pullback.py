"""叠加策略 composite_trend_pullback（内置组合策略）。"""
from _tech_helpers import TECH_BASIC_FILTER_STOCK

META = {
    "id": "composite_trend_pullback",
    "name": "稳健趋势低吸组合",
    "description": "多头排列 + 回踩MA20反弹 + RSI中轴回踩，聚焦趋势股低吸机会",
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
        {"strategy_id": "bullish_alignment", "weight": 0.35},
        {"strategy_id": "pullback_ma20_bounce", "weight": 0.35},
        {"strategy_id": "rsi_midline_pullback", "weight": 0.3},
    ],
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 63.62,
        "annual_return_pct": 8.97,
        "max_drawdown_pct": -32.07,
        "sharpe": 0.58,
        "win_rate_pct": 32.62,
        "n_trades": 1174,
        "active_years": 6,
        "regime_rank": 23,
    },
}
EXECUTION_BACKEND = "composite"
STOP_LOSS = -0.10
TAKE_PROFIT = 0.25
MAX_HOLD_DAYS = 20
