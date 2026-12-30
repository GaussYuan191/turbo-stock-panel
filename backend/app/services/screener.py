"""Screener 服务(§6.3)。

性能优化:
  - enriched parquet 仅存 14 列基础数据, 指标和信号即时计算
  - preset 策略: 从内存缓存或即时计算获取完整指标, ~10-50ms
  - custom SQL: DuckDB (用户传 SQL WHERE 字符串), ~10-50ms
"""
from __future__ import annotations

import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, time as _time, timedelta
from pathlib import Path

import polars as pl

from app.market_time import cn_now
from app.parquet import parquet_glob, scan_enriched_parquet
from app.polars_guard import guarded_collect
from app.tickflow.repository import KlineRepository

logger = logging.getLogger(__name__)

# 常用指标 (MA5/10/20、BOLL(20)、量比等) 的近似最小暖机窗口。
# 用于没有精确回看需求的场景 (自定义 SQL 筛选、盘后管道) 的数据充足性提示 (#303);
# 策略运行用 engine.required_history_bars 的精确值。
MIN_INDICATOR_WARMUP_DAYS = 30


def closed_half_hours(frame: pl.DataFrame, cutoff: datetime) -> pl.DataFrame:
    if frame.is_empty():
        return frame.drop("_complete", strict=False)
    ts = pl.col("datetime")
    if frame.schema["datetime"].time_zone is not None:
        ts = ts.dt.convert_time_zone("Asia/Shanghai").dt.replace_time_zone(None)
    ends = [_time(h, m) for h in (10, 11, 13, 14, 15) for m in (0, 30)
            if (h, m) not in {(13, 0), (15, 30)}]
    frame = frame.with_columns(ts.alias("datetime"))
    valid = (ts <= cutoff) & ts.dt.time().is_in(ends) & ~pl.struct("symbol", "datetime").is_duplicated()
    if "_complete" in frame.columns:
        valid &= pl.col("_complete")
    return frame.filter(valid).drop("_complete", strict=False)


def latest_minute_bar(frame: pl.DataFrame | None, cutoff: datetime) -> str | None:
    """输入窗口中最新已结束的分钟 K 时间（北京时间），不代表全部标的均覆盖。"""
    if frame is None or frame.is_empty() or "datetime" not in frame.columns:
        return None
    ts = pl.col("datetime")
    if frame.schema["datetime"].time_zone is not None:
        ts = ts.dt.convert_time_zone("Asia/Shanghai").dt.replace_time_zone(None)
    valid = ts <= cutoff
    if "_complete" in frame.columns:
        valid &= pl.col("_complete")
    last = frame.select(ts.filter(valid).max()).item()
    return last.strftime("%Y-%m-%d %H:%M") if last else None


def enriched_history_days(data_dir, asset_type: str = "stock", as_of: date | None = None) -> int:
    """本地 enriched 在 as_of 及之前覆盖的交易日数 (#303)。

    按 date=* 分区目录名计数 (目录列举 O(天数)), 不读 parquet 内容 —
    只做数据充足性提示, 不进入指标计算路径。
    """
    from app.tickflow.repository import enriched_dirname

    root = Path(data_dir) / enriched_dirname(asset_type)
    if not root.exists():
        return 0
    days = [d.name[5:] for d in root.glob("date=*") if d.is_dir() and len(d.name) > 5]
    if as_of is not None:
        as_of_s = as_of.isoformat()
        days = [d for d in days if d <= as_of_s]
    return len(days)


# ── 进程级历史数据缓存 (避免 run_all 每次重新扫描 parquet + 计算指标) ──
_history_cache: dict[tuple[str, date, int], tuple[float, pl.DataFrame]] = {}
_HISTORY_CACHE_TTL = 120.0  # 秒

# load_prior_consecutive 最多回看多少个已存在的日分区 (缺列时继续往前找的上限)
_PRIOR_PARTITION_SCAN = 10


def _join_instruments(df: pl.DataFrame, instruments: pl.DataFrame) -> pl.DataFrame:
    if instruments is None or instruments.is_empty():
        return df
    from app.strategy.listing_filter import attach_listing_dates

    df = attach_listing_dates(df, instruments)
    if "name" not in df.columns:
        columns = [c for c in ["symbol", "name", "total_shares", "float_shares"] if c in instruments.columns]
        return df.join(instruments.select(columns), on="symbol", how="left")
    if "name" not in instruments.columns:
        return df
    missing = pl.col("name").is_null() | (pl.col("name").cast(pl.Utf8).str.strip_chars() == "")
    if not df.select(missing.any()).item():
        return df
    # 实时/历史缓存可能已有 name 列却只有部分名称，按行补齐且保持缓存本身不变。
    return (
        df.join(
            instruments.select("symbol", pl.col("name").alias("_instrument_name")),
            on="symbol", how="left", maintain_order="left",
        )
        .with_columns(
            pl.when(missing).then(
                pl.col("_instrument_name").cast(pl.Utf8).str.strip_chars().replace("", None)
            ).otherwise(pl.col("name")).alias("name")
        )
        .drop("_instrument_name")
    )


@dataclass
class ScreenerResult:
    as_of: date
    strategy: str | None
    rows: list[dict] = field(default_factory=list)
    total: int = 0
    elapsed_ms: float = 0.0


class ScreenerService:
    def __init__(self, repo: KlineRepository, asset_type: str = "stock") -> None:
        self.repo = repo
        self.asset_type = asset_type
        from app.tickflow.repository import enriched_dirname
        self._enriched_dirname = enriched_dirname(asset_type)

    @staticmethod
    def clear_history_cache(asset_type: str | None = None) -> None:
        """清空进程级 _history_cache (TTL 缓存)。

        清除数据后调用, 避免内存里的旧历史窗口残留导致策略/看板仍命中旧数据。
        """
        if asset_type is None:
            _history_cache.clear()
        else:
            for key in list(_history_cache):
                if key[0] == asset_type:
                    _history_cache.pop(key, None)

    def _assert_integrity(self, end: date, *, enriched_only=False) -> None:
        from app.services.daily_health import assert_usable

        root = getattr(getattr(self.repo, "store", None), "data_dir", None)
        if root is not None:
            assert_usable(root, self.asset_type, end=end, enriched_only=enriched_only)

    def _load_enriched_for_date(self, target_date: date) -> pl.DataFrame:
        """从 enriched parquet 读取指定日期的基础数据并即时计算完整指标+信号。

        enriched parquet 仅存 14 列。读取后需要即时计算 ma/ema/macd/kdj/rsi/boll/momentum/signal 等列。
        对于最新日, 优先使用内存缓存 (已包含完整指标)。
        """
        self._assert_integrity(target_date, enriched_only=True)
        # 优先使用 repo 最新日缓存
        cache, cache_date = self.repo.get_enriched_latest_asset(self.asset_type)
        if cache is not None and not cache.is_empty() and cache_date == target_date:
            return _join_instruments(cache, self.repo.get_instruments_asset(self.asset_type))

        # 尝试从 repo 级预计算历史缓存中提取目标日期 (仅 stock: 该缓存为股票专用)
        if self.asset_type == "stock":
            cached_hist = self.repo.get_enriched_history(target_date, 1)
            if cached_hist is not None and not cached_hist.is_empty() and "date" in cached_hist.columns:
                df = cached_hist.filter(pl.col("date") == target_date)
                if not df.is_empty():
                    logger.debug("_load_enriched_for_date: repo history cache for %s", target_date)
                    return _join_instruments(df, self.repo.get_instruments_asset(self.asset_type))

        # 历史日期: 从 parquet 读取 14 列, 即时计算指标 (慢路径)
        enriched_dir = self.repo.store.data_dir / self._enriched_dirname
        ds = target_date.isoformat()
        target_parquet = enriched_dir / f"date={ds}" / "part.parquet"

        if not target_parquet.exists():
            return pl.DataFrame()

        try:
            df = pl.read_parquet(target_parquet, glob=False)
        except Exception as e:  # noqa: BLE001
            logger.warning("load_enriched_for_date failed: %s", e)
            return pl.DataFrame()

        if df.is_empty():
            return df

        # 即时计算指标: 需要加载历史窗口作 warmup
        df_full = self._compute_enriched_full(df, target_date)
        return df_full

    def load_prior_consecutive(self, as_of: date, consec_col: str) -> pl.DataFrame:
        """窄读: 仅取前一交易日的 [symbol, consec_col] 两列 (谓词下推到单日 parquet)。

        consecutive_limit_ups / consecutive_limit_downs 是 enriched 的存储列,
        可直接从 parquet 读取, 无需 _load_enriched_for_date 的全量指标重算
        (历史日期该慢路径最坏会触发 9 次全市场 compute_enriched_full)。

        由近到远取 as_of 之前已存在的日分区 (即前一交易日), 读取其
        symbol + consec_col。存储列的值与重算值逐位一致 (连板计数为 run-length,
        150 天 warmup 完全覆盖 A 股最长连板, 二者相等)。

        返回列: symbol, prev_consec。找不到前一交易日时返回空 DataFrame。
        """
        enriched_dir = self.repo.store.data_dir / self._enriched_dirname
        for candidate in self._prior_partition_dates(as_of, _PRIOR_PARTITION_SCAN):
            target_parquet = enriched_dir / f"date={candidate.isoformat()}" / "part.parquet"
            if not target_parquet.exists():
                continue
            try:
                lf = pl.scan_parquet(target_parquet, glob=False)
                cols = lf.collect_schema().names()
            except Exception as e:  # noqa: BLE001
                logger.warning("load_prior_consecutive scan failed for %s: %s", candidate, e)
                return pl.DataFrame()
            # 存储列理论上必含 consec_col; 若该分区缺列则继续向前找 (与旧循环一致)
            if "symbol" not in cols or consec_col not in cols:
                continue
            try:
                return lf.select(
                    "symbol",
                    pl.col(consec_col).alias("prev_consec"),
                ).collect()
            except Exception as e:  # noqa: BLE001
                logger.warning("load_prior_consecutive read failed for %s: %s", candidate, e)
                return pl.DataFrame()
        return pl.DataFrame()

    def _prior_partition_dates(self, as_of: date, limit: int) -> list[date]:
        """enriched 目录里早于 as_of 的分区日期, 由近到远最多 limit 个。

        枚举分区目录而不是按自然日回看固定天数: 春节长假连着调休周末,
        相邻两个交易日能隔 10~11 个自然日 (如 2024-02-08 → 2024-02-19),
        固定窗口会整段落空。与 auction_benchmark._prev_trading_day
        「本地日K分区日期 = 已知交易日集合」同口径。
        """
        enriched_dir = self.repo.store.data_dir / self._enriched_dirname
        days: list[date] = []
        try:
            entries = list(enriched_dir.iterdir())
        except OSError:
            return []
        for part in entries:
            if not part.name.startswith("date="):
                continue
            try:
                day = date.fromisoformat(part.name[5:])
            except ValueError:
                continue
            if day < as_of:
                days.append(day)
        days.sort(reverse=True)
        return days[:limit]

    def _compute_enriched_full(self, df_target: pl.DataFrame, target_date: date) -> pl.DataFrame:
        """从 14 列基础数据即时计算完整 enriched (含全部指标和信号)。

        读取历史数据作为指标计算的 warmup, 计算完成后只返回目标日期的行。
        """
        from app.indicators.pipeline import (
            compute_indicators,
            compute_limit_signals,
            compute_signals,
        )

        # 加载 warmup 历史 (目标日期前 ~120 天)
        enriched_dir = self.repo.store.data_dir / self._enriched_dirname
        start = target_date - timedelta(days=150)
        # turnover_rate 是 enriched 存储列, 必须随行透传: 否则即时计算后该列
        # 丢失, 自定义 SQL 用它做条件会 Binder Error 被吞成空结果 (#187)
        read_cols = ["symbol", "date", "open", "high", "low", "close", "volume",
                     "amount", "raw_close", "raw_high", "raw_low", "turnover_rate"]

        try:
            lf = (
                scan_enriched_parquet(parquet_glob(enriched_dir))
                .filter(
                    (pl.col("date") >= start)
                    & (pl.col("date") <= target_date)
                )
                .sort(["symbol", "date"])
            )
            available = [c for c in read_cols if c in lf.schema]
            df_hist = guarded_collect(lf.select(available), priority="interactive")
        except Exception as e:  # noqa: BLE001
            logger.warning("warmup history load failed: %s", e)
            df_hist = df_target

        if df_hist.is_empty():
            df_hist = df_target

        # 计算指标
        df_full = compute_indicators(df_hist)
        df_full = compute_signals(df_full)

        # 计算涨跌停信号 (需要 instruments; 涨停为股票专有, ETF 跳过)
        instruments = self.repo.get_instruments_asset(self.asset_type)
        if self.asset_type == "stock" and instruments is not None and not instruments.is_empty():
            df_full = compute_limit_signals(
                df_full,
                instruments,
                historical_shares=self.repo.get_historical_shares(),
            )

        # 只保留目标日期
        df_result = df_full.filter(pl.col("date") == target_date)

        return _join_instruments(df_result, instruments)

    def _load_enriched_history(self, target_date: date, lookback_days: int) -> pl.DataFrame:
        """读取目标日期之前的基础行情数据, 供历史窗口策略使用。

        优先从 repo 内存缓存获取 (启动时已预计算), 命中时 0ms。
        缓存 miss 时走 scan_parquet + compute_indicators 慢路径。
        """
        self._assert_integrity(target_date, enriched_only=True)
        # 优先级 1: repo 级预计算缓存 (启动时 _refresh_enriched 已计算完整历史; 仅 stock)
        t0 = time.perf_counter()
        if self.asset_type == "stock":
            cached = self.repo.get_enriched_history(target_date, lookback_days)
            if cached is not None and not cached.is_empty():
                # JOIN instruments (repo 缓存不含 name 等列)
                instruments = self.repo.get_instruments_asset(self.asset_type)
                cached = _join_instruments(cached, instruments)
                elapsed = (time.perf_counter() - t0) * 1000
                logger.info("_load_enriched_history(%s, %d): repo cache hit, %.1fms, %d rows",
                            target_date, lookback_days, elapsed, len(cached))
                return cached

        # 优先级 2: 进程级 history_cache (之前的 TTL 缓存)
        cache_key = (self.asset_type, target_date, lookback_days)
        now = time.monotonic()
        ttl_cached = _history_cache.get(cache_key)
        if ttl_cached is not None:
            ts, cached_df = ttl_cached
            if now - ts < _HISTORY_CACHE_TTL:
                logger.debug("history TTL cache hit: %s lookback=%d", target_date, lookback_days)
                return cached_df
            del _history_cache[cache_key]

        # 优先级 3: scan_parquet + compute_indicators (慢路径, ~5s)
        from app.config import settings

        if (
            settings.polars_subprocess_isolation
            and lookback_days >= 90
            and hasattr(getattr(self.repo, "store", None), "data_dir")
        ):
            from app.services import polars_worker

            try:
                df_full = polars_worker.run_isolated_dataframe_task(
                    "load_enriched_history",
                    {
                        "data_dir": str(self.repo.store.data_dir),
                        "asset_type": self.asset_type,
                        "target_date": target_date.isoformat(),
                        "lookback_days": int(lookback_days),
                    },
                )
                elapsed = (time.perf_counter() - t0) * 1000
                logger.info(
                    "_load_enriched_history(%s, %d): isolated worker completed in %.1fms, %d rows",
                    target_date, lookback_days, elapsed, len(df_full),
                )
                _history_cache[cache_key] = (now, df_full)
                return df_full
            except polars_worker.PolarsWorkerError as exc:
                logger.warning("isolated polars worker failed, falling back in-process: %s", exc)

        df_full = self._load_enriched_history_slow(target_date, lookback_days)
        elapsed = (time.perf_counter() - t0) * 1000
        logger.info("_load_enriched_history(%s, %d): computed in %.1fms, %d rows",
                    target_date, lookback_days, elapsed, len(df_full))

        _history_cache[cache_key] = (now, df_full)
        # TTL 先清一轮; 仍超上限 (2 份) 时按最旧淘汰, 防止宽帧多副本占满内存
        if len(_history_cache) > 2:
            expired = [k for k, (ts, _) in _history_cache.items() if now - ts > _HISTORY_CACHE_TTL]
            for k in expired:
                del _history_cache[k]
            while len(_history_cache) > 2:
                oldest = min(_history_cache, key=lambda k: _history_cache[k][0])
                del _history_cache[oldest]

        return df_full

    def _load_enriched_history_slow(self, target_date: date, lookback_days: int) -> pl.DataFrame:
        logger.warning("_load_enriched_history cache miss, computing indicators (%s, %d)...",
                       target_date, lookback_days)
        from app.indicators.pipeline import (
            compute_indicators,
            compute_limit_signals,
            compute_signals,
        )

        warmup = 60
        start = target_date - timedelta(days=min((lookback_days + warmup) * 2, 180))
        if lookback_days > 90:
            partitions = self._prior_partition_dates(target_date, lookback_days + warmup)
            if partitions:
                start = min(start, partitions[-1])

        enriched_dir = self.repo.store.data_dir / self._enriched_dirname
        # 同 _compute_enriched_full: turnover_rate 存储列随行透传 (#187)
        read_cols = ["symbol", "date", "open", "high", "low", "close", "volume",
                     "amount", "raw_close", "raw_high", "raw_low", "turnover_rate"]

        try:
            df_hist = None
            if self.asset_type == "stock" and hasattr(self.repo, "read_store"):
                df_hist = self.repo.read_store.read_enriched(
                    start,
                    target_date,
                    columns=read_cols,
                    generation=self.repo.get_matrix_data_generation("stock"),
                )
            if df_hist is None:
                # 仅枚举目标窗口内的分区文件, 避免每次扫描全部 2179 个日期目录
                part_files: list[str] = []
                start_s = start.isoformat()
                end_s = target_date.isoformat()
                for p in sorted(enriched_dir.glob("date=*")):
                    if not p.is_dir():
                        continue
                    d_str = p.name[5:]
                    if start_s <= d_str <= end_s:
                        fp = p / "part.parquet"
                        if fp.is_file():
                            part_files.append(str(fp))
                if not part_files:
                    return pl.DataFrame()
                lf = (
                    scan_enriched_parquet(part_files)
                    .filter((pl.col("date") >= start) & (pl.col("date") <= target_date))
                    .sort(["symbol", "date"])
                )
                available = [c for c in read_cols if c in lf.collect_schema().names()]
                df_hist = guarded_collect(lf.select(available), priority="interactive")
        except Exception as e:  # noqa: BLE001
            logger.warning("load_enriched_history failed: %s", e)
            return pl.DataFrame()

        if df_hist.is_empty():
            return pl.DataFrame()

        df_full = compute_indicators(df_hist)
        df_full = compute_signals(df_full)

        instruments = self.repo.get_instruments_asset(self.asset_type)
        if self.asset_type == "stock" and instruments is not None and not instruments.is_empty():
            df_full = compute_limit_signals(
                df_full,
                instruments,
                historical_shares=self.repo.get_historical_shares(),
            )

        df_full = _join_instruments(df_full, instruments)

        # 裁剪掉 warmup 部分, 只保留 lookback 范围 (减少 group_by 开销)。
        # 按交易日计数: 从数据里实际存在的交易日序列取最后 lookback_days 个交易日,
        # 不能用 timedelta(days=N) (自然日), 否则周末/节假日会让窗口偏少, 与回测不一致。
        if "date" in df_full.columns:
            trading_dates = df_full["date"].unique().sort()
            if len(trading_dates) > lookback_days:
                lookback_start = trading_dates[-(lookback_days + 1)]
            else:
                lookback_start = trading_dates[0]
            df_full = df_full.filter(pl.col("date") >= lookback_start)

        return df_full.sort(["symbol", "date"])

    def run(
        self,
        as_of: date,
        conditions: list[str],
        order_by: str | None = None,
        limit: int = 30,
        pool: list[str] | None = None,
    ) -> ScreenerResult:
        """自定义 SQL 条件筛选。

        先通过 Polars 即时计算完整指标, 再用 DuckDB 做 SQL WHERE 过滤。
        kline_enriched DuckDB 视图只有 14 列, 不能直接用于指标过滤。
        """
        self._assert_integrity(as_of)
        t0 = time.perf_counter()

        if not conditions:
            return ScreenerResult(as_of=as_of, strategy=None)

        # 从即时计算获取完整 enriched 数据
        df = self._load_enriched_for_date(as_of)
        if df.is_empty():
            return ScreenerResult(as_of=as_of, strategy=None)

        # Pool 过滤
        if pool:
            df = df.filter(pl.col("symbol").is_in(pool))

        # 用 DuckDB 做 SQL 过滤 (注册临时视图)
        # 用独立的 :memory: 连接 (而非复用 repo 共享连接的 cursor): conditions 是用户
        # 传入的 SQL 片段, 隔离连接下注入至多能碰 read_csv/read_parquet 文件; 若复用共享
        # 连接则会把 app 已注册的真实业务表也暴露给注入, 扩大攻击面。隔离连接创建开销极低。
        # 再关闭 external_access, 让注入的文件读写函数 (read_parquet/COPY 等) 直接报错,
        # 视图数据仍通过 con.register 注入, 不受该开关影响 (#224)。
        con = None
        try:
            import duckdb
            con = duckdb.connect(
                database=":memory:", config={"enable_external_access": False}
            )
            con.register("enriched", df.to_arrow())
            where = " AND ".join(f"({c})" for c in conditions)
            sql = f"SELECT * FROM enriched WHERE {where}"
            if order_by:
                sql += f" ORDER BY {order_by}"
            if limit:
                sql += f" LIMIT {limit}"
            df_result = con.execute(sql).pl()
        except Exception as e:  # noqa: BLE001
            logger.warning("screener SQL query failed: %s", e)
            df_result = pl.DataFrame()
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:  # noqa: BLE001
                    pass

        rows = df_result.to_dicts() if not df_result.is_empty() else []
        elapsed = (time.perf_counter() - t0) * 1000

        return ScreenerResult(
            as_of=as_of,
            strategy=None,
            rows=rows,
            total=len(rows),
            elapsed_ms=elapsed,
        )

    def build_strategy_context(
        self,
        engine,
        as_of: date,
        strategy_ids: list[str],
        *,
        timeframe: str = "1d",
        params_map: dict[str, dict] | None = None,
        overrides_map: dict[str, dict] | None = None,
        current: pl.DataFrame | None = None,
        market=None,
        cache_key: str | None = None,
        local_only: bool = False,
    ):
        """按调用方要求装配标准策略数据上下文，不解释策略公式。"""
        from app.strategy.engine import StrategyDataContext

        self._assert_integrity(as_of)
        if current is None and timeframe != "1m":
            current = self._load_enriched_for_date(as_of)
        if timeframe == "1m":
            # 分钟策略数据源是本地分钟K分区 (与日线 enriched 历史窗口解耦),
            # 声明 daily_history_bars 时先装配日线窗口, 供 preselect_symbols 与策略使用。
            daily_history = None
            if engine is not None:
                daily_bars = engine.minute_daily_history_bars(strategy_ids)
                if daily_bars > 0:
                    daily_history = self._load_enriched_history(as_of, daily_bars + 1)
                    if "date" not in daily_history.columns:
                        raise ValueError("缺少分钟策略所需的已完成日线")
                    daily_history = daily_history.filter(pl.col("date") < as_of)

            freqs_fn = getattr(engine, "minute_freqs", None) if engine is not None else None
            freqs = freqs_fn(strategy_ids) if callable(freqs_fn) else {"1m"}
            if current is None and (freqs != {"30m"} or daily_history is None):
                current = self._load_enriched_for_date(as_of)
            if "1m" in freqs:
                days_fn = getattr(engine, "minute_history_days", None) if engine is not None else None
                days_1m = days_fn(strategy_ids, freq="1m") if callable(days_fn) else 1
                history = self._load_minute_history(as_of, current, days=days_1m)
            else:
                history = pl.DataFrame()

            minute_30m_history = None
            if "30m" in freqs:
                if daily_history is not None:
                    dates = daily_history["date"].unique().sort().tail(daily_bars)
                    daily_history = daily_history.filter(pl.col("date").is_in(dates.implode()))
                    if freqs == {"30m"}:
                        current = daily_history.filter(pl.col("date") == pl.col("date").max())
                days_fn = getattr(engine, "minute_history_days", None) if engine is not None else None
                days_30m = days_fn(strategy_ids, freq="30m") if callable(days_fn) else 15
                preselect_fn = getattr(engine, "minute_preselect_symbols", None) if engine is not None else None
                preselected = (
                    preselect_fn(
                        strategy_ids,
                        daily_history,
                        params_map=params_map,
                        overrides_map=overrides_map,
                        freq="30m",
                    )
                    if callable(preselect_fn)
                    else None
                )
                minute_30m_history = self._load_minute_30m_history(
                    as_of,
                    current,
                    days=days_30m,
                    target_symbols=preselected,
                    daily_history=daily_history,
                    local_only=local_only,
                )

            cutoff = cn_now().replace(tzinfo=None)
            if minute_30m_history is not None:
                minute_30m_history = closed_half_hours(minute_30m_history, min(
                    cutoff, datetime.combine(as_of, _time(15)),
                ))
            minute_data_at = {
                "1m": latest_minute_bar(history, cutoff),
                "30m": latest_minute_bar(minute_30m_history, cutoff),
            }
            return StrategyDataContext(
                minute_data_at=minute_data_at,
                formal_signal=True,
                asset_type=self.asset_type,
                timeframe=timeframe,
                as_of=as_of,
                current=current,
                history=history,
                daily_history=daily_history,
                minute_30m_history=minute_30m_history,
                market=None,
                cache_key=cache_key,
            )
        history_bars = engine.required_history_bars(
            strategy_ids,
            params_map=params_map,
            overrides_map=overrides_map,
        )
        history = None
        if history_bars > 1:
            history = self._load_enriched_history(as_of, history_bars)
        # enriched 换代号: 供 engine.build_shared_matrix 的矩阵缓存做失效指纹
        # (取不到时 None → 缓存 fail-closed 不启用)
        try:
            data_generation = self.repo.get_matrix_data_generation(self.asset_type)
        except Exception:  # noqa: BLE001
            data_generation = None
        return StrategyDataContext(
            asset_type=self.asset_type,
            timeframe=timeframe,
            as_of=as_of,
            current=current,
            history=history,
            market=market,
            cache_key=cache_key,
            data_generation=data_generation,
        )

    def _load_minute_history(
        self, as_of: date, current: pl.DataFrame | None, *, days: int = 1
    ) -> pl.DataFrame:
        """分钟策略数据源: 优先 as_of 当日分钟分区, 缺失时回退全市场最近分区。

        只按日期直读单个或近期几个分区文件 (get_minute_by_dates), 与全量 glob 扫描解耦,
        内存只随窗口大小走。标的池限定为 enriched 快照 universe;
        分区与快照的日期差是允许的 (分钟分区可能比 enriched 更新, 行自带时间戳)。
        """
        if self.asset_type != "stock":
            raise ValueError("分钟策略当前仅支持 A 股")
        symbols: list[str] = []
        if current is not None and not current.is_empty():
            symbols = current["symbol"].cast(pl.Utf8).unique().to_list()
        if not symbols:
            return pl.DataFrame()
        if days > 1:
            avail = self.repo.list_minute_dates(as_of - timedelta(days=max(days * 3, 20)), as_of, "stock")
            if avail:
                return self.repo.get_minute_by_dates(symbols, avail[-days:])
        df = self.repo.get_minute_by_dates(symbols, [as_of])
        if df.is_empty():
            fallback = self.repo.latest_minute_date_global()
            if fallback is None:
                raise ValueError(
                    "无分钟K数据 — 请先在 数据→分钟K 完成同步, 或开启盘中增量刷新"
                )
            if fallback != as_of:
                df = self.repo.get_minute_by_dates(symbols, [fallback])
        return df

    @staticmethod
    def _aggregate_1m_to_30m(df: pl.DataFrame, *, complete_only: bool = False, mark_complete: bool = False) -> pl.DataFrame:
        """将 A 股 1 分钟 K 线聚合成标准 8 根 30 分钟 K 线 (10:00..15:00)。"""
        if df.is_empty():
            return df
        ts_expr = pl.col("datetime")
        if df.schema["datetime"].time_zone is not None:
            ts_expr = ts_expr.dt.convert_time_zone("Asia/Shanghai").dt.replace_time_zone(None)
        work = df.with_columns(ts_expr.cast(pl.Datetime("us")).alias("datetime"))
        t = pl.col("datetime").dt.time()
        work = work.filter(
            t.is_between(_time(9, 30), _time(11, 30))
            | t.is_between(_time(13, 0), _time(15, 0))
        )
        if complete_only:
            work = work.filter(~t.is_in([_time(9, 30), _time(13, 0)]))
            work = work.unique(subset=["symbol", "datetime"], keep="last")
        if work.is_empty():
            return work
        mins = pl.col("datetime").dt.hour().cast(pl.Int32) * 60 + pl.col("datetime").dt.minute().cast(pl.Int32)
        bucket_min = (
            pl.when(mins <= 600).then(600)
            .when(mins <= 630).then(630)
            .when(mins <= 660).then(660)
            .when(mins <= 690).then(690)
            .when(mins <= 810).then(810)
            .when(mins <= 840).then(840)
            .when(mins <= 870).then(870)
            .otherwise(900)
        )
        work = work.with_columns(
            (
                pl.col("datetime").dt.date().cast(pl.Datetime("us"))
                + pl.duration(minutes=bucket_min)
            ).alias("_bucket_dt")
        ).sort(["symbol", "datetime"])
        aggs = [
            pl.col("open").first().alias("open"),
            pl.col("high").max().alias("high"),
            pl.col("low").min().alias("low"),
            pl.col("close").last().alias("close"),
            pl.col("volume").sum().alias("volume"),
        ]
        if "amount" in work.columns:
            aggs.append(pl.col("amount").sum().alias("amount"))
        else:
            aggs.append(pl.lit(None, dtype=pl.Float64).alias("amount"))
        if complete_only:
            aggs.append(pl.col("datetime").dt.truncate("1m").n_unique().alias("_minutes"))
        elif mark_complete:
            # 只标记覆盖，不过滤传给策略的原有窗口。集合竞价/午后起点不计入 30 根。
            minutes = pl.col("datetime").dt.truncate("1m")
            aggs.append((minutes.filter(~t.is_in([_time(9, 30), _time(13, 0)])).n_unique() == 30).alias("_complete"))
        bars = work.group_by(["symbol", "_bucket_dt"]).agg(aggs)
        if complete_only:
            bars = bars.filter(pl.col("_minutes") == 30).drop("_minutes")
        return bars.rename({"_bucket_dt": "datetime"}).sort(["symbol", "datetime"])

    def _load_minute_30m_history(
        self,
        as_of: date,
        current: pl.DataFrame | None,
        *,
        days: int = 15,
        target_symbols: list[str] | None = None,
        daily_history: pl.DataFrame | None = None,
        local_only: bool = False,
    ) -> pl.DataFrame:
        """为多日 30 分钟策略装配 30m K 线窗口 (优先本地 1m 聚合, 不足时走隔离的 kline_minute_30m 缓存按需补拉)。"""
        if self.asset_type != "stock":
            raise ValueError("分钟策略当前仅支持 A 股")

        if target_symbols is not None:
            symbols = [str(s) for s in target_symbols if s]
        elif current is not None and not current.is_empty():
            ordered = current.sort("amount", descending=True, nulls_last=True) if "amount" in current.columns else current
            symbols = ordered["symbol"].cast(pl.Utf8).unique(maintain_order=True).head(300).to_list()
        else:
            symbols = []

        empty = pl.DataFrame(schema={
            "symbol": pl.Utf8,
            "datetime": pl.Datetime("us"),
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Float64,
            "amount": pl.Float64,
        })
        if not symbols:
            return empty

        # Path 1: 本地 1m 分区已覆盖 >= days 个交易日且包含 as_of 与大部分目标标的
        avail_1m = self.repo.list_minute_dates(as_of - timedelta(days=max(days * 3, 25)), as_of, "stock")
        if len(avail_1m) >= days and as_of in avail_1m:
            raw_1m = self.repo.get_minute_by_dates(symbols, avail_1m[-days:])
            if not raw_1m.is_empty():
                covered = raw_1m.filter(pl.col("datetime").dt.date() == as_of)["symbol"].n_unique()
                if covered >= max(1, len(symbols) // 2):
                    return self._aggregate_1m_to_30m(raw_1m, complete_only=True)

        # Path 2: 隔离的 30m 缓存 (data/kline_minute_30m/) + 按需补拉
        cache_root = Path(self.repo.store.data_dir) / "kline_minute_30m"
        target_dates: list[date] = []
        if daily_history is not None and not daily_history.is_empty() and "date" in daily_history.columns:
            target_dates = (
                daily_history.filter(pl.col("date") <= as_of)["date"]
                .unique()
                .sort()
                .tail(days)
                .to_list()
            )
        if target_dates and as_of not in target_dates:
            target_dates = [*target_dates, as_of][-days:]
        if not target_dates:
            start_guess = as_of - timedelta(days=max(days * 2 + 5, 25))
            d = start_guess
            while d <= as_of:
                if d.weekday() < 5:
                    target_dates.append(d)
                d += timedelta(days=1)
            target_dates = target_dates[-days:]

        cached_frames: list[pl.DataFrame] = []
        if cache_root.exists():
            for d in target_dates:
                part = cache_root / f"date={d.isoformat()}" / "part.parquet"
                if part.exists():
                    try:
                        f = pl.read_parquet(part).filter(pl.col("symbol").is_in(symbols))
                        if not f.is_empty():
                            cached_frames.append(f)
                    except Exception:  # noqa: BLE001
                        pass

        cached = pl.concat(cached_frames, how="vertical_relaxed") if cached_frames else empty
        cutoff = cn_now().replace(tzinfo=None)
        cached = closed_half_hours(cached, cutoff)
        sym_set = set(symbols)
        if cached.is_empty():
            missing_symbols = list(symbols)
        else:
            ends = [_time(10), _time(10, 30), _time(11), _time(11, 30), _time(13, 30),
                    _time(14), _time(14, 30), _time(15)]
            required = max((datetime.combine(as_of, t) for t in ends if datetime.combine(as_of, t) <= cutoff),
                           default=datetime.combine(as_of, _time()))
            stats = cached.group_by("symbol").agg(
                pl.col("datetime").max().alias("_max_date"),
                pl.len().alias("_n"),
            )
            ok_syms = set(
                stats.filter((pl.col("_max_date") >= required) & (pl.col("_n") >= 60))["symbol"].to_list()
            )
            missing_symbols = [s for s in symbols if s not in ok_syms and s in sym_set]

        if missing_symbols and not local_only:
            from app.market_time import CN_TZ
            from app.services import kline_sync
            from app.tickflow.capabilities import CapabilitySet

            start_dt = datetime.combine(target_dates[0], _time(9, 25), tzinfo=CN_TZ)
            end_dt = datetime.combine(as_of, _time(15, 5), tzinfo=CN_TZ)
            capset = CapabilitySet(set())

            def _fetch_one(sym: str) -> pl.DataFrame | None:
                try:
                    frame = kline_sync.fetch_minute_window(
                        sym, start_dt, end_dt, asset_type="stock",
                        capset=capset, raw_basis=True, freq="30m",
                    )
                    return frame if frame is not None and not frame.is_empty() else None
                except Exception as exc:  # noqa: BLE001
                    logger.warning("30m fetch skipped for %s: %s", sym, exc)
                    return None

            fetched_frames: list[pl.DataFrame] = []
            with ThreadPoolExecutor(max_workers=8) as pool:
                for res in pool.map(_fetch_one, missing_symbols):
                    if res is not None and not res.is_empty():
                        fetched_frames.append(res)

            if fetched_frames:
                fetched = pl.concat(fetched_frames, how="vertical_relaxed")
                ts_expr = pl.col("datetime")
                if fetched.schema["datetime"].time_zone is not None:
                    ts_expr = ts_expr.dt.convert_time_zone("Asia/Shanghai").dt.replace_time_zone(None)
                fetched = fetched.select([
                    pl.col("symbol").cast(pl.Utf8),
                    ts_expr.cast(pl.Datetime("us")).alias("datetime"),
                    pl.col("open").cast(pl.Float64, strict=False),
                    pl.col("high").cast(pl.Float64, strict=False),
                    pl.col("low").cast(pl.Float64, strict=False),
                    pl.col("close").cast(pl.Float64, strict=False),
                    pl.col("volume").cast(pl.Float64, strict=False),
                    (
                        pl.col("amount").cast(pl.Float64, strict=False)
                        if "amount" in fetched.columns
                        else pl.lit(None, dtype=pl.Float64)
                    ).alias("amount"),
                ]).drop_nulls(["symbol", "datetime", "close"])

                fetched = closed_half_hours(fetched, cutoff)
                # 除权对齐: 若 30m 源返回未复权价格 (匹配 raw_close 而非 qfq close), 按日线 qfq/raw 比例折算
                if (
                    daily_history is not None
                    and not daily_history.is_empty()
                    and {"symbol", "date", "close", "raw_close"}.issubset(daily_history.columns)
                ):
                    factors = (
                        daily_history.select([
                            pl.col("symbol").cast(pl.Utf8),
                            pl.col("date"),
                            (
                                pl.when(pl.col("raw_close") > 0)
                                .then(pl.col("close") / pl.col("raw_close"))
                                .otherwise(1.0)
                            ).alias("_qfq_ratio"),
                        ])
                        .filter((pl.col("_qfq_ratio") - 1.0).abs() > 1e-4)
                    )
                    if not factors.is_empty():
                        fetched = (
                            fetched.with_columns(pl.col("datetime").dt.date().alias("_d"))
                            .join(factors, left_on=["symbol", "_d"], right_on=["symbol", "date"], how="left")
                            .with_columns(pl.col("_qfq_ratio").fill_null(1.0))
                            .with_columns([
                                (pl.col("open") * pl.col("_qfq_ratio")).alias("open"),
                                (pl.col("high") * pl.col("_qfq_ratio")).alias("high"),
                                (pl.col("low") * pl.col("_qfq_ratio")).alias("low"),
                                (pl.col("close") * pl.col("_qfq_ratio")).alias("close"),
                            ])
                            .drop(["_d", "_qfq_ratio"])
                        )

                # 按交易日原子落盘到隔离目录 kline_minute_30m/date=YYYY-MM-DD/part.parquet
                fetched_with_date = fetched.with_columns(pl.col("datetime").dt.date().alias("_d"))
                for part_key, part_df in fetched_with_date.partition_by("_d", as_dict=True).items():
                    d_val = part_key[0]
                    part_dir = cache_root / f"date={d_val.isoformat()}"
                    part_dir.mkdir(parents=True, exist_ok=True)
                    part_path = part_dir / "part.parquet"
                    new_rows = part_df.drop("_d")
                    if part_path.exists():
                        try:
                            existing = pl.read_parquet(part_path)
                            new_rows = pl.concat([existing, new_rows], how="vertical_relaxed")
                        except Exception:  # noqa: BLE001
                            pass
                    new_rows = new_rows.unique(subset=["symbol", "datetime"], keep="last").sort(["symbol", "datetime"])
                    tmp_path = part_dir / f"part.{os.getpid()}.tmp.parquet"
                    new_rows.write_parquet(tmp_path)
                    os.replace(tmp_path, part_path)

                cached = (
                    pl.concat([cached, fetched], how="vertical_relaxed")
                    if not cached.is_empty()
                    else fetched
                ).unique(subset=["symbol", "datetime"], keep="last")

        if cached.is_empty():
            return empty
        min_date = target_dates[0]
        return (
            cached.filter(
                pl.col("symbol").is_in(symbols)
                & pl.col("datetime").dt.date().is_between(min_date, as_of)
            )
            .sort(["symbol", "datetime"])
        )

    def latest_date(self) -> date | None:
        if self.asset_type != "stock":
            _, d = self.repo.get_enriched_latest_asset(self.asset_type)
            return d
        d = self.repo.enriched_latest_date()
        if d:
            return d
        # 回退 DuckDB
        try:
            res = self.repo.execute_one(
                "SELECT max(date) FROM kline_enriched",
            )
            if res and res[0]:
                d = res[0]
                return d if isinstance(d, date) else date.fromisoformat(str(d))
        except Exception:  # noqa: BLE001
            return None
        return None

    def coverage_warnings(self, as_of: date, *, required_bars: int | None = None) -> list[str]:
        """数据充足性提示 (#303): enriched 覆盖不足时返回用户可读警告, 充足返回 []。

        空库首跑只拉到 1 个交易日时, 均线/动量/量比等指标暖机不足, 策略会静默
        全 0 — 这里把"数据不够"显式说出来。required_bars 缺省用通用暖机窗口
        (自定义 SQL 筛选); 策略运行传 engine.required_history_bars 的精确值。
        available 为 0 时 enriched 为空, 上层 latest_date 已 400, 不重复提示。
        """
        available = enriched_history_days(self.repo.store.data_dir, self.asset_type, as_of)
        if available == 0:
            return []
        need = required_bars if required_bars and required_bars > 0 else MIN_INDICATOR_WARMUP_DAYS
        if available >= need:
            return []
        return [
            f"本地数据仅覆盖 {available} 个交易日, 低于本次计算所需约 {need} 天暖机窗口 — "
            "指标可能失真或全部落空 (策略命中 0)。建议先全量回填日K并重算指标 "
            "(数据页「日K批量同步」, 符号需带交易所后缀)"
        ]
