# 新环境与打包 `.exe` 后端数据故障复盘与防复发清单

> 记录日期：2026-12-27（关联版本：`v0.7.3`，提交：`7c23124` 及后续修复）

在干净新环境（空 `data/` 目录）与打包桌面版 `TSP.exe` 下，同一类问题多次复现：**后端各数据源存在抖动/降级/字段缺失，而上层管道、过滤门控与缓存把局部缺口放大成“页面永久卡住”或“全部策略 0 买入信号”**。本文对完整故障链逐一留痕，并沉淀发版前必查的不变量清单。

---

## 故障链总览

| # | 症状 | 根因 | 修复位置 |
| :- | :--- | :--- | :--- |
| 1 | 策略页长期卡在 `8/437 待重试 8 2%` | `_prepare_screener` 固定要求 `len(broad_days) >= 200`，短窗口（如默认 12 策略池仅需 `71` 天）数学上永不可达；退市/停牌股无异常返回空表被计入失败，第 8 只直接熔断 | `backend/app/services/page_data.py` |
| 2 | 打包 `TSP.exe` 历史回测 `0/12` 全部报 `在指定区间内未产生买入信号`（9/12 非财务策略全灭） | 东财 `push2` 断连后 `_sina_instruments("stock")` 兜底返回的 `listing_date` 为 **`0/5584` 全空**；`matrix.py` 与 `strategy/engine.py` 仅在列缺失时跳过 `exclude_new_days`，全空列导致 `np.isfinite(listing)` 把 100% 全市场过滤成 `False` | `backend/app/plugins/public_cn/provider.py`、`backend/app/backtest/matrix.py`、`backend/app/strategy/engine.py` |
| 3 | 基本面/财务策略（`vq_value_ep_bp`、`vq_small_cap_profitable`、`vq_positive_roe_low_pb`）在有财务文件时仍 `0 信号` | 东财 `RPT_F10_FINANCE_MAINFINADATA` 报 `9701 服务器繁忙` 后降级到 `_get_metrics_fallback_cpd`：① 曾提前 `return` 只拉 13 只；② 字段名误写 `eps` 而非 `eps_basic`；③ 缺少 `XSMLL`/`YSTZ`/`SJLTZ`/`net_margin`；④ `fundamentals.py::load_fundamental_snapshot` 缺任一指标列即 `return None`，连带丢弃全部 6 张财务/分红表 | `backend/app/plugins/public_cn/provider.py`、`backend/app/backtest/fundamentals.py` |
| 4 | 核心指数日K缺失 + 财务四表 `0 行` 被误记为已同步 | ① `push2` 指数维表失败时 `sync_and_persist_index_daily` 直接返回 `0`；② 行情 `push2` 与财务 `datacenter-web` 共用 `_em_down_until` 600s 熔断器，单次抖动连杀 `balance_sheet`/`cash_flow`/`shares`/`dividends`；③ `FinancialScheduler._run_body` 写 `0` 行也记录 `last_sync` | `backend/app/services/index_sync.py`、`backend/app/plugins/public_cn/provider.py`、`backend/app/services/financial_sync.py` |
| 5 | 即使数据后来自动补齐，历史回测仍命中旧的 `0/12` 缓存 | `daily_data_signature` 只看 `kline_daily_enriched` 最新分区 stat，不包含 `instruments/instruments.parquet` 与 `financials/*/part.parquet`（且 ETF 目录误写为 `etf_daily_enriched`）；`auto_bootstrap` 修复维表/财务后也未清理 `strategy_cache` | `backend/app/services/strategy_fingerprint.py`、`backend/app/services/auto_bootstrap.py`、`backend/app/services/financial_sync.py` |
| 6 | Web 端外部系统有 3 个内置站点，打包 `TSP.exe` 为 `0` 个 | `packaging/tsp.spec` 遗漏 `backend/app/services/external_systems_builtins.json`（全量 106 个非 `.py` 资源中唯一缺失项），冻结版启动写入 `seeded_builtin_ids: []` | `packaging/tsp.spec`、`backend/tests/test_packaging_spec.py` |
| 7 | 打包 `TSP.exe` 导出的配置备份 `manifest.json` 中 `app_version` 为空 | `config_backup._app_version()` 直接读取 `parents[3]/VERSION`，冻结版 `_MEIPASS` 不含仓库根 `VERSION` 文件 | `backend/app/services/config_backup.py` |
| 8 | 新环境自动补齐核心指数后 `/api/abnormal/overview` 仍为 `0` 行（重启后才恢复） | `auto_bootstrap` 补齐 `kline_index_daily` 后仅调 `repo.refresh_index_views()`，未刷新内存 `enriched` 缓存（含 `deviate_3d/10d/30d`）也未清理 `abnormal_moves._hist_cache` | `backend/app/services/auto_bootstrap.py`、`backend/app/services/abnormal_moves.py`、`backend/app/api/data.py` |

---

## 为什么 Web 端和打包 `.exe` 会出现数据不一致（四类根因）

1. **源码运行态 vs PyInstaller 冻结态（`sys.frozen` / `_MEIPASS`）的路径与资源差异**：源码模式直接从磁盘读取仓库文件，而打包版只包含 `packaging/tsp.spec` 显式声明进入 `_internal/` 的资源。典型案例：`external_systems_builtins.json` 未加入 `datas` 导致 EXE 外部系统为 `0` 个；`config_backup._app_version()` 读取仓库根 `VERSION` 导致 EXE 备份版本号为空。
2. **独立 `data/` 目录与不同冷启动时机，放大公网数据源抖动的不对称性**：Web（`data-fresh/`）与 EXE（`backend/dist/TSP/data/`）各自拉取公网数据。只要一端恰好遇上东财 `push2` 断连或 `datacenter-web` 繁忙，就可能走新浪兜底（缺 `listing_date`）或触发共享熔断器，造成同一套代码在两端落地的数据不完整。
3. **静默降级 + 持久化空状态，把瞬时故障固化为长期无数据**：如 `load_builtin_catalog()` 读不到 JSON 时静默返回 `[]` 并被持久化为 `seeded: true`；财务同步写入 `0` 行仍记录 `last_sync`；`load_fundamental_snapshot()` 缺单个可选列即丢弃整张快照。
4. **缓存签名漏覆盖与后台补数未刷新内存视图，导致“重启才恢复”的状态漂移**：`daily_data_signature` 漏掉维表与财务表时，数据补齐后仍命中旧的 `0/12` 回测缓存；`auto_bootstrap` 补齐指数日K后未调用 `repo.refresh_cache()` 与 `abnormal_moves.invalidate_cache()`，导致内存 `deviate_3d/10d/30d` 长期为空。

> 上述规范已同步写入仓库强制规则：[`AGENTS.md`](../AGENTS.md) 与 [`CONTRIBUTING.md`](../CONTRIBUTING.md) §8.1 / §9 / §12。

---

## 关键设计约束（不得回退）

1. **新浪名单兜底必须同时补齐股本与上市日期**
   - `_fetch_instruments("stock")` 必须串联 `_enrich_stock_shares()` 和 `_enrich_stock_listing_dates()`（来源：`datacenter-web.eastmoney.com` `RPT_F10_BASIC_ORGINFO`，100 只/批，实测全市场 ~1.5s）。
   - `auto_bootstrap._instruments_need_enrichment()` 检测到 `listing_date` 或 `float_shares` 非空覆盖率 `< 50%` 时，启动后必须自动重拉维表并清缓存。

2. **上市日期过滤区分“部分未知”与“整表全空”**
   - 只要维表里至少有 1 条有效上市日期，未知个股仍严格 fail-closed 拒绝（防止新股漏网）。
   - 只有整表 `listing_date` 列 100% 为空（无任何有效日期）时，才在 `matrix.py` / `strategy/engine.py` 记警告并跳过 `exclude_new_days`，防止把全市场 100% 过滤成 `0 信号`。
   - `listing_filter.local_listing_evidence()` 仍如实报告 `0/N`，不得伪造覆盖证据。

3. **财务快照降级不得整表丢弃，缺失值不得填 `0`**
   - `load_fundamental_snapshot()` 仅要求主键 `{"symbol", "announce_date"}`；其余缺失指标列统一补 `null`（`Float64`），不得填 `0`。
   - `debt_to_asset_ratio` 与 `net_margin` 在主表缺失时，允许按点时（PIT）公式从已同步的 `balance_sheet`（`total_liabilities / total_assets * 100`）和 `income`（`net_income_attributable / revenue * 100`）推导补空。
   - `_get_metrics_fallback_cpd()` 必须分页拉取 `XSMLL`（`gross_margin`）、`YSTZ`（`revenue_yoy`）、`SJLTZ`（`net_income_yoy`）并派生 `net_margin`。
   - `FinancialScheduler.incomplete_financial_tables()` 对 `metrics` 校验核心列是否齐全（防止旧 5 列降级文件长期残留），且仅在写入行数 `> 0` 时更新 `last_sync`。
   - 财务快照 IPC 缓存前缀已升级为 `fundamentals_snapshot_v2_`，避免旧缓存污染。

4. **选股准备与东财熔断器隔离**
   - `_prepare_screener` 的全市场就绪阈值必须随请求窗口 `len(days)` 自适应；退市/停牌股无异常返回空表不得计入连续失败熔断；大范围缺失走单飞 `job_store` 批量同步。
   - 东财行情/列表（`push2`，`_em_down_until`）与财务/机构信息（`datacenter-web`，`_em_finance_down_until`）熔断器必须独立，财务接口允许单次抖动重试、连续 3 次失败才短期冷却（60s）。
   - `sync_and_persist_index_daily` 在东财指数维表失败时，必须保底同步 `INDEX_PAGE_NAMES` 固定核心指数并落盘最小维表。

5. **缓存签名覆盖所有影响选股/回测结果的输入**
   - `daily_data_signature(data_dir, "stock")` 必须包含 `kline_daily_enriched` 最新分区、`instruments/instruments.parquet` 以及全部 6 张 `financials/*/part.parquet` 的 stat 签名。
   - 维表或财务表写入后必须同时清理 `ScreenerService.clear_history_cache("stock")`、`strategy_cache.clear_cache(data_dir)` 并失效对应 `data_status` 缓存。
   - `auto_bootstrap` 补齐指数日K后必须同步调用 `repo.refresh_cache()` 与 `abnormal_moves.invalidate_cache()`。

6. **Web 与打包 `.exe` 资产/接口一致性约束**
   - `backend/app/` 下所有非 `.py` 静态资源（JSON/YAML/MD 等）必须由 `packaging/tsp.spec` 的 `datas` 显式落盘到 `_internal/app/` 对应路径，由 `backend/tests/test_packaging_spec.py::test_spec_covers_all_backend_app_non_py_assets` 强制守卫。
   - 冻结运行态禁止直接读取仓库根 `VERSION` 等源码树文件，版本号统一走 `app.__version__`（已兼容 `_MEIPASS/package.json`）。

---

## 新环境与打包 `.exe` 验收清单

每次重构数据同步链路、升级 `public_cn` 或发布 `TSP.exe` 前，必须在**空 `DATA_DIR`** 下核对：

- [ ] `instruments/instruments.parquet` 行数 `> 5000`，且 `listing_date`、`total_shares`、`float_shares` 非空覆盖率均 `>= 90%`。
- [ ] `kline_daily_enriched` 与 `kline_index_enriched` 分区数均 `>= 200`（即使东财 `push2` 断连）。
- [ ] `financials/{metrics,income,balance_sheet,cash_flow,shares}/part.parquet` 均存在且覆盖 `> 5000` 标的；`metrics` 包含 `bps`/`roe`/`gross_margin`/`revenue_yoy`/`net_income_yoy`。
- [ ] 策略页 `/api/screener/prepare` 返回 `status: "ready"`，不卡在 `待重试`。
- [ ] 历史回测默认 12 个日线策略（近 1 月 `2026-11-27 ~ 2026-12-27` 等典型区间）**不再全军覆没 `0/12`**；非财务策略与财务策略均可产生真实交易。
- [ ] 确认 `daily_data_signature` 在 `instruments.parquet` 或 `financials/*/part.parquet` 更新后发生变化。
- [ ] 回归测试全绿：`tests/test_public_cn_fallback.py`、`tests/test_fundamental_factors.py`、`tests/backtest/test_listing_filter.py`、`tests/test_page_data.py`、`tests/test_fresh_env_fallbacks.py`、`tests/test_index_sync_custom_daily.py`、`tests/test_packaging_spec.py`、`tests/test_external_systems.py`、`tests/test_config_backup.py`。
- [ ] Web 与打包 `.exe` 对比：OpenAPI 路由完全一致，`backend/app/` 非 `.py` 资源 0 遗漏，`/api/external-systems` 均返回全部 3 个内置站点。
