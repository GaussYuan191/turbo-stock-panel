# 资深交易员视角 · 第一性原理系统审计与执行方案

> 基线版本：`Turbo Stock Panel v0.7.3`（`origin/main` · `367fdac`）  
> 约束基准：[CONTRIBUTING.md](../CONTRIBUTING.md) · [docs/secondary-development.md](./secondary-development.md) · [docs/research-workbench-backlog.md](./research-workbench-backlog.md)

> [!NOTE]
> **当前落地状态（2026-12-26）**：**Phase 1（`T01–T04`）** 与 **Phase 2（`T05–T08`）** 已完成开发与验证（默认参数：止损 `5.0%`、`1R = 1.0%`、单股/行业集中度预警 `25%`/`40%`，优先支持**同花顺 THS**交割单 CSV/TSV 导入与去重）；**Phase 3（`T09–T10`）** 仍处于规划阶段。

---

## 一、第一性原理总纲：交易的本质方程与系统现状审计

### 1.1 交易盈亏的第一性原理方程

从资深交易员视角看，任何交易工具的价值都不是“页面数量”或“指标数量”，而是能否持续改善下面这个方程中的每一项：

$$\text{持续盈利} = \bigl(\text{策略期望} \times \text{交易频率} \times \text{资金效率}\bigr) - \text{执行摩擦} - \text{行为漏损} - \text{尾部风险}$$

拆解到 A 股实盘日常，交易员每天做的不是浏览 35+ 个孤立页面，而是运行一个**跨 5 个时段的状态机闭环**：

1. **盘前定调（08:30–09:15）**：今天市场在什么阶段？能动多少仓位？昨晚写了哪些 `If-Then` 预案？持仓今天有哪些财报/解禁/异动风险？
2. **竞价验真（09:15–09:25）**：昨晚预案里的标的是真抢筹还是撤单诱多？板块方向有没有被证实或证伪？
3. **盘中执行与风控（09:30–14:30）**：符合条件时**买多少（1R 风险定仓）**、买前体检过不过？持有标的触没触及**动态止损/保本/止盈**？
4. **尾盘决策（14:30–15:00）**：尾盘 30m 候选有哪些？当日 T+1 可卖持仓要不要减仓或兑现？
5. **盘后对账与晚间迭代（15:00–22:00）**：今天实际成交与策略信号差多少（**滑点与行为漏损**）？哪些错题标签真金白银亏了钱？哪类策略在当前阶段该加权或退役？

```mermaid
flowchart LR
  S1["08:30–09:15 盘前定调"] --> S2["09:15–09:25 竞价验真"]
  S2 --> S3["09:30–14:30 盘中执行与风控"]
  S3 --> S4["14:30–15:00 尾盘决策"]
  S4 --> S5["15:00–17:30 盘后对账与复盘"]
  S5 --> S6["20:00–22:00 晚间研究与迭代"]
  S6 --> S1
```

### 1.2 `v0.7.3` 现有底座盘点（不重复造轮子）

经过前五阶段建设与本轮新环境全链路修复，项目已经具备非常扎实的“投研基础设施”，后续规划**严格复用**以下模块，不平行重建：

| 能力域 | 已具备的核心资产 | 关键文件 |
| --- | --- | --- |
| 选股与策略库 | 57 个内置日线/分钟策略、批量 `run_all`、叠加条件过滤 | [Screener.tsx](../frontend/src/pages/Screener.tsx) |
| 历史与策略回测 | 56 策略批量历史回测、Tivelo 撮合、WFO、稳健性验证、Guardian 守护 | [BacktestHistory.tsx](../frontend/src/pages/BacktestHistory.tsx) · [StrategyGuardian.tsx](../frontend/src/pages/backtest/StrategyGuardian.tsx) |
| 市场环境与主线 | 五档环境、六阶段情绪周期、近 3/5/10 日板块持续性与龙头更替 | [market-regime/Page.tsx](../frontend/src/custom/market-regime/Page.tsx) · [research-flow/extension.tsx](../frontend/src/custom/research-flow/extension.tsx) |
| 监控与模拟盘 | 多类监控规则、盘中分时预警、模拟盘多账户与绑定策略自动跟单 | [monitor/Page.tsx](../frontend/src/custom/monitor/Page.tsx) · [paper/Page.tsx](../frontend/src/custom/paper/Page.tsx) |
| 持仓与复盘 | 多账户批次登记、D01/D02 单股集中度提醒、个人复盘日志、AI 复盘 T+1/T+5 核验 | [lots/Page.tsx](../frontend/src/custom/lots/Page.tsx) · [PortfolioOverview.tsx](../frontend/src/custom/research-flow/PortfolioOverview.tsx) · [journal/Page.tsx](../frontend/src/custom/journal/Page.tsx) · [review/Page.tsx](../frontend/src/custom/review/Page.tsx) |
| 事件与异动 | 自选/持仓公司事件（财报/解禁/分红）与宏观日历、竞价/盘中/偏离异动 | [event-calendar/Page.tsx](../frontend/src/custom/event-calendar/Page.tsx) · [abnormal/Page.tsx](../frontend/src/custom/abnormal/Page.tsx) |
| 扩展体系 | 9 个前端受控插槽、`ExtCollector`、`PositionSizingPolicy`、`generate_ai_text_with_tools` | [docs/secondary-development.md](./secondary-development.md) |

> [!IMPORTANT]
> **核心判断**：TSP 目前的“投研深度”已经超过大多数个人量化工具（甚至超过不少收费终端），但**“实盘决策流”存在 6 大结构断裂带**——模块都很强，却没有在每日交易时间线上被串联成一个低摩擦的闭环。

---

## 二、按资深交易员一日工作流拆解 6 大结构断裂带

| 时段 | 断裂带 | 现状痛点（对应源码事实） | 对收益方程的伤害 |
| --- | --- | --- | --- |
| **08:30–09:15 盘前定调** | **1. 注意力碎片化 & 预案无法流转** | 35+ 页面分散在侧栏；[JournalPage](../frontend/src/custom/journal/Page.tsx) 的 `tomorrow_plans` 是纯文本，不能自动流转到盘中盯盘与告警规则 | 认知切换税极高；昨晚冷静写的计划，盘中容易遗忘或临场变卦 |
| **09:15–09:25 集合竞价** | **2. 竞价缺乏双快照对比** | 现有竞价扫描缺乏 `09:19:50`（可撤单临界）与 `09:25:05`（定格）双节点留痕对比，也未与昨晚预案、持仓事件同屏联立 | 难以识别“撤单诱多”与“真实抢筹”，盘前决策信噪比低 |
| **09:30–14:30 盘中执行** | **3. 缺失交易前 1R 定仓与风控体检** | 下单前无统一的“单笔风险定仓器 + 5 项风控红绿灯体检”（情绪周期仓位上限、集中度预演、7 日财报/解禁、交易所偏离红线、流动性冲击） | 凭感觉拍仓位，易犯“重仓错股、轻仓对股”和踩事件雷的尾部错误 |
| **09:30–14:30 盘中风控** | **4. 静态止损 & 组合无现金/相关性** | [lots.py](../backend/app/api/lots.py) 仅支持固定成本百分比 `target_pct`/`stop_pct`，无移动止损/保本止损；[PortfolioOverview.tsx](../frontend/src/custom/research-flow/PortfolioOverview.tsx) 不含现金，无总仓位 %、组合最大回撤警戒及持仓相关性 | 盈利单易回吐（缺少移动/保本止损）；同主题多股实质上押注同一个 beta |
| **15:00–17:30 盘后对账** | **5. 实盘账本断链（最大缺口）** | `lots` 只能增/改/删批次，**没有部分减仓/平仓归档**，也无券商交割单 CSV/截图导入。系统不知道你的真实已实现盈亏、实盘净值和 R 倍数 | 无法量化 **执行摩擦** 与 **行为漏损**；`mistake_tags` 只是情绪打卡，无法挂钩真金白银 |
| **20:00–22:00 晚间迭代** | **6. 策略库各自为战 & 同步链路偏慢** | 57 策略在 `Screener` 孤立展示，无**跨策略共振榜**与**阶段适配度**；无多策略资金池组合回测；`WFO → Paper → Guardian` 缺少一键晋级；`public_cn` 全市场财务同步易遇东财接口繁忙 | 容易在逆风周期强跑进攻策略；全市场首次初始化财务数据等待时间过长 |

---

## 三、全局执行路线图总表（P0 / P1 / P2 · T01–T10）

严格遵守 [secondary-development.md](./secondary-development.md) 分级原则（能用 L2 插槽/扩展页解决的，绝不侵入核心）：

| 编号 | 任务名称 | 优先级 | 状态 | 二开层级 | 主要复用模块 | 预估工期 | 核心量化交付目标 |
| --- | --- | :---: | :---: | :---: | --- | :---: | --- |
| **T01** | 今日作战室（分时段自适应驾驶舱） | **P0** | 已完成 | L2 扩展页 + 轻聚合接口 | `market_phase`、`journal`、`lots`、`event-calendar`、`abnormal` | 3–4 天 | 单屏自动切换 5 时段视图，首屏 API `< 300ms`，零 N+1 请求 |
| **T02** | 复盘 `If-Then` 预案 → 一键转监控 + 盘后自动验真 | **P0** | 已完成 | L3 核心扩展 | [journal.py](../backend/app/services/journal.py)、[monitor_rules.py](../backend/app/api/monitor_rules.py) | 2–3 天 | 预案支持结构化触发条件；一键生成监控规则；盘后自动初判 |
| **T03** | 事前 1R 仓位计算器 & 5 项风控体检 | **P0** | 已完成 | L2 插槽（`stock-preview.tabs`） | `PortfolioOverview`、`event-calendar`、`abnormal`、`kline` ATR | 2–3 天 | 严格 100 股整手、含手续费保本价、5 项红绿灯体检 |
| **T04** | 实盘减仓/平仓归档 + 券商交割单 CSV 导入 | **P0** | 已完成 | L3 核心扩展 | [lots.py](../backend/app/api/lots.py)、`Journal.trade_notes` | 3–4 天 | FIFO 已实现盈亏、R 倍数、兼容同花顺/东财/通达信 GBK/UTF-8 CSV |
| **T05** | 跨策略共振榜 + 市场阶段自适应适配度徽标 | **P1** | 已完成 | L2/L3 | [Screener.tsx](../frontend/src/pages/Screener.tsx)、`market_phase`、`Guardian` | 2–3 天 | 前端零额外重算聚合 `run_all` 结果，标识阶段「适配/中性/逆风」 |
| **T06** | 动态移动止损/保本止损 + 组合现金与相关性风控 | **P1** | 已完成 | L3 | `lots_domain`、`monitor_engine`、`PortfolioOverview` | 4–5 天 | 支持保本触发与回撤移动止损；真实总仓位 % 与 20 日持仓相关性矩阵 |
| **T07** | 实盘 vs 信号滑点归因 & 错题标签金额化 | **P1** | 已完成 | L2/L3 | `closed_trades`、`journal.py`、`BacktestHistory` | 3–4 天 | 输出入场滑点、MFE/MAE 捕获比、各错题标签真实累计损益金额 |
| **T08** | 键盘极速盯盘 + `public_cn` 财务加速 + 竞价双快照 + 遗留收尾 | **P1** | 已完成 | L2/L3 | `public_cn/provider.py`、`auction_scan`、`StockPreviewDialog` | 4–5 天 | `Ctrl+P` 命令面板直达、`RPT_LICO_FN_CPD` 自动降级、竞价双节点快照 |
| **T09** | 多策略资金池组合回测 & 策略相关性矩阵 | **P2** | 规划中 | L3 | `backend/app/backtest/`、`Backtest.tsx` | 5–6 天 | 支持固定权重/波动率倒数合并回测，展示相关性热力图与回撤改善 |
| **T10** | 策略晋级流水线 & AI 周度实盘交易教练 | **P2** | 规划中 | L2/L3 | `StrategyGuardian`、`paper`、`generate_ai_text_with_tools` | 4–5 天 | WFO 一键进模拟盘并入护 Guardian；退化警示反哺看板与作战室 |

---

## 四、分阶段详细工程执行方案

### Phase 1（P0 · 1–2 周）：打通「计划 → 盘中 → 仓位风控 → 实盘对账」主闭环

> [!TIP]
> Phase 1 的唯一衡量标准：**一名 A 股交易员打开 TSP，不需要切换 10 个页面就能完成一天的完整决策，且收盘后每一笔真实成交都能回到系统形成闭环。**

#### T01 · 今日作战室（分时段自适应驾驶舱）

- **层级**：L2 新增扩展页 `frontend/src/custom/cockpit/`（注册路由 `/cockpit`，同时挂载到 `layout.header.quick` 或主导航首位，不影响原有看板 `/`）。
- **后端**：新增薄路由 `backend/app/api/cockpit.py`，暴露 `GET /api/cockpit/snapshot?trade_date=...&phase=...`。
  - **性能红线**：**严禁**在该接口内做全市场扫描、DuckDB 大查询或实时网络拉取；仅聚合各服务已有的内存缓存/轻量 JSON（`market_phase`、`journal`、`lots`、`alerts`、`event_calendar`、`guardian`、`paper` 摘要）。
  - 返回字段包含各子模块的 `freshness` / `as_of` / `empty_reason`，严格区分「空数据」「未就绪」「降级」。
- **前端**：按北京时间自动识别 5 个时段（允许顶部胶囊手动切换预览任意时段）：
  1. **盘前模式**：情绪周期与建议仓位上限、昨晚 `tomorrow_plans` 清单、持仓未来 7 日事件预警、昨日 `Guardian` 退化提醒。
  2. **竞价模式**：预案标的与持仓股竞价快照摘要、高开/低开异常排序。
  3. **盘中模式**：持仓实时盈亏/集中度/止损距今 %、今日已触发监控告警、盘中异动精选。
  4. **尾盘模式**：尾盘 30m 策略候选（有分钟数据时）、T+1 可卖持仓清单、临近收盘风控提示。
  5. **盘后模式**：今日交割/平仓汇总、预案自动验真结果、一键跳转写入今日复盘日志。
- **验收标准**：
  - 后端单测覆盖空库、缺失财务/分钟数据、5 个时段自动切换及显式 `as_of` 回看；
  - 浏览器实测首屏请求耗时 `< 300ms`，免费 `public_cn` 源 + 无 AI Key 下 100% 可用。

#### T02 · 复盘 `If-Then` 预案 → 一键生成监控规则 + 盘后自动验真

- **层级**：L3 扩展 [journal.py](../backend/app/services/journal.py) 与 [journal/Page.tsx](../frontend/src/custom/journal/Page.tsx)（保持向后兼容，旧 `trading_journal.json` 缺新字段直接默认 `null`）。
- **数据模型增量（`JournalTomorrowPlan`）**：
  - 可选新增：`symbol?: string`、`condition_type?: 'price_above' | 'price_below' | 'pct_above' | 'pct_below' | 'text'`、`trigger_value?: number`、`stop_price?: number`、`target_price?: number`、`planned_risk_pct?: number`、`linked_rule_id?: string`、`auto_verdict?: string`。
- **新增接口**：
  1. `POST /api/journal/entries/{trade_date}/plans/{plan_id}/to-monitor`：将结构化预案映射为 `monitor_rules` 规则（默认带入 `webhook_default_channels`），调用现有 `_sync_engine` 重载监控引擎并回写 `linked_rule_id`。
  2. `POST /api/journal/entries/{trade_date}/verify-plans`：收盘后读取对应下一交易日的日 K **原始价（OHLC）**，自动给出初判建议（`matched` 触及并触发 / `untriggered` 未触及 / `missed` 触及但未按预期走），**保留人工覆盖权**（不强行覆写用户已手动标注的 `verdict`）。
- **验收标准**：
  - 覆盖旧格式纯文本预案读取兼容；
  - 单测验证：价格突破触发、`price_below` 跌破触发、停牌日标为 `untriggered` 并注明停牌、同一预案重复点击不创建重复监控规则。

#### T03 · 事前仓位计算器（1R 定仓）& 5 项风控体检

- **层级**：L2 利用现有 `stock-preview.tabs` 插槽在 `frontend/src/custom/risk-check/` 注册「仓位体检」标签页，零侵入改造个股详情弹窗。
- **后端**：新增只读端点 `POST /api/risk/pre-trade-check`，入参 `{ symbol, account, entry_price, stop_price, target_price?, total_capital?, risk_pct? }`。
- **核心计算（严格 A 股口径）**：
  - `1R` 单笔最大亏损额 = `total_capital * risk_pct`（默认 `1%`）；
  - 理论股数 = `floor(1R / (entry_price - stop_price) / 100) * 100`（强制 **100 股整手**；科创板 200 股起提示）；
  - 估算手续费与保本价（双边佣金 + 卖出印花税 0.05% + 过户费），计算净盈亏比 `R:R`；
  - **5 项风控红绿灯体检**：
    1. **市场环境**：当前 `market_phase` 建议仓位与是否处于退潮/冰点；
    2. **集中度预演**：买入后该股与所属行业占比是否超过账户阈值（复用 `D01` 核算口径）；
    3. **事件排雷**：未来 7 个自然日是否有财报披露、限售解禁、除权分红；
    4. **偏离红线**：距离交易所 3/10/30 日异动阈值剩余空间（复用 `abnormal_moves`）；
    5. **流动性冲击**：计划买入金额占近 5 日平均成交额比例（超过 `1%` 黄色提醒，超过 `5%` 红色警告）。
- **验收标准**：
  - 固定样例单测断言 100 股取整、止损价 ≥ 入场价时 fail-closed 报错、缺事件/环境数据时显示「未知」而非误报绿灯。

#### T04 · 实盘批次闭环（部分减仓/平仓归档）+ 券商交割单 CSV 导入

- **层级**：L3 扩展 [lots.py](../backend/app/api/lots.py) 与 `backend/app/strategy/lots.py`。
- **存储设计**：新增 `data/user_data/closed_trades.json`（原子写 + `_write_lock`），保留所有已平仓/部分减仓记录：
  - 字段：`id, lot_id, symbol, account, qty, buy_date, buy_price, sell_date, sell_price, fees, realized_pnl, realized_pnl_pct, r_multiple, initial_stop_price, hold_trading_days, source ('manual' | 'csv_import'), note`。
- **新增接口**：
  1. `POST /api/lots/{lot_id}/close`：支持部分卖出（扣减原批次 `qty`，若清仓则归档并清理派生监控规则，调用 `_reload_engine`）与全部平仓。
  2. `GET /api/lots/closed?account=...&start=...&end=...`：返回已平仓明细及汇总（胜率、盈亏比、期望值、累计净盈亏）。
  3. `POST /api/lots/import-csv`（含 `dry_run=true` 预览）：自动识别 GBK / UTF-8-SIG 编码，内置常见券商列头别名映射（同花顺/东方财富/通达信/华泰等），做代码标准化（`600519` → `600519.SH`）、重复成交去重校验，用户确认后原子提交。
- **验收标准**：
  - 单测验证：部分减仓保留剩余数量且重新触发规则同步、全部平仓清理 `_p`/`_d` 规则、GBK 中文交割单无乱码解析、重复导入幂等去重、原价口径零混用复权价。

---

### Phase 2（P1 · 2–3 周）：多策略共振、动态风控、行为漏损与极速盯盘

#### T05 · 跨策略共振榜 + 市场阶段自适应适配度徽标

- **实现**：在 [Screener.tsx](../frontend/src/pages/Screener.tsx) 前端基于已有 `run_all` 内存结果直接聚合「跨策略共振视图」（无需额外后端计算）：
  - 展示同一只股票被多少个不同策略、多少种风格（稳健/牛市/熊市/震荡）同时命中；
  - 结合当前 `market_phase` 与 `StrategyGuardian` 健康度，在策略卡片和共振榜标注「阶段适配 / 中性 / 逆风」及历史回测近期表现。
- **验收**：零新增全市场请求；切换日期或资产类型时共振榜同步失效重聚，不串旧缓存。

#### T06 · 动态移动止损 / 保本止损 + 组合现金与相关性风控

- **动态止损**：在 `lots_domain` 新增可选字段 `trailing_stop_pct`（自买入后最高价回撤触发）与 `breakeven_trigger_pct`（浮盈达到 X% 后止损线上移至成本价 + 手续费）。
  - 规则计算使用**原始价**与买入后高点状态（持久化于 `user_data` 防止重启丢失）；行情回调线程严禁磁盘扫描或网络 IO。
- **组合风控**：在 [PortfolioOverview.tsx](../frontend/src/custom/research-flow/PortfolioOverview.tsx) 增加账户现金字段（可选，缺省维持原「仅持仓市值」口径并清晰标注）：
  - 录入现金后解锁：真实总仓位 %、可用现金安全垫、组合净值最大回撤警戒；
  - 增加持仓 20 交易日收益相关性矩阵（ECharts 热力图，标红相关系数 `> 0.75` 的同质化持仓组）。

#### T07 · 实盘 vs 信号滑点归因 & 错题标签金额化

- **后端**：扩展 `journal.py` 统计接口，将 `closed_trades` 与同日 `BacktestHistory` / 策略信号参考价对齐，计算：
  - **入场滑点**（实际买入价 vs 信号次日开盘价/触发价）；
  - **MFE / MAE 捕获比**（持有期内最高浮盈捕获了多少）；
  - **错题标签金额化**：按 `mistake_tags` 与 `good_tags` 汇总真实已实现盈亏总额、笔数、平均每笔漏损，让交易员一眼看到“**追高 FOMO 过去 3 个月让我少赚了 ¥18,400**”。

#### T08 · 全局键盘极速盯盘 + `public_cn` 财务加速 + 竞价双快照 + 遗留收尾

1. **键盘流**：全局 `Ctrl+P` / `Cmd+P` 命令面板（避免与现有 AI 助手 `Ctrl+K` 冲突；支持页面、动作等快速直达）；在 `StockPreviewDialog` 增加快捷键：`↑/↓` 切换列表标的、`W` 加入/取消自选、`R` 打开仓位体检、`A` 新建价格预警。
2. **`public_cn` 财务批量加速**：在 `backend/app/plugins/public_cn/provider.py` 实现按季度 `REPORT_DATE` 分页批量拉取全市场财报，并针对东财 `RPT_F10_FINANCE_MAINFINADATA` 繁忙场景增加 `RPT_LICO_FN_CPD` 自动降级，将首次全市场财务同步耗时缩短至 1–2 分钟级。
3. **竞价双快照**：在 `backend/app/custom/auction_scan` 增设 `09:19:50`（可撤单临界）与 `09:25:05`（定格）双节点快照，计算未匹配量/金额变化率与撤单率。
4. **前轮验收遗留小项收尾**：
   - [StrategyBacktest.tsx](../frontend/src/pages/backtest/StrategyBacktest.tsx) 缺失财务/分红报错补充 `去财务概况同步` 快捷引导；
   - [BacktestHistory.tsx](../frontend/src/pages/BacktestHistory.tsx) 缺失环境数据补充 `补算环境数据` 快捷入口；
   - [Onboarding.tsx](../frontend/src/pages/Onboarding.tsx) Step 2 在 `1440×900` 视口高度收紧避免裁切；
   - [Screener.tsx](../frontend/src/pages/Screener.tsx) 弹窗补充 `Escape` 键关闭。

---

### Phase 3（P2 · 3–4 周）：机构级组合管理与策略全生命周期闭环

#### T09 · 多策略资金池组合回测 & 策略相关性矩阵

- **后端**：在 `backend/app/backtest/` 新增轻量组合合并器，复用现有单策略回测净值与交易结果：
  - 支持等权、手动固定权重、逆波动率（Risk Parity）三种配置模式；
  - 输出策略间日收益相关性矩阵、组合 Sharpe/Calmar/最大回撤改善幅度、以及单日敞口峰值。
- **前端**：在 [Backtest.tsx](../frontend/src/pages/Backtest.tsx) 新增「策略组合」Tab，直观呈现单策略 vs 组合净值叠加与相关性热力图。

#### T10 · 策略晋级流水线 & AI 周度实盘交易教练

- **晋级流水线**：打通 `WFO / 稳健性验证` → 一键创建绑定该策略的 `Paper` 观察账户并同步入护 [StrategyGuardian.tsx](../frontend/src/pages/backtest/StrategyGuardian.tsx)；当 Guardian 将某策略降级为 `watch` / `retired` 时，自动在 `Cockpit`、`Screener`、`Paper` 显示警示徽标并建议降权。
- **AI 周度交易教练**：复用核心 `generate_ai_text_with_tools`（有 AI Key 时增强，无 Key 时输出纯统计结构化周报），自动汇总本周 `closed_trades`、`mistake_tags` 金额排行、下周持仓事件雷区与策略健康度，生成《周度个人交易体检报告》。

---

## 五、架构红线、数据契约与启动建议

### 5.1 必须严守的 5 条红线（对齐 [CONTRIBUTING.md](../CONTRIBUTING.md)）

> [!CAUTION]
> 以下任何一条在开发与 PR 审查中均属 **P0/P1 阻断项**：
> 1. **单位与复权**：`change_pct` 严禁启发式 `*100`；止损/止盈/交割单/涨跌停判定必须使用**原始价**，指标/回测默认 `qfq`；
> 2. **时间与无未来函数**：全部按北京时间墙钟（naive）与实际交易日处理；财务按公告日 PIT T+1，盘前/盘中不得使用当日收盘字段；
> 3. **性能与并发**：`GET /api/cockpit/snapshot` 只读缓存/轻量状态；实时行情回调线程零阻塞网络 IO 与零全量扫描；
> 4. **免费源与离线可用**：Phase 1–3 所有核心交易闭环在 `public_cn` 免费源、无 AI Key 环境下均必须完整可用；缺失数据/能力显式提示 fail-closed，绝不伪造零值；
> 5. **向后兼容**：`trading_journal.json`、`lots`、看板布局新增字段全部可选并带默认值，绝不破坏已有用户数据。

### 5.2 推荐 MVP 切入顺序与待确认决策点

为了最快拿到实盘体感收益，建议**不要并行铺开全部 10 项**，而是按如下顺序逐批交付验证：

- **第 1 批（立竿见影，4–5 天）**：`T03（事前 1R 仓位体检）` + `T04（实盘平仓归档 + 交割单导入）` —— 立刻补齐最痛的“买前算仓位、卖后算盈亏”。
- **第 2 批（主入口收口，5–6 天）**：`T02（预案一键转监控 + 盘后验真）` + `T01（今日作战室）` —— 把全天 5 个时段串联成单屏工作流。
- **第 3 批（持续迭代）**：按使用频率依次推进 `T05 → T06 → T07 → T08 → T09 → T10`。

在开工前，建议你确认以下 3 个产品偏好：

1. **首期切入点**：先做 **`T03 + T04`（仓位体检 + 实盘交割闭环）**，还是先做 **`T01 + T02`（今日作战室 + 预案转监控）**？（已确认：两者都做）
2. **默认风险参数**：`1R` 仓位计算器的默认单笔最大风险比例是否采用 **1.0%**，单股集中度预警默认 **25%**，行业集中度预警默认 **40%**？（已确认：默认止损 `5.0%`，`1R = 1.0%`，集中度 `25%`/`40%`）
3. **券商交割单格式**：你日常使用的券商（如东财、同花顺、华泰、通达信等）是哪一家？确认后可在 `T04` 中优先精准对齐该券商 CSV 导出列头与测试用例。（已确认：同花顺 THS）
