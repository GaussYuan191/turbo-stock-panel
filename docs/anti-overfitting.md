# 策略研究防过拟合方案（第一性原理与 P0–P2 路线图）

本文沉淀了 Turbo Stock Panel (TSP) 策略研究中的防过拟合第一性原理分析、仓库现状体检、研究 SOP，以及系统级改造路线图。


> **2026-12-27 实施复查：** [12 个内置策略：实际修复、逐项 A/B、费用压力与网页验收](strategy-audit-2026-12-27.md)。本路线图中的“已完成”表示功能已落地，并不等于策略在可投资全市场赚钱。固定 24 股的结果不能消除存续偏差，两项缺公告归母利润表，历史重复使用不能当新盲测；不足时拒绝评优。

### 三年日线复核与历史回测入口

[12 项选股条件逐项复验](strategy-confirmation-2026-12-28.md) 比较了 7 个不重叠重启窗口和同一连续三年的两档成本。12 项新增研究参数均默认关闭。复验时每次只切换对应策略的一项条件，保留失败结果，避免将近期收益最高的版本直接设为默认。

[全量日线策略复核](strategy-audit-daily-3y.md) 覆盖本地 58 项日线策略、三倍滑点和在用策略分年重启。历史回测页默认只选在用策略。选择“含已归档”后再全选，可以复核完整日线名单。展示的区间均值是各独立账户累计收益的算术平均。仓位模拟满 252 个交易日才展示年化，全量样本模式不展示账户年化。

- 风格过滤是可选的开仓约束，默认关闭。信号日 T 看 T−1 的市场环境，牛市进攻只允许强势或偏强，熊市防守只允许弱势或偏弱。其余标签不加约束，任何标签都不拦截退出。不能和手动环境过滤叠加。批量结果记录实际使用的状态，单策略详情按相同条件复测。
- 正式回测和批量回测使用完整策略配置生成实验签名，包含成本、复权和环境过滤。实际运行会追加账本记录，读取已完成的批量缓存不会重复计入。更新前的旧签名仍保留。批量缓存同时区分协议版本和本地市场环境文件的变动。
- 当日涨跌停的指标判定价不能充当开盘竞价报价。有原始限价字段时，方向所需报价缺失则拒绝成交。旧格式日线仅能按已有一字板等交易约束模拟。证据中的 `legacy_daily_one_price_only` 表明缺乏完整开盘报价，必须披露这一限制。

## 一、第一性原理：过拟合的 5 个底层根源

任意一段历史行情与财务数据 $\mathcal{D}$ 都由三部分叠加而成：

$$\mathcal{D} = \underbrace{\text{持续性规律（Signal）}}_{\text{可复现的市场机制/风险溢价/行为偏差}} + \underbrace{\text{环境漂移（Regime Shift）}}_{\text{制度与风格变迁}} + \underbrace{\text{随机噪声（Noise）}}_{\text{不可复现的偶然波动}}$$

在假设空间 $\mathcal{H}$（策略逻辑、因子组合、参数网格、过滤条件、AI 改写次数）中搜索最优策略时，高回测收益可能来自 5 类虚假来源：

1. **信息泄漏（Information Leakage）**：决策时点 $T$ 隐式使用了 $T$ 之后才确定的信息（未来价格、事后复权锚点、尚未公告的财报、盘后才定型的收盘排名）。
2. **多重检验与选择偏差（Multiple Testing / Selection Bias）**：在 $N$ 个变体里挑第一名，即便真实 Alpha 全为 0，样本内最大夏普仍随 $\sqrt{2\ln N}$ 膨胀——试得越多，赢家越像噪音。
3. **自由度过载（Degrees of Freedom vs. Effective Sample Size）**：同一日截面高度同涨同跌、持仓跨多日重叠，独立有效样本数远小于表面行数；每多加一条规则/阈值/开关，都在急剧消耗自由度。
4. **微观结构与样本池失真（Execution & Universe Distortion）**：幸存者偏差（缺退市股、静态 ST 标签）、静态前复权失真、把 `close_t` 当成无滑点实盘、低估小盘冲击成本。
5. **反馈污染与单一风格过拟合（Adaptive Overfitting & Regime Bias）**：把测试集/验证集结果反复喂回去改策略或调参，验证集就会退化成训练集；或利润高度集中于单一年份/极少数妖股。

## 二、仓库现状体检

### 已具备的反过拟合防线
- **未来数据抽样审计与指纹留痕**：`backend/app/backtest/evidence.py`（截断 + 扰动重算检测前视泄漏，固化数据/策略/参数 SHA-256）。
- **财务/分红严格点时门控**：`backend/app/backtest/fundamentals.py`（按 `announce_date` 次一交易日生效，缺失值保持 `null`）。
- **多段折外稳健优化与高原诊断**：`backend/app/backtest/robust_optimizer.py`（$R(p)=0.6\cdot\text{median}+0.4\cdot\text{worst}$、`champion_convergence`、`neighborhood_plateau`）；`guards.py` 禁用退化目标并卡死最小交易数。
- **嵌套样本外挖掘 + Purge/Embargo + 发布硬门槛**：`backend/app/backtest/mining.py`（`purge_bars=30`、`embargo_bars=5`，禁止 `exploratory` 发布）。
- **上线后单向守护**：`backend/app/backtest/guardian.py`（只在发布后新数据上复验退化，不反向喂回参数）。
- **统计校正函数**：`backend/app/backtest/stats_v2.py`（Newey-West HAC $t$ 值、BH-FDR $q$ 值、`expected_max_sharpe`、`deflated_sharpe_psr`）。

### 识别出的 6 个真实盲区
1. **DSR 多重检验校正未接入**：`stats_v2.py` 中的 `expected_max_sharpe` 与 `deflated_sharpe_psr` 此前未被优化器、WF、历史回测与跨会话实验账本调用。
2. **`mining-v3` 权重精调存在验证集泄漏**：此前 `_refine_champion_weights` 在 `outer.test_labels` 上枚举最多 64 组权重挑赢家，使外层测试集退化为验证集。
3. **AI 策略迭代器单区间反复试错**：`ai_iterator.py` 此前在同一回测区间连续最多 4 轮看指标改代码，缺少训练/盲测物理隔离与退化否决。
4. **`close_t / close_t` 口径的盘尾前视与滑点敏感度**：仅看 `close_t` 收益而不过 `open_t+1` 与加倍滑点压力测试，容易高估收盘瞬时成交红利。
5. **Walk-Forward 缺 `purge_bars`/`embargo_bars` 且数据层存在静态偏差**：`walkforward.py` 仅隔 `train_end + 1`；静态 `exclude_st` 与静态 `qfq` 存在历史信息偏差。
6. **缺少批量随机化反证与收益集中度体检页面**：难以快速对策略页面新增的自定义/AI 策略做多维随机数据验证。

## 三、立即可执行的「五道防线」研究 SOP

1. **物理划分三段样本**：IS（研发/选参窗，跨牛熊）→ OOS（结构定型后有限次验证）→ Holdout（终极盲测窗，定稿后仅跑 1 次）。
2. **严控策略复杂度**：核心可调参数 $\le 4$ 个、独立硬过滤条件 $\le 5$ 条；优先用相对比值/分位数替代绝对价格阈值。
3. **只用稳健优化 + Walk-Forward + Evidence 审计**：宁选参数高原中央，绝不选尖峰最高点；确认 `lookahead.status == passed`。
4. **强制双口径 + 成本压力测试**：必须通过 `open_t+1 / open_t+1` 且滑点 3×（≥15 bps）测试；优先用 `dynamic`（动态复权）或 `hfq` 对照。
5. **单向模拟盘与策略守护**：上 `/paper` 并入 `StrategyGuardian` 实盘前瞻观察至少 30~60 个交易日。

## 四、系统改造路线图（P0 → P1 → P2）

### P0（本轮落地）
- [x] **DSR 与跨会话实验账本**：新增 `backend/app/backtest/research_ledger.py`（持久化 `user_data/research_ledger.jsonl`），接入 `robust_optimizer.py`、`walkforward.py`、`history_batch.py` 及正式回测入口 `api/backtest.py`。
- [x] **修复 `mining-v3` 权重精调外层测试集泄漏**：在 `mining_runtime.py` 中将变体选择严格限制在 `inner.test_labels`（或 `outer.train_labels` 尾部切分），外层测试集仅对原权重与唯一胜出变体各评估一次。
- [x] **AI 策略迭代器训练/盲测隔离**：`ai_iterator.py` 默认强制 `train_start~train_end` 与锁定 `val_start~val_end`（中间 `purge_days=30`），工具调用硬钳制 `end <= train_end`，迭代结束后仅跑 1 次 `open_t+1` 盲测验收并输出退化判定。
- [x] **防过拟合验证实验室（`/overfit-lab`）**：L2 扩展（`backend/app/custom/overfit_lab/` + `frontend/src/custom/overfit-lab/`），提供大量随机数据验证（随机时间窗口、随机股票子池、随机盲选安慰剂 Monte Carlo、合成零 Alpha 随机 OHLCV 行情反证、双口径/3×滑点压力测试、收益集中度与逐年拆解、DSR 与实验账本），并在 `/screener` 提供一键跳转入口。

### P1（已落地）
- [x] **为 `WalkForwardService` 补齐 `purge_bars` 与 `embargo_bars`**：在 `backend/app/backtest/walkforward.py`、`backend/app/api/backtest.py` 及 `frontend/src/pages/backtest/StrategyWalkForward.tsx` 对齐 `mining.py`，支持滚动折清洗间隔与禁运期防重叠步进（默认 UI `purge=30d / embargo=5d`，底层 API 默认 `0/0` 向后兼容），折预览与结果汇总同步展示 `purge/embargo` 与 DSR 校正信息。
- [x] **项目级「Holdout Vault（锁定盲测仓）」**：新增 `backend/app/backtest/holdout_vault.py`（持久化 `user_data/holdout_vault.json`），提供 `GET/PUT /api/backtest/holdout-vault` 与 `POST /api/backtest/holdout-vault/evaluate`；自动硬截断稳健优化、Walk-Forward、因子挖掘（手动/自动）与 AI 策略迭代器的结束日期，关闭或放宽锁定必须计入 `unlock_count` 与审计日志；前端组件 `HoldoutVaultBar.tsx` 挂载于 `/backtest` 与 `/overfit-lab`。
- [x] **单次 Sharpe vs 累计试验校正 DSR 与收益集中度摘要**：抽离公共模块 `backend/app/backtest/diagnostics.py`，在 `/api/backtest/strategy/run` 与 `/strategy/stream` 完成后挂载 `overfit_diagnostics`（含 DSR、累计试验次数、Top-3 交易/标的占比、剔除 Top-3 净利、盲测重叠提示与复权/ST 口径状态），并在 `StrategyBacktest.tsx` 渲染 `OverfitDiagnosticsStrip.tsx`。

### P2（已落地）
- [x] **历史点时 ST 状态表、退市股治理与正式研究复权基准**：新增 `backend/app/backtest/pit_universe.py`（`data/pit_universe/st_history.parquet` & `delisted_instruments.parquet`），提供 `GET /api/backtest/pit-universe/status`、`POST /api/backtest/pit-universe/scan-local` 及 `import-st`/`import-delisted` 导入接口；在 Matrix（`matrix.py`/`engine.py`）与 Polars（`engine.py`/`strategy/engine.py`）双路径接入点时 `_pit_is_st` 掩码（仅在非空时启用且不污染磁盘矩阵缓存）；`resolve_research_price_basis` 自动检测 `tivelo.pro.dynamic >= 0.1.0a2`（有授权推荐 `dynamic`，无授权降级推荐本地 `hfq`）；`/overfit-lab` 新增「数据底盘治理」卡片与 `qfq vs hfq` 夏普/收益对照审计。
- [x] **零成本 CSCV / PBO（回测过拟合概率）**：在 `backend/app/backtest/stats_v2.py` 新增纯 numpy/itertools 实现的 `compute_cscv_pbo`，在 `robust_optimizer.py` 末尾直接复用阶段一已产出的 `(K × M)` 参数×分块矩阵零额外回测成本输出 `pbo`（含 `logit_histogram` 与风险等级）；前端 `StrategyOptimizer.tsx` 渲染 PBO 概率卡与 Logit SVG 分布图。
