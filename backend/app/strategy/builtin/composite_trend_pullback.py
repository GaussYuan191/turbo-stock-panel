"""叠加策略 composite_trend_pullback（内置组合策略）。"""
META = {
    "id": "composite_trend_pullback",
    "name": "稳健趋势低吸组合",
    "description": "多头排列 + 回踩MA20反弹 + RSI中轴回踩，聚焦趋势股低吸机会",
    "asset_types": ["stock"],
    "timeframes": ["1d"],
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
            "default": 0,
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
}
EXECUTION_BACKEND = "composite"
