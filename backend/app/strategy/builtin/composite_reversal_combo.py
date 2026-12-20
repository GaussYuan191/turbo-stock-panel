"""叠加策略 composite_reversal_combo（内置组合策略）。"""
META = {
    "id": "composite_reversal_combo",
    "name": "底部反转共振组合",
    "description": "MACD零下回升 + 长下影反击 + 超跌反弹，关注超跌企稳修复信号",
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
        {"strategy_id": "macd_below_zero_revival", "weight": 0.4},
        {"strategy_id": "long_lower_shadow_reversal", "weight": 0.3},
        {"strategy_id": "oversold_bounce", "weight": 0.3},
    ],
}
EXECUTION_BACKEND = "composite"
