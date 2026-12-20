"""叠加策略 composite_breakout_resonance（内置组合策略）。"""
META = {
    "id": "composite_breakout_resonance",
    "name": "放量突破共振组合",
    "description": "平台整理突破 + 均线粘合突破 + 量价齐升，捕捉蓄势变盘放量启动点",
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
        {"strategy_id": "platform_consolidation_breakout", "weight": 0.35},
        {"strategy_id": "ma_convergence_breakout", "weight": 0.35},
        {"strategy_id": "volume_price_surge", "weight": 0.3},
    ],
}
EXECUTION_BACKEND = "composite"
