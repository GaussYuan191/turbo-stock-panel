"""内置策略目录。

项目随仓库维护的 29 个内置策略存放在本目录，由 ``StrategyEngine`` 以
``source="builtin"`` 加载。``factor_rank_research.py`` 仍保留为旧版
``from app.strategy.builtin.factor_rank_research import ...`` 的向后兼容
转发垫片，``StrategyEngine._load_all()`` 会跳过该垫片以避免与
``app/strategy/research/factor_rank_research.py`` 重复注册。
"""
