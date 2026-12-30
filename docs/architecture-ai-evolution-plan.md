# TSP 架构演进、AI 闭环与 CLI Agent 接入可执行方案

本文档将架构审查、A 股实战交易闭环与外部/内部 CLI Agent 接入建议整理为可分阶段落地的工程任务清单。各阶段遵循 [`CONTRIBUTING.md`](../CONTRIBUTING.md)、[`docs/secondary-development.md`](./secondary-development.md) 与 `AGENTS.md` 中的打包一致性（Web 源码态 ↔ `sys.frozen` / `TSP.exe`）要求。

> **状态标记**：`[已完成]` = 已合入代码并通过验证；`[待开发]` = 按本方案排期实施。

---

## 总览路线图

| 优先级 | 编号 | 主题 | 目标价值 | 当前状态 |
| :--- | :--- | :--- | :--- | :--- |
| P0 | P0-1 | 实时矩阵缓存失效修复 + Polars 闸门 + `REALTIME_POLLING_ENABLED` | 消除盘中无意义的 256 日指标全量重建与异常内存分配，支持开发/研究实例与桌面端 `TSP.exe` 安全共存 | `[已完成]` |
| P0 | P0-2 | 可插拔 CLI AI 适配器（`claude_cli` / `gemini_cli` + `codex_cli`） | 复用本机订阅 CLI 额度，接入 Claude Code 与 Gemini CLI 的文本、流式、探测与结构化工具轮次 | `[已完成]` |
| P1 | P1-1 | 多场景 AI 模型路由与可观测性台账 | 将单一全局模型升级为 `fast` / `reasoning` / `coding_agent` 路由，记录耗时、Token 估算与失败原因 | `[已完成]` |
| P1 | P1-2 | 交易进化闭环（交割单自动 A/B 回测 + 全局交易员画像护栏） | 打通「交割单诊断 → 分 Regime 对比回测 → 过拟合体检 → AI 迭代 → 盘前/盘中纪律护栏」 | `[已完成]` |
| P1 | P1-3 | 外部 Agent 生态（扩展 Open API / MCP + 临时只读 MCP 挂载 + `tsp` CLI） | 让外部 Agent 与内部 CLI 都能安全读取持仓/复盘/作战室，减少每轮冷启动 | `[已完成]` |
| P2 | P2-1 | 轻量本地 SQLite 跨模块元数据索引 | 为 AI 助手与周度教练提供跨「交易 ↔ 复盘 ↔ 策略 ↔ 诊断」的长期记忆检索 | `[已完成]` |
| P2 | P2-2 | A 股微观结构与组合级风控 | 同日做 T 识别、除权还原校验、行业/概念集中度暴露与 Regime 仓位上限 | `[已完成]` |
| P2 | P2-3 | 重计算 Polars 任务独立子进程隔离 | 将高内存指标/全量选股计算移出 FastAPI 主进程，避免底层 panic 拖垮 Web 服务 | `[已完成]` |

---

## P0-1：实时矩阵缓存失效修复、Polars 并发闸门与多开研究开关

### 问题背景
- 在 `backend/app/services/quote_service.py:_evaluate_monitors` 中，盘中评估快照 `eval_df` 未附带 `listing_date` 列；而历史 `panel` 通过 `ScreenerService._load_enriched_history` 经 `_join_instruments` 附带了 `listing_date`（并转换为矩阵字段 `_listing_date_ordinal`）。
- 每次行情轮询调用 `RealtimeMarketDataMatrix.update()` 时，由于 `(LISTING_ORDINAL_FIELD in self.market.fields) != (LISTING_ORDINAL_FIELD in latest.fields)` 触发 `ValueError("live matrix listing-date metadata changed; rebuild required")`，导致每隔 2～3 分钟反复全量重算 256 日指标（约 126 万行），在双开低内存环境下进一步放大 Polars/Rust 内存分配风险。
- 当桌面版 `D:\TSP\TSP.exe`（端口 `3018`）与源码 Web 端（如 `3028` / `3021`）同时运行时，缺少不改写 `preferences.json` 的实例级实时轮询禁用开关。

### 改动清单
1. **`backend/app/config.py`**
   - 新增 `realtime_polling_enabled: bool = True`（环境变量 `REALTIME_POLLING_ENABLED`）。
2. **`backend/app/backtest/matrix.py`**
   - `RealtimeMarketDataMatrix.update()`：
     - 若历史无 `LISTING_ORDINAL_FIELD` 而最新快照**新增**了该字段，仍抛出 `ValueError("live matrix listing-date metadata changed; rebuild required")`，确保新上市日期维表不被静默丢弃。
     - 若历史**已有** `LISTING_ORDINAL_FIELD` 而最新快照缺失该字段，不再整矩阵失效重建；在 `_overwrite_latest_market_row` 与 `_append_market_row` 中沿用已有静态上市日期序号（若末尾为 `NaN` 则从前一行回填）。
3. **`backend/app/services/quote_service.py`**
   - 在 `_evaluate_monitors()` 调用 `engine.evaluate(eval_df, asset_type="stock")` 前，通过 `app.strategy.listing_filter.attach_listing_dates(eval_df, instruments)` 为快照补齐 `listing_date`（当 `repo` 与 `instruments` 非空时）。
   - `boot_check()` 与 `enable()` 中优先检查 `settings.realtime_polling_enabled`；若为 `False` 则记录日志并跳过启动，**不覆盖** `preferences.json` 中的用户偏好。
4. **`backend/app/api/settings.py`**
   - `GET /api/settings/preferences` 返回 `realtime_polling_env_disabled` 布尔标记，并在环境变量禁用时对外呈现 `realtime_quotes_enabled: false`。
   - `PUT /api/settings/preferences/realtime-quotes` 在环境变量禁用且请求开启时返回 `HTTP 409`。
5. **`backend/app/services/screener.py`**
   - 将 `_compute_enriched_full()` 与 `_load_enriched_history()` 中的原始 `lf.select(available).collect()` 改为 `guarded_collect(..., priority="interactive")`，纳入 `app.polars_guard` 并发闸门。

### 验收标准
- `RealtimeMarketDataMatrix.update()` 在“历史有 `listing_date`、最新无”的覆写和追加场景均不报错，且正确保留已有 `_listing_date_ordinal`；在“历史无、最新有”场景仍触发重建。
- `QuoteService._evaluate_monitors()` 在调用 `monitor_engine.evaluate()` 前为股票快照附带 `listing_date`。
- 设置 `REALTIME_POLLING_ENABLED=false` 时，`boot_check()` 不启动轮询且不改写 `preferences.json`；`PUT /api/settings/preferences/realtime-quotes` 传 `true` 返回 `409`。
- 双开推荐启动命令（Windows PowerShell 5.1）：
  ```powershell
  $env:POLARS_MAX_THREADS='2'
  $env:POLARS_COLLECT_PERMITS='2'
  $env:POLARS_COLLECT_BACKGROUND_PERMITS='1'
  $env:BACKTEST_MATRIX_CACHE_PREWARM='false'
  $env:REALTIME_POLLING_ENABLED='false'
  powershell -ExecutionPolicy Bypass -File .\dev.ps1 -BackendPort 3028 -FrontendPort 3021 -Force -NoReload
  ```

---

## P0-2：可插拔 CLI AI 适配器（`claude_cli` & `gemini_cli`）

### 安全边界与设计原则
- **固定命令白名单**：与 `codex_cli` 一致，后端只允许解析固定命令名 `claude`、`gemini`、`codex`，拒绝任意自定义可执行路径。
- **隔离空工作目录 + 最小环境变量白名单**：每次调用创建独立临时空目录（跑完即删，并每进程清理一次超过 1 小时的遗留目录）；子进程仅继承 OS/代理/证书及对应 Provider 认证所需环境变量。
- **禁用宿主工具执行**：
  - `claude_cli`：固定传递 `-p --output-format json --tools "" --no-session-persistence`，结构化工具轮次追加 `--json-schema`。
  - `gemini_cli`：固定传递 `-p "Follow the instructions provided on standard input." --output-format json`，完整 Prompt 通过 UTF-8 `stdin` 传入，并在返回前剥离可选 Markdown 代码块围栏。
- **兼容既有契约**：保留 `codex_cli` 原有 `ai_provider._run_codex_cli` 路径与测试桩点；`ai_codex_tools.run_message_once` 与 `custom/assistant/chat_service.py` 对三类 CLI Provider 统一启用结构化工具调用校验。

### 改动清单
- 新增 `backend/app/services/ai_cli_adapters.py`（命令解析、可用性 `--version` 探测、隔离目录、环境变量白名单、Claude/Gemini 执行与 JSON 信封解析、鉴权失败指引）。
- 更新 `backend/app/config.py`（新增 `ai_claude_command`、`ai_gemini_command`）。
- 更新 `backend/app/services/ai_provider.py`（新增 `CLI_PROVIDERS`、`is_cli_provider()`、`current_claude_*`、`current_gemini_*`；统一分发 `generate_ai_text` / `stream_ai_text` / `generate_ai_text_with_tools` / `probe_ai_config`）。
- 更新 `backend/app/services/ai_codex_tools.py` 与 `backend/app/custom/assistant/chat_service.py`。
- 更新 `backend/app/api/settings.py`、`backend/app/api/strategy.py`、`backend/app/services/config_backup.py`。
- 更新 `frontend/src/lib/api.ts`、`frontend/src/pages/settings/AI.tsx`（在预设列表末尾追加 `Claude Code CLI` 与 `Gemini CLI` 卡片，保持 `PRESETS[0]=自定义`、`PRESETS[1]=DeepSeek`）与 `frontend/src/components/screener/StrategyBuilderDialog.tsx`。

### 验收标准
- 后端单元测试覆盖 `claude_cli` / `gemini_cli` 文本、流式、探测、环境变量隔离、鉴权/超时错误分类、结构化工具轮次校验、非法 JSON 拒绝及 `/api/settings/ai` 增删查。
- 前端 Vitest 覆盖 `Claude Code CLI` 与 `Gemini CLI` 预设选择、测试连接（90s 超时）与保存配置。
- `tests/test_packaging_spec.py` 通过（纯 `.py` / `.tsx` 代码无新增未声明静态资源）。

---

## P1-1：多场景 AI 模型路由与可观测性台账 `[待开发]`

### 目标
将当前全局单模型配置演进为按任务语义分流的路由层，并提供本地调用日志用于成本与超时排查。

### 设计要点
1. **模型档位 Profile**（存储在 `secrets.json`，向后兼容默认回退全局配置）：
   - `default`：沿用现有全局配置（零破坏升级）。
   - `fast`：新闻/公告摘要、字段抽取、简单问答。
   - `reasoning`：交割单归因、策略代码生成与修复、周度教练、深度复盘。
   - `coding_agent`：CLI Agent 多轮策略迭代、辅助编写扩展/因子。
2. **任务注册表**：新增 `backend/app/services/ai_router.py`，定义 `task_name -> profile` 映射（如 `trade_ai.diagnose -> reasoning`、`strategy.gen -> reasoning`、`news.summary -> fast`）。
3. **可观测性台账**：新增 `data/user_data/ai_usage/YYYY-MM.jsonl` 轻量追加日志（仅记元数据，不落完整 Prompt/响应正文与 Key）：
   - 字段：`ts`, `task`, `provider`, `model`, `elapsed_ms`, `est_input_tokens`, `est_output_tokens`, `ok`, `error_kind`, `retry_count`。
4. **前端入口**：在「设置 → AI」新增折叠区「按场景路由（可选）」与最近 7 天调用统计卡（成功率、平均耗时、估算 Token）。

### 验证方法
- 单测验证未配置 `fast/reasoning` 时 100% 回退到全局默认配置。
- 验证失败/重试/超时调用均被记录且日志不含 API Key 或敏感 Prompt 原文。

---

## P1-2：交易进化闭环（Phase 2 自动 A/B 回测 + 全局交易员画像护栏） `[待开发]`

### A. AI 策略分析 Phase 2：自动分 Regime A/B 回测与反馈迭代
1. **接口扩展**（`backend/app/custom/trade_ai_analysis/`）：
   - `POST /api/custom/trade-ai-analysis/ab-backtest`：接收 `faithful_strategy_id`、`optimized_strategy_id`、回测区间与成交参数，后台触发对比回测并按 `regime_builder.load_regime_history` 切分「强势 / 震荡 / 弱势退潮」三段指标。
   - 复用防过拟合实验室指标：样本外收益留存、单笔收益集中度、DSR（Deflated Sharpe Ratio）。
   - `POST /api/custom/trade-ai-analysis/ai/critique-ab/stream`：将 A/B 对比结果与过拟合诊断喂回 AI，回答核心交易问题——新增过滤条件是真正提升期望收益，还是过拟合了历史亏损单并误杀了主升浪。
2. **前端体验**：在 `StrategyStep.tsx` 中增加「一键 A/B 分环境回测」卡片，展示牛/震/熊三段胜率、盈亏比、最大回撤与 AI 复核结论，支持一键带着结论进入「AI 迭代优化」。

### B. 全局「个人交易画像与纪律护栏」
1. **共享存储**：在 `data/user_data/trader_profile.json` 维护用户确认后的唯一活跃画像（从 `trade_ai_analysis` 中「设为全局交易画像」同步写入），包含：
   - 标的池偏好、单票最大止损、移动止盈/时间退出纪律、禁止追高阈值、历史高频扣分行为标签（如 `追高`、`扛单`、`卖飞`）。
2. **跨模块注入点**：
   - **今日作战室（`cockpit`）**：创建 `tomorrow_plans` 时执行确定性规则体检，提示是否违背个人铁律及当前市场 `regime`。
   - **个股分析（`stock_analyzer`）& AI 助手（`assistant`）**：生成分析前注入个人交易体系检查清单，逐项标注满足/违背/未知。
   - **复盘日志（`journal`）**：将触发的 `monitor_rules` 与 `lots` 实际成交关联，统计周度「计划执行率」与「违纪成本」。
   - **策略守护（`guardian`）**：当策略进入 `watch` / `retired` 状态时，一键送 AI 结合近期 `regime` 变化做衰减归因（区分“风格逆风”与“逻辑失效”）。

---

## P1-3：外部 Agent 生态（扩展 Open API / MCP + 临时只读 MCP + `tsp` CLI） `[待开发]`

### A. 扩展 Open API（Tier A）与 MCP 只读工具
在 `backend/app/services/api_gateway.py` 与 `mcp-server/` 中新增独立只读 scope `read:trading`（严格保持最小权限，不开放写持仓/改监控/删策略）：
- `GET /api/watchlist`（自选列表与分组）
- `GET /api/lots/summary` 与 `GET /api/lots/closed`（持仓汇总与已平仓台账）
- `GET /api/journal/entries`（复盘日志与 `tomorrow_plans`）
- `GET /api/cockpit/snapshot`（今日作战室快照）
- `GET /api/guardian/profiles`（策略守护健康度）
- `GET /api/custom/trade-ai-analysis/sessions`（脱敏诊断会话列表）

### B. CLI Agent 原生只读 MCP 挂载模式（解决多轮冷启动）
- 为支持 `--mcp-config` 的 CLI Agent（如 `claude_cli`、`codex_cli`）提供可选研究模式：
  1. TSP 动态签发短生命周期（如 5 分钟）、仅含 `read:market,read:analysis,read:trading` 的临时内存 Token。
  2. 通过临时 MCP 配置挂载本机 `tsp-mcp-server`，让 CLI 在**单进程**内自主完成多轮取数与对比分析。
  3. 请求结束立即吊销临时 Token 并删除临时配置文件；任何写操作仍只以结构化提案返回前端，经用户确认执行。

### C. 轻量 `tsp` CLI 封装（面向任意 Bash/Coding Agent）
- 在仓库新增 `cli/`（薄 HTTP 客户端，零业务逻辑，复用 `TSP_BASE` 与 `TSP_TOKEN`）：
  ```bash
  tsp market overview --json
  tsp kline 600519.SH --days 30 --json
  tsp screener run <strategy_id> --json
  tsp backtest run <strategy_id> --start 2025-01-01 --price-basis qfq --json
  tsp cockpit snapshot --json
  tsp trade-ai diagnose --file trades.csv --json
  ```
- 随包提供一份精简 `SKILL.md` / CLI 使用说明，让无 MCP 支持的脚本或外部 Agent 开箱即用。

---

## P2：长期演进（数据索引、组合风控、重任务子进程隔离） `[待开发]`

### P2-1：轻量本地 SQLite 跨模块元数据索引
- **原则**：行情/指标继续使用 Parquet，导入导出/备份继续使用 JSON；SQLite（`data/user_data/research_index.db`）仅存可重建索引与关联关系（`trades` ↔ `journal_entries` ↔ `strategy_versions` ↔ `ai_sessions` ↔ `behavior_tags`）。
- 提供幂等重建接口 `rebuild_index()` 与面向 AI 助手的检索工具 `search_trading_memory(query, regime, tags, date_range)`。

### P2-2：A 股微观结构与组合级风控
- **交割单解析增强**：支持同日正/反做 T 识别与成本摊薄拆分、分红送转除权校验、以及 `.xlsx` 券商导出直读。
- **组合风险面板**：在持仓、模拟盘与作战室中增加行业/概念暴露集中度、基于当前 `regime` 的建议总仓位上限，以及单日/单周回撤熔断提醒。

### P2-3：重计算 Polars 任务子进程隔离
- 将全量指标计算（`_load_enriched_history`）、全市场策略扫描（`run_all`）等高内存 Polars 任务逐步迁移至独立 worker 子进程（复用现有 `backtest` worker 与任务队列机制）。
- 子进程异常崩溃或触发 OOM 时自动回收并重启，保障 FastAPI 主进程、前端 UI、实时告警推送与已运行会话不中断。

---

## 常用验证命令（PowerShell 5.1）

```powershell
# 后端核心与 P0 测试
Set-Location E:\project\turbo-stock-panel\backend
uv run --offline --with pytest pytest `
  tests/test_p0_stability_and_cli_adapters.py `
  tests/test_ai_provider.py `
  tests/test_assistant_codex.py `
  tests/test_ai_probe.py `
  tests/test_ai_tool_calling.py `
  tests/test_realtime_quotes_settings.py `
  tests/test_precise_daily_repair.py `
  tests/test_packaging_spec.py -q

# 后端 Ruff 检查
uv run --offline --with ruff ruff check `
  app/backtest/matrix.py app/config.py app/services/quote_service.py app/services/screener.py `
  app/services/ai_cli_adapters.py app/services/ai_provider.py app/services/ai_codex_tools.py `
  app/services/config_backup.py app/api/settings.py app/api/strategy.py `
  app/custom/assistant/chat_service.py tests/test_p0_stability_and_cli_adapters.py

# 前端测试、类型检查与构建
Set-Location E:\project\turbo-stock-panel\frontend
pnpm exec vitest run src/pages/settings/AI.test.tsx src/lib/aiSettings.test.ts
if ($LASTEXITCODE -eq 0) { pnpm exec tsc --noEmit }
if ($LASTEXITCODE -eq 0) { pnpm exec vite build }
```
