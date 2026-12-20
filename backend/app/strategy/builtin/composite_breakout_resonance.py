"""叠加策略 composite_breakout_resonance（内置组合策略）。"""
from _tech_helpers import TECH_BASIC_FILTER_STOCK

META = {
    "id": "composite_breakout_resonance",
    "name": "放量突破共振组合",
    "description": "平台整理突破 + 均线粘合突破 + 量价齐升，捕捉蓄势变盘放量启动点",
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
        {"strategy_id": "platform_consolidation_breakout", "weight": 0.35},
        {"strategy_id": "ma_convergence_breakout", "weight": 0.35},
        {"strategy_id": "volume_price_surge", "weight": 0.3},
    ],
    "regime_label": "稳健策略",
    "validation_summary": {
        "period": "2021-01-04~2026-12-18",
        "total_return_pct": 96.24,
        "annual_return_pct": 12.48,
        "max_drawdown_pct": -22.45,
        "sharpe": 0.87,
        "win_rate_pct": 45.63,
        "n_trades": 675,
        "active_years": 6,
        "regime_rank": 21,
    },
}
EXECUTION_BACKEND = "composite"
STOP_LOSS = -0.10
TAKE_PROFIT = 0.15
MAX_HOLD_DAYS = 20
