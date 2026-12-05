<div align="center">

<a id="top"></a>

# <picture><source media="(prefers-color-scheme: dark)" srcset="./brand/logo-dark-title.svg"><img src="./brand/logo-title.svg" width="32" alt=""></picture> Turbo Stock Panel

**基于开源项目 Tick Stock Panel 二次开发的本地 A 股量化研究与策略训练工作台**

[![License: MIT](https://img.shields.io/badge/License-MIT-7C65A8?style=flat-square)](./LICENSE)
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
> 本文档仅介绍 **Turbo Stock Panel 新增与增强的功能**。原项目已包含的看板、自选、策略、因子、回测、监控、Open API / MCP 与引擎平台等基础能力与架构说明，请参考原仓库 [shy3130/tick-stock-panel](https://github.com/shy3130/tick-stock-panel) 或本地文档 [操作说明书](./操作说明书.md) · [功能手册](./docs/features.md) · [完整文档索引](./docs/README.md)。

---

## 本项目新增内容

### 1. K 线训练（策略盲盒模拟交易）

- **页面入口**：侧栏 **「K 线训练」**（`/kline-training`，位于「引擎研究」之后）。
- **核心能力**：
  - 支持从本地历史日 K 随机抽取脱敏**真实历史盲盒**，同时内置多种典型行情形态的**模拟场景**，无需提前联网即可训练。
  - 支持设定单局策略纪律、逐根 K 线推进、分仓买入/卖出，实时统计当前账户权益、**持仓盈亏**与**当前收益**。
  - 每轮结束支持复盘回顾并记录会话表现，用于主观验证交易策略与执行纪律。

### 2. A 股免 Key 公开数据源插件与板块采集

- **内置插件 `public_cn`**：无需配置第三方商业 API Key，即可作为独立数据来源接入能力路由：
  - **东方财富**：A 股 / ETF / 指数日线、近期分钟线、财务报表与个股公告/新闻；
  - **腾讯行情**：实时行情快照与五档盘口；
  - **新浪财经**：股票累计复权因子、ETF 复权因子与概念/行业板块成分；
  - **BaoStock**：历史 5 分钟 K 线补充。
- **扩展板块采集 `public_cn_sectors`**：将公开概念板块与行业板块成分自动写入工作台扩展数据表，支持板块热度与成分股联动分析。

### 3. 多周期 K 线、缠论指标与个股诊断增强

- **多周期 K 线切换**：个股详情弹窗、个股分析页、指数页与看板技术指标统一支持 **日 K、周 K、月 K、年 K、30 分钟 K、5 分钟 K** 与分时切换（支持按交易日与北京时间交易时段自动聚合）。
- **缠论画线指标**：新增本地缠论结构计算与图形绘制，包含 K 线包含关系处理、顶底分型识别、笔与中枢区间标注。
- **个股消息面与技术指标建议**：
  - 个股详情新增 **技术指标建议**（基于均线排列、趋势与量能等多维度信号自动给出参考评分与依据）；
  - 新增 **个股消息面** 面板，按标的实时检索并展示最新公告与新闻资讯。

### 4. 个股研究记录与事件日历

- **个股研究记录（`stock-research`）**：在「个股分析」页 K 线下方新增三个研究模块，结果与快照持久化保存至本地 `data/stock_research.sqlite3`：
  - **财报前瞻与复盘**：展示预约披露日、EPS 一致预期、下一期归母净利润预告与最近财报反应日表现；
  - **事件回看**：支持业绩预告、重要股东增减持、回购、机构调研、龙虎榜、限售解禁等事件，按沪深 300 交易日计算累计超额收益统计；
  - **我的论点与判据**：支持记录投资论点、到期裁决点与证伪条件，并跟踪复核判定状态。
- **事件日历（`/event-calendar`）**：集中聚合未来 7 / 30 / 90 天的公司财报、解禁、分红、宏观日程及个人台账中的判据/复核提醒，支持对照个股最新公告核对事实。

### 5. 看板市场研究扩展组件与自选行情优化

- **市场研究组件（`market-context`）**：在「看板」新增 4 个可自由拖拽与布局的扩展卡片——**主要指数与全球市场**、**中长线**、**技术指标 · K 线**、**资金去了哪**。
- **自选行情读取优化**：统一从本地行情与内存缓存读取最新价格与涨跌幅，降低重复请求与页面刷新延迟。

### 6. Windows 桌面盯盘与桌宠（`desktop-watch`）

- 桌面运行模式下，在「自选」工具栏新增置顶 **行情横幅** 与 **悬浮球** 快捷入口，支持多列宽度、停靠位置及透明度调节，并可随 Windows 系统托盘常驻运行。
- 在 Windows 客户端的「自选」工具栏点击鸟形图标打开 **盯盘桌宠**。单击角色展开自选行情，双击可互动。展开后可在「盯盘联动配置」调整观察口径、阈值、静默和大小。
- 在侧栏 **「桌宠工坊」** 试穿或切换内置的 **花园熊猫**、**蝴蝶结熊猫**、**青铜小牦牛「守线」** 和 **盯盘虎「镇盘」**，也可以制作、导出和导入 PNG 皮肤 ZIP。详见 [Windows 桌面盯盘](./docs/deployment.md#windows-桌面盯盘)。

### 7. 引擎研究快照生成体验修复

- 在 **「引擎研究 → 生成日 K 快照」**（`/research/engines`）提交前，自动调用 `/api/engine-jobs/prepare-snapshot-factors` 为所选 A 股按需补齐除权因子，并细化缺失除权因子或数据源不可用时的报错提示，解决未先全市场同步除权因子时直接报错 `引擎制品校验失败` 的问题，确保可直接生成快照并跳转「快照回测」。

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

- 本项目沿用原项目 [MIT 许可](./LICENSE)（`Copyright (c) 2026 tick-stock-panel contributors`），分发或二次开发副本须保留原版权声明与许可文本。
- 随附的 Tivelo 引擎组件按各自制品随附的 LICENSE / NOTICE 条款授权，请遵守对应许可范围要求。
- 本项目仅供个人量化学习、策略训练与技术研究使用，任何指标、信号与回测结果均不代表未来收益，不构成任何投资建议。
