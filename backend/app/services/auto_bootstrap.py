"""新环境 / 缺失数据启动后自动后台补齐，避免用户手动点击同步。"""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timedelta

from app.market_time import cn_today

logger = logging.getLogger(__name__)


def _daily_source_usable(capset) -> bool:
    from app.data_providers import custom as custom_sources
    from app.services import preferences
    from app.tickflow.capabilities import Cap

    provider = preferences.get_daily_data_provider()
    if provider != "tickflow" and custom_sources.provider_has_dataset(provider, "daily"):
        return True
    return bool(capset is not None and capset.has(Cap.KLINE_DAILY_BATCH))


def _financial_source_usable(capset) -> bool:
    from app.services.financial_sync import _financial_is_custom
    from app.tickflow.capabilities import Cap

    return bool((capset is not None and capset.has(Cap.FINANCIAL)) or _financial_is_custom())


def _instruments_need_enrichment(df) -> bool:
    """判定个股维表是否为空或关键静态字段大面积缺失（如新浪兜底未补齐 listing_date/float_shares）。"""
    if df is None or df.is_empty():
        return True
    if df.height < 100:
        return False
    for col in ("listing_date", "float_shares"):
        if col not in df.columns:
            return True
        non_null = df.height - int(df[col].null_count())
        if non_null < int(df.height * 0.5):
            return True
    return False


def run_auto_bootstrap(
    app_state,
    stop_event: threading.Event | None = None,
    *,
    full_market: bool | None = None,
) -> dict[str, bool]:
    """执行一次启动期缺失数据检测与后台补齐。

    默认 (full_market=False, 可通过 TSP_AUTO_BOOTSTRAP_FULL=1 恢复全量启动补齐)
    仅做轻量秒开补齐: 股票/指数/ETF 三张维表 + 核心指数近 35 日K, 不在冷启动阶段
    抢占带宽拉取全市场 400 天日K或财务表, 全市场历史留给按需触发或盘后调度。

    返回各分支是否触发了同步动作，便于单元测试断言。
    """
    stop = stop_event or threading.Event()
    run_full = (
        os.environ.get("TSP_AUTO_BOOTSTRAP_FULL", "0") == "1"
        if full_market is None
        else bool(full_market)
    )
    actions = {
        "instruments": False,
        "index_instruments": False,
        "etf_instruments": False,
        "pipeline": False,
        "index": False,
        "financials": False,
    }

    repo = getattr(app_state, "repo", None)
    capset = getattr(app_state, "capabilities", None)
    if repo is None:
        return actions
    data_dir = repo.store.data_dir

    # 1. 等待启动期并行维表线程完成（最多等待 15s）
    deadline_steps = 30
    for _ in range(deadline_steps):
        if stop.is_set():
            return actions
        if not repo.get_instruments().is_empty():
            break
        stop.wait(0.5)
    if stop.is_set():
        return actions

    from app.api.data import invalidate_data_cache
    from app.services import data_publish, index_sync, preferences
    from app.services.screener import enriched_history_days

    if _instruments_need_enrichment(repo.get_instruments()):
        try:
            rows = data_publish.ensure_instruments_synced(repo, "stock", force=True)
            if rows:
                actions["instruments"] = True
                logger.info("auto_bootstrap: 补齐/修复个股维表 %d 只", rows)
        except Exception as exc:  # noqa: BLE001
            logger.warning("auto_bootstrap: 补齐个股维表失败: %s", exc)

    if stop.is_set():
        return actions

    if preferences.get_pipeline_pull_index():
        try:
            rows = data_publish.ensure_instruments_synced(repo, "index")
            if rows:
                actions["index_instruments"] = True
                logger.info("auto_bootstrap: 补齐指数维表 %d 只", rows)
        except Exception as exc:  # noqa: BLE001
            logger.warning("auto_bootstrap: 补齐指数维表失败: %s", exc)

    if stop.is_set():
        return actions

    if preferences.get_pipeline_pull_etf():
        try:
            rows = data_publish.ensure_instruments_synced(repo, "etf")
            if rows:
                actions["etf_instruments"] = True
                logger.info("auto_bootstrap: 补齐 ETF 维表 %d 只", rows)
        except Exception as exc:  # noqa: BLE001
            logger.warning("auto_bootstrap: 补齐 ETF 维表失败: %s", exc)

    if stop.is_set():
        return actions

    # 2. 日K/指标缺失自动拉取
    if _daily_source_usable(capset):
        stock_days = enriched_history_days(data_dir, "stock")
        index_days = enriched_history_days(data_dir, "index")
        if run_full:
            if stock_days < 60 and preferences.get_pipeline_pull_a_share():
                actions["pipeline"] = _run_tracked_pipeline(app_state, repo, capset)
            elif index_days < 60 and preferences.get_pipeline_pull_index():
                try:
                    today = cn_today()
                    start_dt = datetime.combine(today - timedelta(days=400), datetime.min.time())
                    end_dt = datetime.combine(today, datetime.min.time())
                    rows = index_sync.sync_and_persist_index_daily(
                        repo, capset, start_date=start_dt, end_date=end_dt,
                    )
                    repo.refresh_index_views()
                    invalidate_data_cache("index_instruments")
                    invalidate_data_cache("index_daily")
                    invalidate_data_cache("index_enriched")
                    if rows > 0:
                        from app.services import abnormal_moves

                        repo.refresh_cache()
                        abnormal_moves.invalidate_cache()
                        actions["index"] = True
                        logger.info("auto_bootstrap: 补齐核心指数日K %d 行", rows)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("auto_bootstrap: 补齐指数日K失败: %s", exc)
        elif index_days < 5 and preferences.get_pipeline_pull_index():
            # 轻量冷启动: 只补看板核心指数近 35 日K, 不触发全市场 400 天扫盘。
            try:
                from app.services.index_const import CORE_INDEX_SYMBOLS

                today = cn_today()
                start_dt = datetime.combine(today - timedelta(days=35), datetime.min.time())
                end_dt = datetime.combine(today, datetime.min.time())
                rows = index_sync.sync_and_persist_index_daily(
                    repo,
                    capset,
                    start_date=start_dt,
                    end_date=end_dt,
                    symbols_override=list(CORE_INDEX_SYMBOLS),
                )
                repo.refresh_index_views()
                invalidate_data_cache("index_instruments")
                invalidate_data_cache("index_daily")
                invalidate_data_cache("index_enriched")
                if rows > 0:
                    from app.services import abnormal_moves

                    repo.refresh_cache()
                    abnormal_moves.invalidate_cache()
                    actions["index"] = True
                    logger.info("auto_bootstrap: 轻量补齐核心指数近 35 日K %d 行", rows)
            except Exception as exc:  # noqa: BLE001
                logger.warning("auto_bootstrap: 轻量补齐核心指数日K失败: %s", exc)

    if stop.is_set():
        return actions

    # 3. 财务/分红表仅在显式全量引导模式下自动触发
    fs = getattr(app_state, "financial_scheduler", None)
    if run_full and fs is not None and _financial_source_usable(capset):
        try:
            res = fs.ensure_missing_tables()
            actions["financials"] = bool(res and res.get("started"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("auto_bootstrap: 触发财务数据补齐失败: %s", exc)

    return actions


def _run_tracked_pipeline(app_state, repo, capset) -> bool:
    """复用单飞 job_store 与重任务槽触发全市场盘后管道，确保看板/侧栏实时展示进度。"""
    from app.api.data import invalidate_storage_cache
    from app.jobs import daily_pipeline
    from app.services import pipeline_jobs

    job_id, is_new = pipeline_jobs.job_store.create()
    if not is_new:
        logger.info("auto_bootstrap: 已有管道任务运行中 (%s), 跳过重复触发", job_id)
        return False
    if not pipeline_jobs.try_acquire_run_slot(job_id):
        pipeline_jobs.job_store.fail(job_id, "已有数据任务在运行，请稍后重试")
        return False
    qs = getattr(app_state, "quote_service", None)
    try:
        def _progress(stage: str, pct: int, msg: str, stage_pct: int | None = None, skip_log: bool = False) -> None:
            pipeline_jobs.job_store.progress(job_id, stage, pct, msg, stage_pct=stage_pct, skip_log=skip_log)

        logger.info("auto_bootstrap: 检测到本地股票日K不足，自动启动全市场同步 (%s)", job_id)
        if qs:
            pause_ctx = qs.persist_paused() if hasattr(qs, "persist_paused") else qs.paused()
            with pause_ctx:
                result = pipeline_jobs.run_with_capacity(
                    job_id, lambda: daily_pipeline.run_now(repo, capset, on_progress=_progress),
                )
        else:
            result = pipeline_jobs.run_with_capacity(
                job_id, lambda: daily_pipeline.run_now(repo, capset, on_progress=_progress),
            )
        pipeline_jobs.job_store.succeed(job_id, result)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("auto_bootstrap: 全市场自动同步失败: %s", exc)
        pipeline_jobs.job_store.fail(job_id, str(exc))
        return False
    finally:
        pipeline_jobs.release_run_slot(job_id)
        repo.refresh_cache()
        invalidate_storage_cache()


def automatic_bootstrap_enabled() -> bool:
    """Shared opt-out for both startup stages; explicit on-demand sync stays available."""
    return not os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("TSP_AUTO_BOOTSTRAP", "1") != "0"


def start_auto_bootstrap(app_state) -> threading.Event:
    """在后台 daemon 线程启动新环境缺失数据自动补齐；pytest 或显式关闭时跳过。"""
    stop_event = threading.Event()
    if not automatic_bootstrap_enabled():
        return stop_event

    def _runner() -> None:
        if stop_event.wait(2.0):
            return
        try:
            run_auto_bootstrap(app_state, stop_event)
        except Exception:
            logger.exception("auto_bootstrap 后台执行异常")

    threading.Thread(target=_runner, name="auto-data-bootstrap", daemon=True).start()
    return stop_event
