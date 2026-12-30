# AI 交易分析（AI Trade Analysis）页面：产品需求与技术实现方案

> 文档状态：需求补充与设计定稿（待实施）
> 目标路由：`/trade-ai-analysis`（侧栏「选股与研究」分组，紧邻「选股」）
> 目标版本：基于当前 `turbo-stock-panel v0.7.6` 架构设计，遵循 [`CONTRIBUTING.md`](../CONTRIBUTING.md) 与 [`secondary-development.md`](secondary-development.md)

---

## 1. 背景、定位与产品目标

### 1.1 核心痛点

1. **存在“知行偏差”，主观认知与真实成交脱节**
   交易者常自述“只做回踩低吸、严格 5% 止损”，但真实交割单往往呈现“追高突破买入、盈利 3% 就跑、亏损 10% 死扛”。仅凭主观描述生成的策略，无法解决真正亏钱的环节。
2. **交割单缺少行情与过程上下文**
   券商导出的交割单只有孤立的日期、代码、买卖价和手续费，缺少：
   - 买入当日的技术形态与大盘环境（`change_pct`、`ma20_bias`、`vol_ratio_5d`、市场阶段）；
   - 持仓期内的最大浮盈（MFE）与最大浮亏（MAE）；
   - 卖出后 3/5/10 个交易日的延续走势（卖飞 vs 躲跌）。
3. **经验难转化为可执行、可回测的策略**
   普通用户手写策略代码门槛高，且容易与平台现有的策略选股页、回测引擎和防过拟合诊断割裂。

### 1.2 产品定位

将「AI 交易分析」打造为 **「交割单复盘 → 交易习惯诊断 → AI 策略提炼与优化 → 策略入库选股 → 历史回测验证」** 的一站式闭环工作台。

核心产品原则：

- **客观统计归 Python，洞察归纳归 LLM**：所有胜率、盈亏比、MFE/MAE、卖飞率、特征对比均由确定性后端代码对齐本地行情后计算，**严禁让 LLM 自己编造或心算统计数字**。
- **默认沙盒隔离，不污染实盘台账**：导入交割单默认仅用于本次分析，不自动写入实盘批次监控规则（`/lots`）。
- **可量化边界完全透明**：A 股交易中部分主观要素（题材情绪、盘口五档、消息公告）暂不在日线 `kline_daily_enriched` 中，系统必须显性标注“哪些已代码化、哪些需盘中/人工配合”，绝不静默丢弃。
- **无缝复用平台现有资产**：直接复用交割单解析器、AI Provider 适配、策略安全校验器、策略引擎、选股页与历史回测页，不平行建设第二套逻辑。

### 1.3 与现有页面的边界划分

| 现有页面 | 职责 | 本页面与它的协作方式 |
| --- | --- | --- |
| 批次持仓（`/lots`） | 实盘持仓批次、止盈止损规则、已平仓台账（`closed_trades.json`） | **只读引用**已有已平仓台账与当前持仓作为导入来源之一；默认不反向写入 |
| 交易日志（`/journal`） | 每日复盘、心态、纪律分、行为标签 | Phase 2 可选拉取同时间段的心态/纪律分/行为标签作为归因佐证 |
| 选股（`/screener`） | 策略日常运行、调参、叠加过滤条件、监控 | 生成的策略保存为 `data/strategies/ai/ai_ta_*.py` 后无缝出现，支持 `?strategy=<id>` 直达定位 |
| 策略回测（`/backtest`） | 单策略正式回测、参数优化、Walk-Forward、DSR 防过拟合诊断 | 保存后一键跳转 `/backtest?strategy=<id>`，自动预选策略并继承风控参数 |
| 历史回测（`/backtest-history`） | 多策略批量历史回测与横向对比 | 支持 `/backtest-history?strategy=<id1>,<id2>`，便于“习惯还原版 vs AI 优化版”同屏 A/B 对比 |

---

## 2. 核心业务流程

```mermaid
flowchart LR
    A["1. 提交交割单与交易习惯"] --> B["2. 确定性行情对齐与量化诊断"]
    B --> C["3. AI 深度分析与优化建议"]
    C --> D["4. 策略代码化与校验微调"]
    D --> E["5. 一键入库与选股/回测闭环"]

    E --> F["策略选股 /screener"]
    E --> G["策略回测 /backtest"]
    E --> H["历史回测对比 /backtest-history"]
    G -. "Phase 2: 回测结果回喂二次优化" .-> C
```

核心交互时序（前后端解耦、流式保活）：

```mermaid
sequenceDiagram
    actor User as 交易者
    participant UI as AI交易分析页
    participant API as trade_ai_analysis API
    participant Lots as lots.parse_broker_csv
    participant Repo as 本地行情仓库
    participant AI as ai_provider (LLM)
    participant Strat as 策略引擎与校验器

    User->>UI: 上传交割单 + 填写交易习惯/买点/卖点
    UI->>API: POST /parse-trades (沙盒模式)
    API->>Lots: 解析 CSV/TSV + 过滤非买卖 + 去重
    API-->>UI: FIFO 配对回合预览 + 异常/重复明细

    UI->>API: POST /diagnose
    API->>Repo: 对齐 kline_daily_enriched / 指数 / 市场阶段
    API-->>UI: 确定性诊断看板 (MFE/MAE/卖飞/特征对比)

    UI->>API: POST /ai/analyze/stream (脱敏数据 + 习惯)
    API->>AI: 流式调用 + 心跳保活
    AI-->>UI: 风格画像 / 知行对照表 / P0-P2 优化建议

    User->>UI: 勾选要采纳的优化建议，点击生成策略
    UI->>API: POST /ai/generate-strategy/stream
    API->>AI: 注入精简策略指南 + 当前可用信号目录
    API->>Strat: AST/META/入口校验 (失败自动修复 ≤ 2 次)
    API-->>UI: 策略规则卡 + 可量化边界 + Python 源码

    User->>UI: 点击「保存到策略库」
    UI->>API: POST /save-strategy
    API->>Strat: 写盘 data/strategies/ai/ai_ta_*.py + reload + 清缓存 + 登记池
    API-->>UI: strategy_id + 跳转链接
```

---

## 3. 产品需求详细设计（A 股实战视角补充）

### 3.1 交割单提交与预处理

#### 4 种输入入口

1. **券商 CSV/TSV 文件上传或粘贴文本**
   复用现有 `app.strategy.lots.parse_broker_csv`（已支持同花顺 THS、东方财富、通达信导出格式，自动识别 UTF-8 / GB18030 / GBK，自动过滤打新、分红、逆回购、银证转账等非买卖记录，指纹去重并自动补全 `.SH/.SZ/.BJ` 后缀）。
   - **PM 补充**：Phase 2 支持 `.xlsx` 文件解析与“手动表头列映射”兜底（应对冷门券商非常规表头）。
2. **一键导入系统已有平仓台账**
   读取 `GET /api/lots/closed`（`data/user_data/closed_trades.json`）及可选当前持仓 `GET /api/lots`，支持按**账户**、**成交日期区间**筛选。
3. **手动录入/编辑典型成交样本**
   支持录入标的、买/卖方向、日期、价格、数量、手续费，方便小样本快速体验或补充交割单缺失的某笔关键交易。
4. **增量追加模式**（依托历史会话）
   支持在历史分析会话上继续导入新月份交割单，对比交易习惯是否改善。

#### 沙盒隔离与配对口径

- **沙盒隔离开关（默认开启）**：仅在内存中解析与分析，不写入 `/lots`、不派生监控规则。用户可显式勾选“同时归档到平仓台账”。
- **FIFO 先进先出配对**：
  - 支持多次加仓、分批止盈止损、做 T 场景；提供「独立配对回合」视图（默认）与「同标的波段归并」视图；
  - 显性区分三类记录：
    - **已配对完整回合**（含买入与卖出，参与核心统计）；
    - **当前未平仓**（仅统计截至最新日线的浮动盈亏，不混入已实现胜率）；
    - **未匹配到历史买入的孤立卖出**（单独列表提示，**严禁伪造买入价与盈亏**）。
- **A 股口径约束**：
  - 交割单成交价是**原始价**，计算实际盈亏、手续费占比使用原始价口径；
  - 与 `kline_daily_enriched` 对齐指标时，均线/动量/MACD 等使用前复权口径，涨跌停判定使用 `raw_close` / `limit_up_price`；
  - 持仓天数同时记录**自然日**与**真实 A 股交易日**（窗口与回测均以交易日为准）。
- **样本量分级提示**：
  - `< 10` 笔已配对回合：显性黄色提示“**小样本参考**：交割单统计波动较大，策略生成将以您的自述规则为主、交割单仅作辅助参考”；
  - `10 ~ 29` 笔：“中等样本：具备初步特征参考价值”；
  - `>= 30` 笔：“较充足样本：支持更稳健的分位数止损与过滤建议”。

#### LLM 隐私脱敏（默认开启）

- 发送给外部 LLM 前，强制剥离资金账号、客户号、姓名、证券备注中的敏感词。
- 提供 **「高度脱敏」开关（默认开启）**：
  - 股票代码替换为匿名编号（如 `STOCK_01`、`STOCK_02`）；
  - 绝对盈亏金额、本金规模替换为**收益率 `%`、R 倍数、特征分位数**；
  - 仅传输技术指标与相对比例，不泄露用户真实资金体量与实盘持仓隐私。

---

### 3.2 交易习惯、买点、卖点与约束（结构化 + 自然语言双轨）

支持保存多套**个人交易画像预设**（例如“短线首阴打法”、“中线趋势波段”、“ETF 网格低吸”），下次导入交割单可直接复用。

#### A. 交易风格与标的池偏好（映射 `META.basic_filter`）

| 字段 | 选项/类型 | 策略映射 |
| --- | --- | --- |
| 持仓周期风格 | 超短（1–3 交易日）/ 短线波段（3–10 日）/ 中线趋势（10–40 日）/ 中长线（>40 日） | 指导 `MAX_HOLD_DAYS` 与均线周期 |
| 可交易板块 | 沪主板 / 深主板 / 创业板 / 科创板 / 北交所（多选） | `META.basic_filter.boards` |
| 风险剔除 | 排除 ST（默认开）、排除上市不足 N 日次新（默认 30/60） | `exclude_st`、`exclude_new_days` |
| 流动性与价格 | 股价区间、最小日成交额（默认 5000 万）、市值区间 | `price_min/max`、`amount_min`、`market_cap_min` |

#### B. 买点习惯（进场逻辑）

- **快捷形态标签（多选）**：
  - 均线回踩（MA5 / MA10 / MA20 / MA60）
  - 放量突破前高 / 平台
  - 缩量回调企稳
  - 涨停后首阴 / 反包
  - 强势连板接力
  - MACD / KDJ 金叉或底背离
  - 超跌乖离反抽
  - 均线多头趋势排列
- **买入执行时机**（直接映射回测 `entry_fill`）：
  - 尾盘确认买入（`close_t`）
  - 次日开盘买入（`open_t+1`）
- **大盘环境择时要求**（映射 `META.backtest_regime_states`）：
  - 不限环境 / 仅主升进攻期出手 / 震荡期谨慎 / 冰点弱势期空仓

#### C. 卖点习惯（出场与风控纪律 — 直接映射 `StrategyDef` 常量）

| 卖点项 | 用户输入含义 | 映射策略常量 | 数值口径约束 |
| --- | --- | --- | --- |
| 固定止损 | 跌破买入价 X% 止损 | `STOP_LOSS` | **负小数**（如 `-0.07` 表示 `-7%`） |
| 固定止盈 | 盈利达到 X% 止盈 | `TAKE_PROFIT` | **正小数**（如 `0.15` 表示 `+15%`） |
| 移动止损 | 从持仓最高价回撤 X% 离场 | `TRAILING_STOP` | **正小数**（如 `0.08` 表示回撤 `8%`） |
| 移动止盈（激活） | 浮盈先达到 A% 才启动移动止盈 | `TRAILING_TAKE_PROFIT_ACTIVATE` | **正小数**（如 `0.12`） |
| 移动止盈（回撤） | 激活后从最高浮盈回撤 D% 兑现 | `TRAILING_TAKE_PROFIT_DRAWDOWN` | **正小数**且必须 `<= activate` |
| 时间止损 | 最多持有 N 个交易日 | `MAX_HOLD_DAYS` | 正整数（交易日） |
| 技术破位卖出 | 跌破 MA5/10/20、死叉等 | `EXIT_SIGNALS` 或 `RULES` | 仅引用当前已注册信号（`signal_*` / `csg_*`） |
| 卖出执行时机 | 收盘判定 / 次日开盘卖出 | 回测 `exit_fill` | `close_t` / `open_t+1` |

#### D. 仓位、回撤与交易约束（要求）

- **仓位与资金偏好**：最大同时持股数（如 3~5 只 → `max_positions`）、最大总仓位（`max_exposure_pct`）、回测参考资金（`initial_capital`）。
- **优化取向**（单选）：胜率优先 / 盈亏比优先 / 回撤控制优先 / 夏普均衡。
- **明确禁止项**（多选 + 自定义）：
  - 不追当日涨幅 > 6% / > 7% 的票
  - 不买一字涨停板
  - 不买高位连板（如 >= 3 连板）
  - 单日换手率上限（如 > 20% 剔除）
- **自由文本补充**：用户的交易心得、近期困惑、特殊战法逻辑（如“只做业绩预增后的第一次回调”）。

---

### 3.3 确定性交割单诊断看板（零 LLM 幻觉）

点击「开始分析」后，**先毫秒~秒级返回客观诊断看板**（无需等待 LLM）：

1. **核心绩效指标卡**
   总回合数 / 已配对数、胜率、盈亏比、盈利因子（Profit Factor）、单笔期望收益率、平均持仓交易日（盈利单 vs 亏损单对比）、累计已实现盈亏、手续费占毛利比例。
2. **盈亏单买入特征对比表**
   基于本地 `kline_daily_enriched` 对比**盈利单均值/中位数 vs 亏损单均值/中位数**：
   - 买入当日：`change_pct`（是否追高）、`ma20_bias`（乖离率）、`vol_ratio_5d`（量比）、`turnover_rate`（换手率）、`rsi_14`、`amplitude`（振幅）；
   - 大盘背景：买入当日上证/沪深 300 涨跌幅与市场阶段（Regime）分布。
3. **持仓过程与卖点质量（MFE / MAE & 卖后追踪）**
   - **MAE（持仓最大浮亏）分布**：用客观分位辅助定止损。例：“盈利单中 80% 持仓期最大回撤不超过 `-4.8%`，但亏损单平均扛到 `-11.2%`”。
   - **MFE（持仓最大浮盈）落袋率**：`实际收益 / MFE`，诊断“盈利拿不住、卖太早”还是“大幅坐过山车”。
   - **卖出后 3 / 5 / 10 个交易日走势**：统计卖飞率（卖后继续大涨）与躲跌率（卖后显著下跌）。
4. **按时间与市场阶段（Regime）拆解**
   按月度、按大盘阶段展示成交笔数、胜率与收益，定位“只在主升期赚钱、震荡市反复磨损”或“某几个月情绪化高频交易”。
5. **典型案例表（Top 5 盈利 & Top 5 亏损）**
   展示买卖日期、收益率、持仓交易日、MFE/MAE、买入日关键指标。点击股票代码直接调用宿主公共 `openStockPreview()` 弹出 K 线图复盘。
6. **本地行情缺口降级提示**
   若交割单日期跨度内本地日 K 不全，显性提示：“已成功对齐 `N / M` 笔交易；缺失区间 `YYYY-MM-DD ~ YYYY-MM-DD`”。未对齐指标统一返回 `null` 并展示 `—`，**严禁伪造为 `0`**，并提供前往数据页或后台补齐入口。

---

### 3.4 AI 深度分析、优化建议与策略生成

#### AI 分析报告结构（流式输出，支持导出 Markdown）

1. **真实风格画像与核心盈利来源（Edge）**：用 3–5 句话概括你实际上靠什么赚钱（如“中大盘趋势波段 + 温和放量突破”）。
2. **知行一致性对照表**：
   - 列：`维度` | `您的自述习惯` | `交割单客观表现` | `偏差评级（一致/轻微偏差/显著偏差）` | `影响说明`
3. **关键失血点诊断（Leak）**：定位 2–4 个最伤绩效的问题（如追高、扛单、卖飞、高频磨损、逆势重仓），每条必须引用诊断看板中的真实统计数字。
4. **分级优化建议（结构化可勾选卡片）**：
   - **P0（风控止血）**：如“将止损收紧至 `-6%`（依据盈利单 80% 分位 MAE）并引入 `MAX_HOLD_DAYS=10`”；
   - **P1（买点提纯）**：如“过滤 `change_pct > 0.06` 或 `ma20_bias > 0.12` 的追高信号”；
   - **P2（卖点与仓位优化）**：如“盈利超 `+12%` 后启用回撤 `5%` 移动止盈，避免坐过山车”。
   - **交互亮点**：每条建议带 **复选框**，用户可自主决定采纳哪些建议合入最终策略，而不是被 AI 强行改写。

#### 双版本策略生成（支持 A/B 对比）

- **AI 优化策略（主推，`mode: "optimized"`）**：保留用户核心交易框架 + 合入用户勾选的 P0/P1/P2 优化建议。
- **习惯还原策略（可选对照，`mode: "faithful"`）**：尽量忠实还原用户原有买卖习惯，用于和「AI 优化版」在 `/backtest-history` 同屏做 A/B 历史对比，用数据证明优化是否真的有效。

#### 策略预览与可量化边界透明化

- **可读策略卡片**：展示策略名称、一句话逻辑、基础过滤条件、`META.params` 参数表、`META.scoring` 评分权重、风控常量、`RULES` 规则列表。
- **可量化边界声明**：显性分为两栏：
  - ✅ **已代码化规则**：基于 `kline_daily_enriched` 日线字段、`filter_history` 多日形态、以及当前已注册信号（`signal_*` / `csg_*`）；
  - ⚠️ **暂不可日线量化、需盘中/人工配合项**：如盘口五档、盘中分时情绪、题材龙头切换、突发公告消息等，同时写入策略文件的 `RULES` 注释区。
- **安全校验与自动修复**：生成后后端自动调用现有 AST/META/入口校验（复用 `app.strategy.ai_generator`），失败时自动携带错误信息让 LLM **最多自修复 2 次**。
- **源码折叠与多轮微调**：默认折叠 Python 源码（展开可查/可手改），底部提供自然语言追问输入框（如“把均线从 MA20 改成 MA10”、“增加换手率小于 15% 的过滤”），每次微调都重新过校验。

---

### 3.5 入库策略页与历史回测闭环

- **策略入库**：
  - 写入 `data/strategies/ai/ai_ta_<shortid>.py`；
  - 支持选择保存形态：
    - **正式发布**（默认）：`research_only: false`，立即出现在 `/screener`、`/backtest`、`/backtest-history`、`/monitor`；
    - **研究草稿**：`research_only: true`，仅研究/回测验证后再到策略页点击发布。
  - ID 冲突保护：新建模式默认生成唯一 ID，若目标 ID 已存在则拒绝静默覆盖，需显式选择“另存新版本”或“更新当前策略”。
- **保存后一键直达（URL 上下文透传）**：
  - 「去策略页选股」→ `/screener?strategy=<id>`
  - 「去策略回测验证」→ `/backtest?strategy=<id>&entry_fill=<...>&exit_fill=<...>&max_positions=<...>`
  - 「去历史回测对比」→ `/backtest-history?strategy=<id>`（若同时保存了优化版与还原版，则为 `?strategy=<id_opt>,<id_base>` 自动勾选两只做横向对比）
- **分析历史留痕**：
  - 每次分析归档为独立会话（交割单摘要、交易画像快照、诊断统计、AI 报告、已采纳建议、生成的策略 ID 列表与跳转按钮），支持切换回看、增量复盘与删除。

---

## 4. 页面信息架构与 UX 状态设计

### 4.1 导航与布局

- **路由路径**：`/trade-ai-analysis`
- **导航归属**：侧栏 **「选股与研究」** 分组（`group:research-picking`），锚定在 `/screener` 后。
- **菜单名称**：`AI 策略分析`
- **顶部 `PageHeader`**：
  - 标题 + 一句话说明；
  - AI 服务状态徽标（已就绪 / 未配置 → 引导跳转 `/settings` AI 配置）；
  - 「历史记录」抽屉按钮 + 「新建分析」按钮。
- **主工作区 4 步可切换引导条**：
  1. `① 提交交割单与习惯`：宽屏左栏「交割单导入/预览/脱敏开关」，右栏「结构化交易画像与预设管理」；窄屏自动上下堆叠。
  2. `② 诊断看板`：KPI 卡片 → 盈亏特征对比表 → MFE/MAE 与卖后追踪 → 月度/阶段拆解 → Top 案例表。
  3. `③ AI 诊断与建议`：流式报告正文 + 知行一致性表格 + 可勾选的 P0/P1/P2 优化建议卡片。
  4. `④ 策略生成与回测`：策略规则卡 + 可量化边界声明 + 折叠源码与校验状态 + 多轮微调输入框 + 一键入库 + 三大闭环跳转按钮。

### 4.2 必须覆盖的界面状态（遵循 `CONTRIBUTING.md §7`）

| 状态 | 展示与交互 |
| --- | --- |
| AI 未配置 | 仍允许导入交割单并查看「② 确定性诊断看板」；AI 诊断与生成按钮置灰并给出「前往设置 → AI 配置」链接 |
| 空数据 / 首次进入 | 展示简洁指引、示例流程说明与“一键导入已有平仓台账”快捷按钮 |
| 解析部分跳过 / 重复 | 汇总展示成功条数、跳过条数（含原因明细如“逆回购/分红”）、重复跳过条数，允许用户确认后继续 |
| 行情缺失降级 | 明确标出缺失交易日范围及已对齐笔数，不显示假 0 |
| 流式生成中 | 实时追加内容、展示当前阶段文案、提供「停止生成」按钮，后端带心跳保活防代理超时 |
| 校验失败自动修复 | 显示“第 1/2 次自动修复校验问题…”进度；2 次仍失败则保留源码并展示具体报错供人工/追问修复 |
| 重复保存冲突 | 弹窗/提示要求选择“另存为新策略”或“覆盖已有策略”，不静默覆盖 |

---

## 5. 技术架构与实现方案

### 5.1 二次开发分级（最小侵入原则）

遵循 [`docs/secondary-development.md`](secondary-development.md)，主体采用 **L2 扩展**，仅对 4 个核心文件做最小 **L3 接线**：

- **L2 后端扩展**：`backend/app/custom/trade_ai_analysis/`
  - 由 `app/custom` 自动发现机制挂载（`setup(registrar)` 注册 `/api/custom/trade-ai-analysis`）。
  - 已被 [`packaging/tsp.spec`](../packaging/tsp.spec) 中 `datas += [(str(ROOT / "backend" / "app" / "custom"), "app/custom")]` 与 `hiddenimports += collect_submodules("app.custom")` 自动纳入桌面端 EXE 打包。
- **L2 前端扩展**：`frontend/src/custom/trade-ai-analysis/`
  - `extension.tsx` 注册 `/trade-ai-analysis` 路由与导航，使用 `React.lazy` 懒加载 `Page.tsx`。
- **L3 最小核心接线**（向下兼容，不影响现有功能）：
  1. [`frontend/src/lib/navLayout.ts`](../frontend/src/lib/navLayout.ts)：在 `RECOMMENDED_NAV_GROUPS` 的 `group:research-picking` 加入 `/trade-ai-analysis`，在 `ANCHORED_AFTER` 锚定在 `/screener` 后。
  2. [`frontend/src/pages/Screener.tsx`](../frontend/src/pages/Screener.tsx)：读取 `?strategy=<id>` 自动选中对应策略。
  3. [`frontend/src/pages/Backtest.tsx`](../frontend/src/pages/Backtest.tsx)（及 `StrategyBacktest.tsx`）：读取 `?strategy=<id>` 及可选 `entry_fill`/`exit_fill`/`max_positions` 自动预选策略。
  4. [`frontend/src/pages/BacktestHistory.tsx`](../frontend/src/pages/BacktestHistory.tsx)：读取 `?strategy=<id1,id2>` 自动勾选目标策略，方便 A/B 历史对比。
  - 按规范统一在 [`frontend/src/lib/api.ts`](../frontend/src/lib/api.ts) 添加请求封装与类型，在 [`frontend/src/lib/queryKeys.ts`](../frontend/src/lib/queryKeys.ts) 注册查询键。

### 5.2 后端目录结构与模块职责

```text
backend/app/custom/trade_ai_analysis/
├── __init__.py          # EXTENSION_ID = "trade-ai-analysis"、setup(registrar)、薄路由层
├── schemas.py           # Pydantic v2 请求/响应模型与数据契约
├── parser.py            # 复用 lots.parse_broker_csv + 沙盒 FIFO 配对 + 隐私脱敏 sanitize_for_llm()
├── analyzer.py          # 纯 Polars/Python 确定性诊断引擎（行情对齐、MFE/MAE、卖后追踪、特征对比）
├── service.py           # AI 流式诊断、策略生成（含自动校验与 ≤2 次自修复）、微调、入库编排
├── store.py             # 会话与交易画像预设原子持久化（防路径穿越校验）
└── prompts/
    ├── diagnose_system.md
    ├── strategy_gen_system.md
    └── strategy_refine_system.md
```

**关键复用清单（严禁重复实现）**：

| 能力 | 现有模块 |
| --- | --- |
| 券商交割单 CSV/TSV 解析与编码识别 | `app.strategy.lots.parse_broker_csv` |
| 系统已平仓台账与当前批次读取 | `app.strategy.lots.load_closed_trades` / `load_all` |
| LLM 文本/流式调用（兼容 OpenAI/Codex） | `app.services.ai_provider` |
| NDJSON 流式心跳保活 | `app.services.ndjson_heartbeat.with_heartbeat` |
| 精简策略编写规范与当前信号目录 | `app/strategy/prompts/strategy-guide-compact.md` + `app.strategy.custom_signals` |
| 策略安全校验、META/入口校验 | `app.strategy.ai_generator` |
| 策略写盘、重载、缓存清理、池登记 | 复用 `app.api.strategy._save_strategy_code` 抽出的共享核心逻辑（或调用同一服务函数），不复制代码 |
| 交易日历与北京时间口径 | `app.market_time` |

### 5.3 API 契约清单

前缀：`/api/custom/trade-ai-analysis`

| Method | Path | 职责 | 关键入参 / 出参 | 错误处理 |
| --- | --- | --- | --- | --- |
| `GET` | `/status` | 环境就绪检测 | 出：AI 配置状态、本地 `closed_trades` 条数、行情最新日期 | — |
| `POST` | `/parse-trades` | 解析交割单 + 沙盒 FIFO 配对 | 入：`source`（`csv` / `closed_trades` / `manual`）、`content_base64` / `content_text` / 筛选条件、`pair_mode`；出：`paired_trades`、`open_lots`、`unmatched_sells`、`skipped`、`duplicate_count`、`warnings` | `400` 格式/编码错误 |
| `POST` | `/diagnose` | 确定性行情对齐与诊断计算 | 入：`paired_trades`、`open_lots`；出：`TradeDiagnosisReport` + `coverage`（已对齐数、缺失日期区间） | `400` 空样本 |
| `POST` | `/ai/analyze/stream` | AI 流式诊断与建议 | 入：`diagnosis`、`profile`、`privacy_mode`（`strict` / `standard`）；出：NDJSON 流（`meta` / `delta` / `structured` / `done` / `error`） | `503` AI 未配置 |
| `POST` | `/ai/generate-strategy/stream` | 生成策略草案 + 自动校验修复 | 入：`profile`、`diagnosis`、`accepted_suggestions`、`mode`（`optimized` / `faithful`）、`privacy_mode`；出：NDJSON 流（`status` / `delta` / `validation` / `result` / `error`） | `503` AI 未配置 |
| `POST` | `/ai/refine-strategy/stream` | 多轮对话微调策略 | 入：`code`、`instruction`、`history`、`profile`；出：NDJSON 流（同上，含重新校验结果） | `400` 指令为空 |
| `POST` | `/save-strategy` | 保存策略到 `data/strategies/ai/`（需 `require_management`） | 入：`code`、`strategy_id`、`name`、`description`、`mode`（`create` / `update`）、`research_only`、`session_id`；出：`strategy_id`、`path`、`links`（`/screener` / `/backtest` / `/backtest-history`） | `400` 校验失败/ID 冲突 |
| `GET/PUT/DELETE` | `/profiles[/{profile_id}]` | 交易画像预设 CRUD | 原子读写 `profiles.json` | `400` ID 非法 / `404` |
| `GET/POST/DELETE` | `/sessions[/{session_id}]` | 分析会话历史 CRUD | 原子读写 `sessions/<id>.json` | `400` ID 非法 / `404` |

### 5.4 核心数据模型与持久化

存储目录：`data/user_data/trade_ai_analysis/`（已在 `.gitignore` 中，不提交 Git）

```text
data/user_data/trade_ai_analysis/
├── profiles.json              # 个人交易画像预设列表
└── sessions/
    └── ta_<ts>_<hex>.json     # 单次分析会话快照（含交割单摘要、诊断、AI 报告、关联策略 ID）
```

关键字段结构示意：

```json
{
  "TradingProfile": {
    "id": "pf_short_pullback",
    "name": "短线回踩波段",
    "holding_style": "short_swing",
    "boards": ["沪主板", "深主板", "创业板"],
    "exclude_st": true,
    "exclude_new_days": 30,
    "price_min": 5,
    "price_max": 120,
    "amount_min": 50000000,
    "entry_tags": ["ma_pullback", "shrink_volume_stabilize"],
    "entry_fill": "close_t",
    "regime_states": ["offense", "震荡偏强"],
    "stop_loss_pct": -7.0,
    "take_profit_pct": 18.0,
    "trailing_stop_pct": 8.0,
    "trailing_tp_activate_pct": 12.0,
    "trailing_tp_drawdown_pct": 5.0,
    "max_hold_days": 10,
    "exit_fill": "close_t",
    "max_positions": 4,
    "max_exposure_pct": 1.0,
    "initial_capital": 200000,
    "optimization_goal": "sharpe_balanced",
    "forbidden_rules": ["不追当日涨幅>6%", "不买一字涨停"],
    "notes": "自由文本描述..."
  }
}
```

### 5.5 金融数据口径与缓存一致性检查

1. **单位与符号契约**（遵循 [`CONTRIBUTING.md §3`](../CONTRIBUTING.md#3-data-contracts-that-must-not-be-mixed)）：
   - `kline_daily_enriched.change_pct`：小数比例（`0.0366` = `3.66%`），仅在前端展示和报告文本中格式化为 `%`；
   - `kline_daily_enriched.turnover_rate`：百分数值（`5.0` = `5%`）；
   - 交割单盈亏与手续费：原始成交价口径；
   - 策略风控常量：`STOP_LOSS` 为负小数（`-0.07`），`TAKE_PROFIT` / `TRAILING_STOP` / `TRAILING_TAKE_PROFIT_ACTIVATE` / `TRAILING_TAKE_PROFIT_DRAWDOWN` 为正小数，且保存前校验 `drawdown <= activate`。
2. **缓存失效链路**（遵循 [`CONTRIBUTING.md §6.1`](../CONTRIBUTING.md#61-cache-consistency)）：
   - 策略保存成功后按顺序触发：`engine.reload()` → `strategy_fingerprint.invalidate_strategy_fingerprint()` → `strategy_cache.clear_cache()` → `monitor_engine.invalidate_strategy_state()` → `paper_watch.sync_from_state()`；
   - 前端保存成功后同步调用 `queryClient.invalidateQueries()` 刷新策略列表查询键，确保跳转 `/screener` 与 `/backtest` 立即可见。
3. **Web 与桌面打包 EXE 一致性**（遵循 [`CONTRIBUTING.md §8.1`](../CONTRIBUTING.md#81-web-source-vs-packaged-desktop-sysfrozen--exe-parity)）：
   - 提示词模板统一通过 `Path(__file__).resolve().parent / "prompts" / "<file>.md"` 加载，禁止引用仓库根目录路径；
   - 数据目录统一使用 `settings.data_dir`；
   - 实施后必须通过 `uv run pytest tests/test_packaging_spec.py` 验证所有非 `.py` 运行时资源完整纳入 `packaging/tsp.spec`。

---

## 6. 分期实施路线图

| 阶段 | 目标 | 包含范围 |
| --- | --- | --- |
| **Phase 1（MVP）** | 打通完整端到端闭环 | CSV/TSV 交割单上传/粘贴 + 系统 `closed_trades` 导入 + 手动录入；沙盒 FIFO 配对与脱敏开关；结构化交易画像与预设保存；确定性诊断看板（指标卡/特征对比/MFE-MAE/卖飞追踪/Top 案例）；AI 流式诊断 + 可勾选优化建议；AI 策略生成（含校验自修复）+ 多轮微调；一键入库 `data/strategies/ai/` + 跳转 `/screener`、`/backtest`、`/backtest-history`；会话历史留痕 |
| **Phase 2（闭环增强）** | 提升验证效率与覆盖度 | 「习惯还原版 vs AI 优化版」双策略一键生成与 `/backtest-history` A/B 对比；页内一键快速回测并将结果 + 防过拟合指标（DSR/集中度）回喂 AI 做二次优化；联动 `/journal` 复盘日志心态/纪律分/行为标签；支持 `.xlsx` 交割单与自定义列映射模板 |
| **Phase 3（进阶演进）** | 长期交易纪律闭环 | 定期增量复盘（对比本月实盘成交 vs 策略理论信号，量化执行偏差）；联动自定义仓位策略（`PositionSizingPolicy`）输出仓位规则建议 |

---

## 7. 测试与验收标准

### 7.1 后端单元测试（`backend/tests/`）

1. **`parser.py` 测试**：
   - 同花顺/通用 CSV 编码（UTF-8/GBK）解析、非买卖操作过滤、重复指纹跳过；
   - FIFO 配对：单买单卖、分批买入分批卖出、做 T 场景、孤立卖出（断言 `buy_price=None`、`realized_pnl=None`，不伪造盈亏）；
   - 隐私脱敏：确认高度脱敏后输出不含原始资金账号、真实股票代码与绝对金额。
2. **`analyzer.py` 测试**：
   - 固定行情样本上的数值断言：买入日指标对齐、交易日持仓天数、MFE/MAE、卖后 3/5/10 交易日收益；
   - 本地行情缺失时正确返回覆盖率与缺失区间，相关字段为 `None` 而非 `0`。
3. **`service.py` 与 `store.py` 测试**：
   - 生成策略校验失败触发自动修复重试（上限 2 次）及超限失败降级；
   - `save-strategy` 在 `create` 模式下遇到重复 ID 拒绝覆盖（400）；
   - `session_id` / `profile_id` 路径穿越输入 fail-closed 拒绝；
   - 打包守卫：`uv run pytest tests/test_packaging_spec.py`。

### 7.2 前端验证与联调验收

- `pnpm build` 零 TypeScript / Vite 构建错误；
- 全流程端到端手工验收：
  1. 未配置 AI 时仍可完成交割单解析与诊断看板展示；
  2. 提交样本交割单 → 查看诊断看板 → AI 生成报告并勾选建议 → 生成策略并完成一次多轮微调；
  3. 保存到策略库 → 点击「去策略页选股」「去策略回测」「去历史回测对比」均能自动预选该策略并正常运行；
  4. 检查桌面宽屏与窄屏（如 1280px 以下）无横向溢出、表头与对话框操作正常。

常用验证命令：

```bash
cd backend
uv run pytest tests/test_trade_ai_analysis.py tests/test_packaging_spec.py -q
uv run ruff check app/custom/trade_ai_analysis tests/test_trade_ai_analysis.py

cd frontend
pnpm build

git diff --check
```

---

## 8. 风险与边界说明

1. **小样本过拟合风险**
   交割单样本往往只有十几到几十笔，若 AI 根据少数成功案例强行拟合过窄阈值，实盘容易失效。界面需显性提示样本量等级，并引导用户在 `/backtest` 与 `/overfit-lab` 中完成样本外验证、参数稳健性检验与 DSR 评估。
2. **日线策略表达能力边界**
   盘中分时竞价、五档盘口、题材情绪切换、突发公告等主观判断无法直接写入日线策略。必须通过「可量化边界声明」和策略 `RULES` 明确告知用户，避免误以为策略 100% 复现了盘中决策。
3. **跨期除权除息与停牌边界**
   交割单使用原始成交价，若持仓跨越高送转或大额分红除权日，直接用原始价与前复权价混合比较会出现失真。`analyzer.py` 在对齐 MFE/MAE 时应统一价格基准（或检测除权因子跳变并标注警告）。
4. **LLM 调用超时与数据安全**
   使用流式响应 + 心跳保活防止长分析被代理断连；默认开启高度脱敏模式；日志与异常响应中禁止打印完整交割单、API Key 或敏感配置。
