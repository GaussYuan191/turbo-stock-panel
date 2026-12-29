# RD-Agent 能力借鉴开发计划（精简实用版：自由因子工厂 + AI 迭代进化记忆）

> **文档状态声明**（遵循 [`docs/secondary-development.md`](./secondary-development.md) §1 约定）
>
> - 目标仓库：`turbo-stock-panel`（`tick-stock-panel` 二次开发版，当前后端 `v0.7.4`）
> - 文档性质：**可执行开发计划（仅保留对原项目有直接实用价值的 2 项能力）**。文中标注 **`【现状·已可用】`** 的模块、路径与 API 均已在当前仓库核实存在；标注 **`【规划·待实现】`** 的文件、路由、字段与测试均为拟新增项。
> - 参考来源：`microsoft/RD-Agent` 的 2 个轻量可迁移思想——研报 PDF 因子抽取与自修复闭环（`pdf_loader.py`）、Co-STEER 进化记忆与 `HypothesisFeedback`（`quant.py`）。
> - 二次开发分级：**L2（新增模块 + 路由扩展）与局部 L3（改造 `ai_iterator.py`、`api/factors.py`、`api/strategy.py` 及 2 个现有前端组件）**。

---

## 0. 对原项目的真实价值与边界（先看结论）

- **不改实盘交易链路**：不影响下单、撮合、风控与持仓规则，也不会自动上线任何策略或因子。
- **不承诺更高收益**：没有任何工具能保证未来收益率；这两项改动的真实作用是：
  1. **自由因子工厂（Phase 2 / 对应原建议点 1）——唯一可能扩充新 Alpha 来源的能力**：TSP 现有自动挖掘（`mining.py`）只能在固定因子清单里排列组合，上限被已有因子锁死；自由因子工厂把研报/新思路快速翻译成可运行的 `T1 DSL` / `T2 Python` 因子草稿，自动修语法报错、做钳制期 IC 试算与相关性去重，相当于**扩大候选鱼塘、省掉手写调试时间**。
  2. **AI 迭代进化记忆 + 最优回滚（Phase 1 / 对应原建议点 2）——直接提升日常 AI 写策略效率**：解决当前 `AIStrategyIterator` 第 2 轮改坏会覆盖第 1 轮好版本、跨会话反复踩同一个坑的问题，**防改坏、省 Token、少出废稿**。
- **明确不做（Non-Goals）**：
  - **不做** RD-Agent / Qlib / Docker 运行时依赖（全部原生基于 `Polars`、`FastAPI`、`ai_provider.generate_ai_text_with_tools` 与本地 JSON/JSONL，兼容 `TSP.exe`）。
  - **不做** Bandit 自动预算调度（原建议点 3）：当前阶段人工研究为主，维护一套多臂调度状态机属于过度工程，待未来全自动长期挂机确有痛点时再评估。
  - **不绕过** Holdout Vault 钳制与 DSR 多重检验账本（`research_ledger.jsonl`）。
  - **不自动激活**：新因子强制 `status="draft"`，新策略强制 `research_only=True`，最终发布永远由人拍板。

---

## 1. 总体架构与页面落点

### 1.1 现有基座核对（`【现状·已可用】`）

| 能力域 | 现有文件 | 已核实核心接口 / 页面位置 |
| --- | --- | --- |
| 因子注册表 | `backend/app/factors/registry.py` | `FactorSpec`、`all_factors`、`get_factor`、`register_factor`、`factor_dependencies`、`factor_warmup_bars` |
| T1 因子 DSL | `backend/app/factors/dsl.py` | `compile_formula(text) -> CompiledFormula`（25+ 算子；`BASE_COLUMNS`；`FACTOR_COLUMN = "__dsl_factor__"`；`DslError` E001–E016；编译期禁未来函数与嵌套窗口） |
| T2 表达式 Python | `backend/app/factors/py_expr.py` | `compile_python_expression(text) -> CompiledPyExpr`（AST 白名单、`ctx.col(...)` 依赖自动登记、保守预热期推断） |
| 自定义因子存储 | `backend/app/factors/store.py` | `data/user_data/custom_factors/*.json`；ID 正则 `^uf_[a-z0-9_]{1,40}$`；`status` ∈ `{"draft","active","watch","retired"}`；`to_spec`、`save_one`、`register_definition` |
| 因子 API & 页面 | `backend/app/api/factors.py` + `frontend/src/pages/Factors.tsx` | `/api/factors`、`/validate`、`/trial`、`/custom`；页面有 3 个 tab（`discover` / `create` / `library`），因子库组件为 `FactorLibrary.tsx` |
| AI 策略迭代器 & 弹窗 | `backend/app/strategy/ai_iterator.py` + `backend/app/api/strategy.py` | `AIStrategyIterator(max_rounds=4)`、`POST /api/strategies/ai/iterate`；入口在选股页（`/screener`）→ `frontend/src/components/screener/StrategyBuilderDialog.tsx`（勾选「AI 迭代（自动回测诊断优化）」） |
| 防过拟合基座 | `backend/app/backtest/holdout_vault.py` + `research_ledger.py` | `get_vault_status`（盲测禁区 `cutoff_date`）、`record_experiment`（追加至 `data/user_data/research_ledger.jsonl`） |

### 1.2 整合架构

```mermaid
flowchart TD
    subgraph Existing["TSP 现有基座 (已可用)"]
        FREG["factors/{registry,dsl,py_expr,store}.py"]
        FAPI["api/factors.py + FactorLibrary.tsx"]
        AIIT["strategy/ai_iterator.py + StrategyBuilderDialog.tsx"]
        VAULT["backtest/holdout_vault.py"]
        LEDGER["backtest/research_ledger.jsonl"]
    end

    subgraph Part1["模块一: 自由因子工厂 (点 1)"]
        PDF["factors/report_extractor.py"]
        FAC["factors/ai_factory.py"]
        FUI["FactorFactoryDialog.tsx"]
    end

    subgraph Part2["模块二: AI 迭代进化记忆 (点 2)"]
        MEM["strategy/iteration_memory.py"]
        MEMDB["data/user_data/ai_iteration_memory.jsonl"]
    end

    FUI --> FAPI
    PDF --> FAC
    FAPI --> FAC
    FAC -->|"编译 + 自修复"| FREG
    FAC -->|"钳制试算"| VAULT
    FAC -->|"登记 trial"| LEDGER

    AIIT <-->|"检索负知识 / 写入教训"| MEM
    MEM <--> MEMDB
    AIIT -->|"窗口钳制"| VAULT
    AIIT -->|"登记 trial"| LEDGER
```

---

## 2. 模块一：自由因子工厂与研报提取（对应点 1 · 建议最先落地 MVP）

### 2.1 要解决的原项目痛点

TSP 的 `dsl.py` / `py_expr.py` / `store.py` / `/api/factors/trial` 已经很完备，但缺一个“**想法 / 研报 → 自动写公式 → 自动修编译报错 → 盲测隔离试算与去重 → 一键存草稿**”的流水线。并且现有 `/api/factors/trial` 的 `_trial_panel` 使用 `cn_today()` 作为结束日，直接用于自动试算会触碰盲测期。

### 2.2 分两步做（MVP 优先，半天~一天可见效）

- **MVP（先不做 PDF 上传）**：输入「研究主题」或直接「粘贴研报文本/公式描述」→ LLM 生成 **T1 DSL（首选）/ T2 Python** → 自动修复编译报错 → **Holdout Vault 钳制试算** + 与已有因子库去重 → 一键保存 `uf_*` 草稿（`status="draft"`）。
- **完整版（再加 PDF 上传）**：在 `backend/pyproject.toml` 增加纯 Python 依赖 `"pypdf>=5.0"`（无 C 扩展，不影响 `TSP.exe` 打包），支持上传 ≤ `20 MB` / `120` 页研报 PDF 自动分块抽取。

### 2.3 后端设计（`【规划·待实现】`）

#### A. `backend/app/factors/report_extractor.py`
- 支持双输入：PDF 文件（`pypdf`）或纯文本 / Markdown 粘贴。
- 三阶段流水线（借鉴 `RD-Agent/rdagent/scenarios/qlib/factor_experiment_loader/pdf_loader.py`）：
  1. **相关性初筛**：跳过不含可量化因子公式的纯宏观/新闻内容；
  2. **结构化抽取**：输出 `name`、`suggested_id`（`uf_*`）、`economic_rationale`、`math_formula`、`direction_hint`、`required_fields`；
  3. **去重与字段可行性检查**：对照 `dsl.BASE_COLUMNS` ∪ `all_factors()`，缺少本地数据的因子（如 Level-2 委托簿、逐笔盘口）标 `feasible=false` + `missing_fields=[...]`，诚实展示但不进入编译。

#### B. `backend/app/factors/ai_factory.py`
- 单因子 Co-STEER 闭环（上限 `max_repair_rounds = 3`）：
  1. **动态注入上下文**：System Prompt 动态读取 `dsl.OPERATORS`、`dsl.BASE_COLUMNS` 与当前 `all_factors(asset_type=...)`，**优先生成 T1 DSL**，无法表达时才回退 T2 Python（`ctx.col(...)`）。
  2. **静态编译校验**：调用 `compile_formula` / `compile_python_expression`，收集 `DslError`（E001–E016）。
  3. **定点自修复**：把错误码 + 上一版代码反馈给 LLM 修复（如 E009 嵌套窗口、E005 负 shift）。
  4. **受 Holdout Vault 钳制的试算**：新增 `_trial_panel_clamped(engine, data_dir, compiled, asset_type, days)`：
     - 若 Vault 开启，`end = min(cn_today(), cutoff_date)`；
     - 输出 `ic_mean`、`ic_std`、`ir`、`t_newey_west`、`ic_win_rate`、`null_ratio`、`n_dates`。
  5. **去重相关性检查**：与现有因子库代表因子（上限 48 个）算日截面 Rank IC 相关性，输出 `max_corr_with_existing` 与 `most_similar_factor`。
  6. **初筛判定**：`null_ratio <= 0.40`、`|ic_mean| >= 0.015` 或 `|t_newey_west| >= 1.5`、`max_corr_with_existing < 0.85` → 标 `passed_screen`。
- **多重检验强制记账**：每批结束调用 `research_ledger.record_experiment(..., source="factor_factory", n_trials_added=n_trialed)`。
- **草稿落盘**：用户确认后走 `store.to_spec` → `store.register_definition` → `store.save_one`，强制 `status="draft"`，并附带 `provenance` 元数据（来源主题/研报、金融逻辑、初筛指标）。

#### C. `backend/app/api/factors.py` 新增路由
- `POST /api/factors/ai/generate`：按主题生成 N 个候选因子并完成编译自修复与钳制试算；
- `POST /api/factors/ai/from-report`：`multipart/form-data` 上传 PDF 或 JSON 文本，返回抽取清单与批量试算结果；
- `POST /api/factors/ai/save-drafts`：服务端二次校验（fail-closed）后批量保存为 `uf_*` `draft` 因子。

### 2.4 页面上怎么体现

- **入口位置**：**因子页**（`/factors`，[`Factors.tsx`](file:///e:/project/app/tick-stock-panel/frontend/src/pages/Factors.tsx)）→ **「因子库」tab**（`FactorLibrary.tsx`）右上角工具栏新增按钮 **「AI 因子工厂 / 研报提取」**。
- **弹窗 `frontend/src/pages/factors/FactorFactoryDialog.tsx`**：
  - 顶部切换：`按主题生成` / `从研报提取`（粘贴文本或上传 PDF）。
  - 三栏主体：
    - **左栏**：候选列表 + 状态徽章（`通过初筛` / `相关性过高` / `信号弱` / `缺少数据源` / `编译失败`）；
    - **中栏**：生成的 DSL / Python 代码 + 报错与自动修复轨迹；
    - **右栏**：钳制期 `IC`、`IR`、`Newey-West t`、`空值率`、`最大相关性（最相似因子）`。
  - 底部：默认勾选 `通过初筛` 的候选，点 **「保存为草稿」** 写入因子库，并可一键跳转到 **因子回测** 做深度验证。

### 2.5 文件清单与验收测试

| 动作 | 文件路径 | 说明 |
| --- | --- | --- |
| 修改 | `backend/pyproject.toml` | 完整版新增 `"pypdf>=5.0"`（MVP 可先不加） |
| 新增 | `backend/app/factors/report_extractor.py` | 文本/PDF 分块、相关性初筛、抽取、去重与字段校验 |
| 新增 | `backend/app/factors/ai_factory.py` | 编译自修复闭环、钳制试算、去重相关性、DSR 记账 |
| 修改 | `backend/app/api/factors.py` | 新增 `/ai/generate`、`/ai/from-report`、`/ai/save-drafts` 与 `_trial_panel_clamped` |
| 新增 | `frontend/src/pages/factors/FactorFactoryDialog.tsx` | 工厂与研报提取三栏弹窗 |
| 修改 | `frontend/src/pages/factors/FactorLibrary.tsx` | 挂载入口按钮，保存后刷新因子库列表 |
| 新增 | `backend/tests/factors/test_factor_report_extractor.py` | 超限拒绝、缺字段标 `feasible=false`、去重与 Mock LLM 解析 |
| 新增 | `backend/tests/factors/test_factor_ai_factory.py` | E009 编译失败→第 2 轮修复成功、Holdout 钳制断言、DSR 记账断言、强制 `draft` 断言 |

---

## 3. 模块二：AI 策略迭代进化记忆与最优回滚（对应点 2）

### 3.1 要解决的原项目痛点（基于 `backend/app/strategy/ai_iterator.py`）

1. **坏版覆盖好版**：当前循环直接把新代码覆盖 `current_code`，没有记录 `best_code` / `best_score`，一旦某轮改坏（夏普骤降或 0 成交），后续只能在退化版本上继续改。
2. **轮次缺少结构化诊断**：只保存 120 字纯文本 `change_summary`，没有「假设 → 改动 → 指标差值 → 采纳/回滚 → 负知识」。
3. **跨会话失忆**：每次打开 AI 迭代都从零试错，不知道同类策略之前试过哪些无效改法。

### 3.2 后端设计（`【规划·待实现】`）

#### A. 局部改造 `backend/app/strategy/ai_iterator.py`
- 新增 dataclass `IterationRoundRecord`：`round`、`hypothesis`、`target_change`、`stats`、`backtest_error`、`delta_vs_best`、`decision`（`"baseline" | "accept" | "reject" | "error"`）、`rolled_back`、`negative_knowledge`、`code_hash`。
- **最优版本回滚（仅用训练期指标判定）**：
  - 复合判定分 `_score_train_stats(stats)`：交易数 `< 5` 给惩罚分；否则 `sharpe - 0.5 * max(0, abs(max_drawdown) - 0.25)`。
  - 若某轮校验失败、回测报错、`n_trades == 0` 或 `score < best_score - 0.05` → 标 `reject`、`rolled_back=True`，**保持 `current_code = best_code` 进入下一轮**。
  - 循环结束时落盘 `best_code` 而非末轮退化版。
- Prompt 约定在代码块前输出精简标记（解析失败自动降级到 `_extract_summary`，不中断）：
  ```text
  [HYPOTHESIS] 一句话假设
  [CHANGE] 本轮唯一改动点
  [EXPECTED] 预期变动的指标
  ```

#### B. 新增 `backend/app/strategy/iteration_memory.py`（零新依赖，完全离线）
- 落盘 `data/user_data/ai_iteration_memory.jsonl`（线程锁 + `.tmp` 原子写，上限 2000 条，保留最新 1500 条）。
- 单条字段：`entry_id`、`created_at`、`strategy_id`、`asset_type`、`execution_backend`、`prompt_tags`、`factor_refs`、`hypothesis`、`change_summary`、`outcome`（`improved`/`regressed`/`invalid`/`zero_trades`/`overfit_flag`）、`train_delta`、`holdout_verdict`、`lesson`（1–2 句）。
- **离线轻量检索 `retrieve_lessons(...)`**：用词元 Jaccard + 因子名交集 + 后端类型匹配，每次迭代最多注入 **Top-3 负知识 + Top-2 正知识**（总长度 ≤ `600` 字符）。
- **严格防泄漏红线**：`holdout_verdict` 仅作定性标签记录；注入 Prompt 时**严禁包含盲测期日期或具体收益/夏普数值**，只允许定性提醒（如“历史警示：叠加过多过滤条件曾触发过拟合”）。

#### C. `backend/app/api/strategy.py` 扩展
- `AIIterateRequest` 新增：`use_memory: bool = True`、`rollback_on_regress: bool = True`、`asset_type: str = "stock"`。
- `POST /api/strategies/ai/iterate` 响应新增：`best_round`、`rolled_back_rounds`、`memory_hits`、`recorded_lessons`。
- 新增审查/清理接口：
  - `GET /api/strategies/ai/memory?limit=50&outcome=...`
  - `DELETE /api/strategies/ai/memory/{entry_id}`

### 3.3 页面上怎么体现

- **入口位置**：**选股页**（`/screener`）→ 策略创建弹窗（[`StrategyBuilderDialog.tsx`](file:///e:/project/app/tick-stock-panel/frontend/src/components/screener/StrategyBuilderDialog.tsx)）→ 勾选 **「AI 迭代（自动回测诊断优化）」**。
- **弹窗内新增元素**：
  - 两个开关：`复用历史教训`（默认开）、`退化自动回滚`（默认开）。
  - 折叠提示条：「已参考 N 条历史正/负知识」，展开可查看或删除误导性教训。
  - 轮次结果卡升级：每轮带 `基线 / 已采纳 / 已回滚 / 校验失败` 徽章，显示 `假设`、`改动`、`Δ夏普 / Δ回撤 / Δ交易数` 与提炼出的 `负知识`；顶部高亮最终落盘的最优轮次。

### 3.4 文件清单与验收测试

| 动作 | 文件路径 | 说明 |
| --- | --- | --- |
| 新增 | `backend/app/strategy/iteration_memory.py` | JSONL 读写、词元检索、防泄漏投影、原子裁剪 |
| 修改 | `backend/app/strategy/ai_iterator.py` | `IterationRoundRecord`、`best_code` 回滚、标记解析、读写教训 |
| 修改 | `backend/app/api/strategy.py` | 扩展迭代请求/响应，新增 `GET/DELETE /api/strategies/ai/memory` |
| 修改 | `frontend/src/components/screener/StrategyBuilderDialog.tsx` | 开关、历史教训折叠条、轮次状态徽章与最优标注 |
| 新增 | `backend/tests/strategy/test_iteration_memory.py` | 原子写、检索排序、长度截断、holdout 数值防泄漏断言 |
| 修改 | `backend/tests/strategy/test_ai_iterator.py` | 第 2 轮退化触发回滚、最终落盘为最优版断言 |

---

## 4. 合规与回归检查清单

- [ ] **Holdout Vault 钳制**：`_trial_panel_clamped` 与 `ai_iterator` 均严格 `<= cutoff_date`，无直接用 `cn_today()` 泄露盲测期路径。
- [ ] **负知识防泄漏**：注入 Prompt 的历史教训不含盲测期日期与数值。
- [ ] **DSR 记账**：`ai_factory` 与 `ai_iterator` 均如实追加 `research_ledger.jsonl`。
- [ ] **发布闸 fail-closed**：新因子强制 `status="draft"`，新策略强制 `research_only=True`。
- [ ] **Web 与 `TSP.exe` 一致性**：若新增非 `.py` 提示词文件已同步 `packaging/tsp.spec` 并通过 `backend/tests/test_packaging_spec.py`（建议直接内联短提示词常量避免额外资源文件）。
- [ ] **验证命令（在 `tick-stock-panel` 仓库执行）**：
  - `cd backend; uv run --frozen pytest tests/strategy/test_ai_iterator.py tests/strategy/test_iteration_memory.py tests/factors/test_factor_report_extractor.py tests/factors/test_factor_ai_factory.py tests/test_packaging_spec.py`
  - `cd backend; uv run --frozen ruff check app tests`
  - `cd frontend; npm run build`

---

## 5. 推荐落地顺序（4 个小 PR）

| 顺序 | PR 范围 | 验收标志 |
| --- | --- | --- |
| **PR 1** | 模块一 MVP 后端：`ai_factory.py` + `_trial_panel_clamped` + `/api/factors/ai/generate` & `/save-drafts` | 输入研究主题能自动生成 DSL 因子、修报错、钳制试算并存为 `draft` |
| **PR 2** | 模块一前端 + 研报抽取：`FactorFactoryDialog.tsx` + `report_extractor.py` + `pypdf>=5.0` | 因子库页可粘贴/上传研报提取新因子并一键存草稿 |
| **PR 3** | 模块二后端：`iteration_memory.py` + `ai_iterator.py` 回滚 + `/api/strategies/ai/memory` | 退化轮自动回滚，跨会话检索负知识且不泄露盲测数值 |
| **PR 4** | 模块二前端：`StrategyBuilderDialog.tsx` 开关、教训折叠条与回滚徽章 | 弹窗内直观看到每轮采纳/回滚状态与引用教训 |
