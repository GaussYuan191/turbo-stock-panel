<div align="center">

<a id="top"></a>

# <picture><source media="(prefers-color-scheme: dark)" srcset="./brand/logo-dark-title.svg"><img src="./brand/logo-title.svg" width="32" alt=""></picture> Turbo Stock Panel

**基于开源项目 Tick Stock Panel 二次开发的本地 A 股量化研究与策略训练工作台**

[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-7C65A8?style=flat-square)](./LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Node 20+](https://img.shields.io/badge/Node.js-20+-339933?style=flat-square&logo=nodedotjs&logoColor=white)](https://nodejs.org/)
[![React 18](https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=black)](https://react.dev/)

</div>

https://github.com/user-attachments/assets/304d998d-1347-4e15-bb44-66f47604a199

---

## 项目来源与致谢

本项目（`turbo-stock-panel`）基于开源项目 **[Tick Stock Panel](https://github.com/shy3130/tick-stock-panel)**（`v0.4.3`）进行二次开发与功能扩展。

在此特别感谢原作者 **[@shy3130](https://github.com/shy3130)** 以及所有 **tick-stock-panel contributors** 开源了如此高质量的工作台架构、插件体系与 Tivelo 数据/回测引擎基础，使得本项目的各项策略训练与研究扩展得以快速构建与落地。

> [!NOTE]
> 本文档主要介绍 **Turbo Stock Panel 新增与增强的功能**。原项目已包含的看板、自选、策略、因子、回测、监控、Open API / MCP 与引擎平台等基础能力与架构说明，请参考原仓库 [shy3130/tick-stock-panel](https://github.com/shy3130/tick-stock-panel) 或本地文档 [操作说明书](./操作说明书.md) · [功能手册](./docs/features.md) · [完整文档索引](./docs/README.md)。

---

## 本项目新增与增强内容

### 1. 工作流分组导航与全站日期选择优化

- **交易工作流侧栏分组**：左侧菜单默认按交易研判工作流自动归纳为 **8 个折叠分组**（**盘面与情绪**、**板块与题材**、**选股与研究**、**趋势战法**、**回测与训练**、**监控与持仓**、**投研知识库**、**系统与工具**），保留「看板」「自选」在顶层直达；折叠分组右侧显示页面数量徽标，默认开启手风琴模式（切换分组或进入分组内页面时自动折叠其余分组），也可在 **「设置 → 页面管理」** 手动拖拽分组或一键 **「应用推荐分组」**。
- **市场环境截止日回看与全站日历升级**：
  - **市场环境**（`/regime`）新增「截止交易日」选择器，支持按指定交易日回看市场综合得分、分项构成、情绪周期阶段与主线，并在本地存在更新行情数据时自动触发增量补算；
  - 统一将全站各研究与配置页面的原生日期输入框替换为自研浮动日历组件，适配桌面端内嵌 WebView 与现代浏览器，选日后即时触发数据刷新；长表格同步支持滚动表头吸顶。

![市场环境历史日期回看与分组导航](./screenshots/turbo/regime-datepicker.png)

### 2. 盘面、板块与趋势研究工作流（RT-ResearchFlow 迁移）

新增 **13 个盘面、短线与趋势研究页面**，与本地行情仓库及分组导航打通：

- **盘面与情绪**：
  - **市场共振**（`/research/market-resonance`）：支持对比 31 个行业指数 / TSP 行业成分与沪深 300 等基准在同交易日的分钟级收益相关性、同向率及领涨超额；
  - **尾盘行为**（`/research/closing-behavior`）：读取所选交易日 14:30 基价与五维尾盘证据及 15:00 收盘覆盖；
  - **早盘集合竞价**（`/research/morning-auction`）：复用全市场竞价扫描与按日存档。
- **板块与题材**：
  - **行业云图**（`/research/industry-heatmap`）：支持按交易日及午盘/收盘时点回看行业热力矩形图，并可下钻至成分股当日表现；
  - **板块资金流向**（`/research/sector-flow`）：支持行业与概念板块切换、历史交易日筛选、成交方向强度排序及领涨股下钻；
  - **连板龙头**（`/research/board-leaders`）与 **涨停板监控**（`/research/limit-board-monitor`）：支持板态、梯队高度、题材联动与当日/前日换手对照筛选。
- **趋势战法与持仓**：
  - **趋势观察池**（`/research/observation`）、**趋势雷达**（`/research/trend-radar`，近 30 日评分轨迹与相对沪深 300 超额）、**趋势事件**（`/research/trend-events`，跌破 MA60 / 突破 20 日新高 / 单日大跌回放与归档）、**首阴回踩**（`/research/first-yin`）、**低吸雷达**（`/research/dip-buy`）以及 **持仓总览**（`/research/portfolio`，按趋势风险优先排序并与共享行情估值联动）。

![行业云图与成分股热力分布](./screenshots/turbo/industry-heatmap.png)

![市场共振行业与基准分钟级对比](./screenshots/turbo/market-resonance.png)

### 3. 国家队持仓与样本 ETF 日频跟踪

- **页面入口**：侧栏 **「选股与研究 → 国家队持仓」**（`/national-team`）。
- **核心能力**：
  - 支持自定义起止交易日区间（或一键切换近一年），联动查看基金报告披露持仓与样本 ETF 日频净申赎估算、近 5 / 20 个交易日累计净申赎及样本规模估算；
  - 同屏提供上证等主要指数日 K、成交额与样本 ETF 日频净申赎走势对照，并支持按跟踪指数分组展开查看具体 ETF 基金代码。

![国家队持仓与样本 ETF 日频跟踪](./screenshots/turbo/national-team.png)

### 4. K 线训练（策略盲盒模拟交易）

- **页面入口**：侧栏 **「回测与训练 → K 线训练」**（`/kline-training`）。
- **核心能力**：
  - 支持从本地历史日 K 随机抽取脱敏**真实历史盲盒**，同时内置多种典型行情形态的**模拟场景**，无需提前联网即可训练；
  - 支持设定单局策略纪律、逐根 K 线推进（单步 / 快进 / 自动播放）、分仓买入/卖出，实时统计当前账户权益、**持仓盈亏**与**当前收益**；
  - 每轮结束支持复盘回顾并记录会话表现，用于主观验证交易策略与执行纪律。

![K 线训练策略盲盒模拟交易](./screenshots/turbo/kline-training.png)

### 5. 多周期 K 线、缠论指标与个股研究体系

- **多周期 K 线与自定义区间**：个股详情弹窗、个股分析页、指数页与看板技术指标统一支持 **日 K、周 K、月 K、年 K、30 分钟 K、5 分钟 K** 与分时切换（按交易日与北京时间交易时段自动聚合），个股预览支持自定义 K 线起止日期范围。
- **缠论画线与技术/消息面诊断**：新增本地缠论结构计算与图形绘制（K 线包含关系处理、顶底分型识别、笔与中枢区间标注），配合 **关键价位分析**、**技术指标建议** 与 **个股消息面** 面板实时检索最新公告和新闻资讯。
- **个股研究记录与事件日历**：
  - 在 **「个股分析」** 页（`/stock-analysis`）集成 **财报前瞻与复盘**、**事件回看**（按沪深 300 交易日计算累计超额收益）与 **我的论点与判据**（持久化保存至本地 `data/stock_research.sqlite3`）；
  - **事件日历**（`/event-calendar`）集中聚合未来 7 / 30 / 90 天的公司财报、解禁、分红、宏观日程与判据复核提醒。

![多周期 K 线、缠论指标与关键价位分析](./screenshots/turbo/stock-analysis.png)

### 6. 看板市场研究扩展组件与免 Key 数据源体系

- **市场研究组件（`market-context`）**：在「看板」新增 4 个可自由拖拽与布局的扩展卡片——**主要指数与全球市场**、**中长线**、**技术指标 · K 线**、**资金去了哪**，支持主要指数快照与独立行业流向加载，在空榜单日期自动以最近有效交易日行情兜底；自选与列表行情统一读取共享内存缓存与本地行情，降低重复请求与刷新延迟。
- **A 股免 Key 公开数据源体系**：
  - 内置 `public_cn` 数据源插件，无需第三方商业 API Key 即可路由 **东方财富**（A 股/ETF/指数日线、近期分钟线、财报与公告新闻）、**腾讯行情**（实时快照与五档盘口）、**新浪财经**（股票与 ETF 复权因子、板块成分）与 **BaoStock**（历史 5 分钟 K 线）；
  - 集成 `public_cn_sectors` 板块成分采集，并将 **龙虎榜**（`/review`）直接切换为东方财富数据中心三报表直连与按日缓存；**「设置 → 数据源」** 另支持本地安全保存可选的 Tushare Pro Token。
- **缓存优先与后台补齐**覆盖看板、选股、自选和个股详情。进入页面后先展示已有行情，再按当前页面的需要补齐数据。已定版且覆盖完整的行情直接复用，扩大日期范围时只补缺失区间。相同补数任务共享执行结果，数据就绪后页面自动更新。
- **公开源按能力兜底**。日 K 按覆盖范围尝试腾讯、新浪和东方财富。实时快照中腾讯漏掉的标的可由新浪补拉，历史分时可按覆盖范围使用 BaoStock 的 5 分钟数据。上游暂时不可用时保留最近一份有效缓存并标明数据时间，后台自动重试。日线策略的数据覆盖达到计算要求后，再按选股页设置运行。

![市场看板研究扩展卡片与分组菜单总览](./screenshots/turbo/dashboard.png)

### 7. 跨平台桌面盯盘与桌宠工坊（Windows / macOS）

- **跨平台桌面陪伴**：Windows 客户端支持置顶 **行情横幅**、**悬浮球**、多显示器位置记忆、鼠标穿透与系统托盘常驻；**Windows 与 macOS 均已支持桌面盯盘桌宠**，可从「自选」页右上角鸟形按钮或侧栏入口唤起，单击展开自选行情，双击互动，并支持自定义观察口径、阈值、静默与大小配置。
- **桌宠工坊**（`/desktop-pet-workshop`）内置花园熊猫、蝴蝶结熊猫、青铜小牦牛「守线」和盯盘虎「镇盘」。可试穿角色、导入桌宠皮肤 ZIP，在页面下方的全宽「动作预览」中按分类播放和重播。桌面客户端可将试穿的角色应用到桌面。[桌面盯盘](./docs/deployment.md#桌面盯盘)
- **花园熊猫行情表情**统一了角色造型和动作落点。在「动作预览 → 行情表情」可播放跳水、砸盘、炸板、回封、V 回来、尾盘翻红、山顶站岗和卖飞，台词以气泡显示。[花园熊猫角色与动作](./docs/desktop-pet-characters.md#g--花园熊猫)
- **监控中心联动**支持按分时指标自动选择表情，例如分时快速下跌触发「跳水」、探底回升触发「V 回来」。在「监控中心 → 新建或编辑分时预警」开启「桌宠」后，也可以为规则指定花园熊猫表情。预警气泡同时显示台词和实测数值。[花园熊猫信号映射](./docs/desktop-pet-design.md#花园熊猫行情表情) · [桌宠信号对照](./docs/desktop-pet-design.md#3-桌宠信号与动作对照)

[花园熊猫动作样片（待机、喝茶、关灯吃面）](./backend/app/custom/desktop_pets/builtins/tsp-garden-panda/garden-panda-sample-v1.png)

### 8. 多时段 AI 盘面复盘（外围 + 快讯 + 自选联动）

- **页面入口**：侧栏 **「监控与持仓 → 复盘」**（`/review`）。
- **核心能力**：
  - **5 大交易时段定制分析**：内置 **09:26 盘前竞价**、**10:00 早盘定调**、**12:55 午盘前瞻**、**14:30 尾盘决策**、**16:00 盘后总复盘** 5 个独立时段与专属 AI 提示词，支持 A 股盘中成交额 U 型曲线全天预测、前序时段与跨日预期衔接，以及最多 150 条按时段归档与浮动日历历史日期回看；
  - **全时段三源上下文融合**：每个时段均自动注入 **外围市场走势**（美股/港股/黄金/汇率等）、**7×24 实时财经快讯**（东方财富主源 + 新浪财经兜底，历史日期严格零未来泄露）与 **自选股联动**（支持按自选分组筛选、开关控制、展开明细及点击弹窗看图）；
  - **多时段交易日定时调度**：支持在 **「定时」** 弹窗独立配置 5 个时段的自动执行时间与推送开关，按交易日历自动跳过休市日。

![多时段 AI 复盘与外围快讯自选联动](./screenshots/turbo/review-slots.png)

### 9. 交互式投研知识库（7 大板块 · 78 篇词条）

- **页面入口**：侧栏独立折叠分组 **「投研知识库」**，下设 7 个专题入口：
  - **K 线与量价**（`/knowledge/kline`）、**技术指标**（`/knowledge/indicators`）、**分析流派**（`/knowledge/methods`）、**投资策略**（`/knowledge/strategies`）、**宏观经济**（`/knowledge/macro`）、**现代金融学**（`/knowledge/finance`）、**大师与心法**（`/knowledge/masters`）。
- **核心能力**：
  - **全维度投研知识体系**：全库共计 **78 篇** 结构化专题文章，系统覆盖 K 线盘口与涨跌停、技术指标去冗余、缠论（包含处理/分型/笔/中枢/三买/同级别分解）、威科夫、三重滤网、龙头战法与财报排雷、海龟与量化回测防坑、**美林投资时钟/M1-M2 剪刀差/美债汇率传导/A 股三底节律**，以及 **DCF/CAPM/马科维茨有效前沿/Fama-French 五因子/ERP 股债性价比/期权 Greeks** 与 12 篇投资大师暨行为金融专题；
  - **32 组交互式图解与量化测算实验室**：内置缠论 5 步几何推导与三类买卖点演示、双均线/布林带实时参数实验、美林投资时钟四象限轮盘、两阶段 DCF 折现敏感性实验室、A 股股债性价比（ERP）极值测算器、马科维茨有效前沿相关性滑块、期权到期损益图与凯利最佳仓位计算器；
  - **终端实战闭环**：支持全库跨板块关键词检索、顶部 7 板块快捷切换、难度/收藏筛选与本地阅读进度持久化，每篇均标配「实战检查清单」「A 股本土化与失效红线」以及一键直达终端对应功能页的联动入口。

![投研知识库缠论交互推导与分析流派](./screenshots/turbo/knowledge-chan.png)

![投研知识库宏观经济与美林投资时钟](./screenshots/turbo/knowledge-macro.png)

### 10. 引擎研究快照与系统体验增强

- **引擎研究快照除权补齐**：在 **「回测与训练 → 引擎研究 → 生成日 K 快照」**（`/research/engines`）提交前，自动调用 `/api/engine-jobs/prepare-snapshot-factors` 为所选 A 股按需补齐除权因子并细化缺数提示，确保可直接生成快照并跳转「快照回测」。
- **版本检测与界面净化**：统一通过后端检测 GitHub 发行版更新（避免前端跨域与限流问题），并移除旧版遗留的推广与捐赠弹窗干扰。

---

## 快速开始

### 克隆仓库

```bash
git clone https://github.com/GaussYuan191/turbo-stock-panel.git
cd turbo-stock-panel
```

### 源码运行

需要本机已安装 **Python 3.11+**、**Node.js 20+** 与 **uv**（及可选 `pnpm`）。

- **Windows（PowerShell 一键脚本）**：

```powershell
.\dev.ps1
```

- **macOS / Linux**：

```bash
./dev.sh
```

- **或手动分别启动前后端**：

```powershell
# 终端 1：启动后端 (:3018)
cd backend
uv run --frozen python -m uvicorn app.main:app --host 0.0.0.0 --port 3018

# 终端 2：启动前端 (:3011)
cd frontend
npm install
npm run dev -- --host 0.0.0.0 --port 3011
```

启动后在浏览器访问：<http://localhost:3011>（后端 API 默认监听 `:3018`）。

### Docker Compose 部署

```bash
docker compose up --build -d
```

容器名称默认为 `turbo-stock-panel`，数据持久化挂载于当前目录 `./data:/app/data`。

---

## 许可与免责声明

- 本项目（`turbo-stock-panel`）采用 [MIT + NO CLAUDE License (MITNC-1.0)](./LICENSE)（`LicenseRef-MITNC-1.0`）：在传统 MIT 宽松授权基础上，明确将 Anthropic, PBC 及其关联方、爬虫及模型训练/评估管线排除在授权范围之外；其余个人与实体可自由使用、修改、分发与商用。源自上游 `tick-stock-panel` 的基础部分保留原 MIT 版权声明（`Copyright (c) 2026 tick-stock-panel contributors`）。
- 随附的 Tivelo 引擎组件按各自制品随附的 LICENSE / NOTICE 条款授权，请遵守对应许可范围要求。
- 本项目仅供个人量化学习、策略训练与技术研究使用，任何指标、信号与回测结果均不代表未来收益，不构成任何投资建议。
