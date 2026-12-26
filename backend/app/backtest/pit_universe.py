"""历史点时（Point-in-Time）ST 状态表、退市股治理与正式研究复权基准。

解决传统 A 股回测中两类样本池偏差：
1. **静态 `exclude_st`**：用当前 `instruments.parquet` 名称过滤全部历史日，既会把后来
   戴帽的股票从历史剔除（前视泄漏），又无法剔除已经摘帽的股票在 ST 期的历史交易。
2. **幸存者偏差**：现存 `instruments.parquet` 不含退市股，本模块提供本地退市标的扫描、
   外部导入与统一汇总审计。

数据目录：``data/pit_universe/``
- ``st_history.parquet``：``symbol, start_date, end_date(nullable), is_st, name, source``
- ``delisted_instruments.parquet``：``symbol, name, listing_date, delist_date, last_trade_date, source``
"""
from __future__ import annotations

import logging
import os
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from app.market_time import cn_today
from app.price_limits import is_risk_warning_name, polars_is_risk_warning_name

logger = logging.getLogger(__name__)

PIT_DIR_NAME = "pit_universe"
ST_HISTORY_FILE = "st_history.parquet"
DELISTED_FILE = "delisted_instruments.parquet"

_ST_SCHEMA = {
    "symbol": pl.Utf8,
    "start_date": pl.Date,
    "end_date": pl.Date,
    "is_st": pl.Boolean,
    "name": pl.Utf8,
    "source": pl.Utf8,
}

_DELISTED_SCHEMA = {
    "symbol": pl.Utf8,
    "name": pl.Utf8,
    "listing_date": pl.Date,
    "delist_date": pl.Date,
    "last_trade_date": pl.Date,
    "source": pl.Utf8,
}

_lock = threading.Lock()
_st_cache: dict[str, tuple[int, int, pl.DataFrame]] = {}


def _pit_dir(data_dir: Path) -> Path:
    return data_dir / PIT_DIR_NAME


def _st_path(data_dir: Path) -> Path:
    return _pit_dir(data_dir) / ST_HISTORY_FILE


def _delisted_path(data_dir: Path) -> Path:
    return _pit_dir(data_dir) / DELISTED_FILE


def _empty_st_df() -> pl.DataFrame:
    return pl.DataFrame(schema=_ST_SCHEMA)


def _empty_delisted_df() -> pl.DataFrame:
    return pl.DataFrame(schema=_DELISTED_SCHEMA)


def _parse_date(val: Any, *, field_name: str, required: bool = False) -> date | None:
    if val is None or (isinstance(val, str) and not val.strip()):
        if required:
            raise ValueError(f"缺少必填日期字段: {field_name}")
        return None
    if isinstance(val, date):
        return val
    try:
        return date.fromisoformat(str(val).strip()[:10])
    except ValueError as exc:
        raise ValueError(f"日期格式错误 ({field_name}): {val!r}，应为 YYYY-MM-DD") from exc


def load_st_history(data_dir: Path | None) -> pl.DataFrame:
    """读取历史点时 ST 状态表（带文件签名缓存，文件不存在时返回空表）。"""
    if data_dir is None:
        return _empty_st_df()
    path = _st_path(data_dir)
    if not path.is_file():
        return _empty_st_df()
    try:
        stat = path.stat()
    except OSError:
        return _empty_st_df()
    cache_key = str(path.resolve())
    with _lock:
        cached = _st_cache.get(cache_key)
        if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
            return cached[2]
    try:
        df = pl.read_parquet(path)
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取点时 ST 历史表失败 (%s): %s", path, exc)
        return _empty_st_df()
    if df.is_empty():
        return _empty_st_df()
    with _lock:
        _st_cache[cache_key] = (stat.st_mtime_ns, stat.st_size, df)
    return df


def _write_parquet_atomic(path: Path, df: pl.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    df.write_parquet(tmp)
    os.replace(tmp, path)
    cache_key = str(path.resolve())
    with _lock:
        _st_cache.pop(cache_key, None)


# Old current_snapshot rows were backdated to the IPO without storing a true
# observation date. They are retained for inspection but never treated as events.
_LEGACY_SNAPSHOT = "current_snapshot"
_OBSERVATION = "observed_date"


def _st_priority() -> pl.Expr:
    return (
        pl.when(pl.col("source") == "official").then(pl.lit(4))
        .when(pl.col("source") == "imported").then(pl.lit(3))
        .when(pl.col("source") == _OBSERVATION).then(pl.lit(1))
        .when(pl.col("source") == _LEGACY_SNAPSHOT).then(pl.lit(0))
        .otherwise(pl.lit(2))
    )


def _st_events(history: pl.DataFrame) -> pl.DataFrame:
    # Older user-supplied interval tables without a source column are explicit
    # intervals, not rows made by the historical snapshot scanner.
    if "source" not in history.columns:
        history = history.with_columns(pl.lit("imported").alias("source"))
    return history.with_columns(_st_priority().alias("_prio")).filter(
        (pl.col("_prio") > 0) & pl.col("start_date").is_not_null()
        & ((pl.col("source") != _OBSERVATION) | (pl.col("end_date") == pl.col("start_date")))
    )


def _st_sort(frame: pl.DataFrame) -> pl.DataFrame:
    # Highest source authority last, then later start and shorter interval.
    # Last key resolves malformed, exactly contradictory rows conservatively.
    return frame.sort(
        ["_prio", "start_date", "end_date", "is_st"],
        descending=[False, False, True, False], nulls_last=False,
    )


def save_st_history(
    data_dir: Path,
    records: list[dict[str, Any]],
    *,
    merge: bool = True,
    default_source: str = "imported",
) -> dict[str, Any]:
    """校验并原子写入历史点时 ST 区间表。"""
    rows: list[dict[str, Any]] = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        sym = str(rec.get("symbol") or "").strip().upper()
        if not sym:
            raise ValueError("ST 记录缺少 symbol")
        start_d = _parse_date(rec.get("start_date"), field_name="start_date", required=True)
        end_d = _parse_date(rec.get("end_date"), field_name="end_date", required=False)
        if end_d is not None and start_d is not None and end_d < start_d:
            raise ValueError(f"{sym} 的 end_date ({end_d}) 不能早于 start_date ({start_d})")
        rows.append({
            "symbol": sym,
            "start_date": start_d,
            "end_date": end_d,
            "is_st": bool(rec.get("is_st", True)),
            "name": str(rec.get("name") or ""),
            "source": str(rec.get("source") or default_source),
        })

    incoming = pl.DataFrame(rows, schema=_ST_SCHEMA) if rows else _empty_st_df()
    if merge:
        existing = load_st_history(data_dir)
        if not existing.is_empty():
            combined = pl.concat([existing.select(list(_ST_SCHEMA.keys())), incoming], how="vertical")
        else:
            combined = incoming
    else:
        combined = incoming

    if not combined.is_empty():
        # The latest correction at the same priority supersedes a previous row;
        # a lower-authority import or scanner observation cannot replace it.
        combined = (
            combined.with_columns(_st_priority().alias("_prio"))
            .sort("_prio", maintain_order=True)
            .unique(subset=["symbol", "start_date", "end_date"], keep="last")
            .drop("_prio")
            .sort(["symbol", "start_date"])
        )

    _write_parquet_atomic(_st_path(data_dir), combined)
    return {
        "rows_total": int(combined.height),
        "symbols_covered": int(combined["symbol"].n_unique()) if not combined.is_empty() else 0,
        "rows_written": int(incoming.height),
    }


def load_delisted_instruments(data_dir: Path | None) -> pl.DataFrame:
    if data_dir is None:
        return _empty_delisted_df()
    path = _delisted_path(data_dir)
    if not path.is_file():
        return _empty_delisted_df()
    try:
        df = pl.read_parquet(path)
        return df if not df.is_empty() else _empty_delisted_df()
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取退市标的清单失败 (%s): %s", path, exc)
        return _empty_delisted_df()


def save_delisted_instruments(
    data_dir: Path,
    records: list[dict[str, Any]],
    *,
    merge: bool = True,
    default_source: str = "imported",
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        sym = str(rec.get("symbol") or "").strip().upper()
        if not sym:
            raise ValueError("退市标的记录缺少 symbol")
        rows.append({
            "symbol": sym,
            "name": str(rec.get("name") or ""),
            "listing_date": _parse_date(rec.get("listing_date"), field_name="listing_date"),
            "delist_date": _parse_date(rec.get("delist_date"), field_name="delist_date"),
            "last_trade_date": _parse_date(rec.get("last_trade_date"), field_name="last_trade_date"),
            "source": str(rec.get("source") or default_source),
        })

    incoming = pl.DataFrame(rows, schema=_DELISTED_SCHEMA) if rows else _empty_delisted_df()
    if merge:
        existing = load_delisted_instruments(data_dir)
        if not existing.is_empty():
            combined = pl.concat([existing.select(list(_DELISTED_SCHEMA.keys())), incoming], how="vertical")
        else:
            combined = incoming
    else:
        combined = incoming

    if not combined.is_empty():
        combined = (
            combined.with_columns(
                pl.when(pl.col("source").is_in(["imported", "official"]))
                .then(pl.lit(0))
                .otherwise(pl.lit(1))
                .alias("_prio")
            )
            .sort(["symbol", "_prio"])
            .unique(subset=["symbol"], keep="first")
            .drop("_prio")
            .sort("symbol")
        )

    _write_parquet_atomic(_delisted_path(data_dir), combined)
    return {
        "rows_total": int(combined.height),
        "rows_written": int(incoming.height),
    }


def build_pit_st_matrix(
    timestamp_labels: tuple[str, ...] | list[str],
    symbols: tuple[str, ...] | list[str],
    names: tuple[str, ...] | list[str],
    st_history: pl.DataFrame | None,
) -> np.ndarray | None:
    """构建 `(T, N)` 点时 ST 布尔矩阵（True=该日属于 ST/风险警示状态）。

    - ``st_history`` 为空时返回 ``None``，调用方走静态名称回退（零开销）。
    - 有记录者仅按有效区间（官方优先）或新快照的观测当日判定；
      False 表示当日无已知 ST 排除依据，并不证明历史上为非 ST。旧回填快照不生效。
    - 无记录的标的回退到静态 ``is_risk_warning_name(name)``。
    """
    if st_history is None or st_history.is_empty() or not timestamp_labels or not symbols:
        return None

    t_len = len(timestamp_labels)
    n_len = len(symbols)
    days = np.asarray([str(lbl)[:10] for lbl in timestamp_labels], dtype="datetime64[D]")
    sym_to_col = {str(sym): i for i, sym in enumerate(symbols)}

    # 默认：全部先填静态风险警示状态，随后对有点时记录的标的整列清零再按区间精确写入
    fallback = np.asarray([is_risk_warning_name(n) for n in names], dtype=bool)
    mask = np.broadcast_to(fallback[None, :], (t_len, n_len)).copy()

    # When a tracked symbol has no reliable event for that date, False means
    # “no known exclusion”, not verified non-ST. In particular, never infer its
    # past from a legacy snapshot or today's name. Untracked symbols retain the
    # explicitly documented name-based compatibility fallback.
    covered_cols = {
        sym_to_col[s] for s in st_history["symbol"].unique().to_list() if s in sym_to_col
    }
    if not covered_cols:
        return None
    for col in covered_cols:
        mask[:, col] = False

    events = _st_sort(_st_events(st_history))
    segments = (
        (sym_to_col[sym], start_d, end_d, bool(is_st))
        for sym, start_d, end_d, is_st in events.select(
            ["symbol", "start_date", "end_date", "is_st"]
        ).iter_rows() if sym in sym_to_col
    )
    for col, start_d, end_d, is_st in segments:
        lo = int(np.searchsorted(days, np.datetime64(start_d, "D"), side="left"))
        if end_d is not None:
            hi = int(np.searchsorted(days, np.datetime64(end_d, "D"), side="right"))
        else:
            hi = t_len
        if lo < hi:
            mask[lo:hi, col] = is_st

    mask.setflags(write=False)
    return mask


def attach_pit_st_column(
    df: pl.DataFrame,
    st_history: pl.DataFrame | None,
) -> pl.DataFrame:
    """为 Polars 回测面板附加点时 ``_pit_is_st: Boolean`` 列。"""
    if df.is_empty() or st_history is None or st_history.is_empty() or "date" not in df.columns:
        return df

    fallback_expr = (
        polars_is_risk_warning_name(pl.col("name"))
        if "name" in df.columns
        else pl.lit(False)
    )
    covered_syms = st_history["symbol"].unique().to_list()
    if not covered_syms:
        return df

    dates_dtype = df.schema["date"]
    date_expr = pl.col("date").cast(pl.Date) if dates_dtype != pl.Date else pl.col("date")

    events = _st_events(st_history)
    tmp = df.with_row_index("_pit_row_idx").with_columns(date_expr.alias("_pit_date"))
    # Daily observations may accumulate for years. An exact date join avoids
    # multiplying every panel day by every observed day of the same stock.
    observed = events.filter(pl.col("source") == _OBSERVATION).select(
        "symbol", pl.col("start_date").alias("_pit_date"), pl.col("is_st").alias("_observed")
    ).group_by(["symbol", "_pit_date"]).agg(pl.col("_observed").max())
    intervals = events.filter(pl.col("source") != _OBSERVATION).select(
        "symbol", "start_date", "end_date", "is_st", "_prio"
    )
    hits = (
        tmp.select(["_pit_row_idx", "symbol", "_pit_date"])
        .join(intervals, on="symbol", how="inner")
        .filter((pl.col("_pit_date") >= pl.col("start_date")) & (
            pl.col("end_date").is_null() | (pl.col("_pit_date") <= pl.col("end_date"))
        ))
    )
    flags = _st_sort(hits).group_by("_pit_row_idx").agg(pl.col("is_st").last().alias("_pit_hit_flag"))
    return (
        tmp.join(flags, on="_pit_row_idx", how="left")
        .join(observed, on=["symbol", "_pit_date"], how="left")
        .with_columns(
            pl.when(pl.col("symbol").is_in(covered_syms))
            .then(pl.coalesce("_pit_hit_flag", "_observed", pl.lit(False)))
            .otherwise(fallback_expr)
            .alias("_pit_is_st")
        )
        .drop(["_pit_row_idx", "_pit_date", "_pit_hit_flag", "_observed"])
    )


def resolve_research_price_basis(data_dir: Path | None) -> dict[str, Any]:
    """判定当前环境推荐的正式研究复权基准。

    - 若已安装且版本满足 ``tivelo.pro.dynamic >= 0.1.0a2``，推荐 ``dynamic``。
    - 否则优雅降级推荐本地无前视锚点失真的 ``hfq``（后复权），如实告知限制。
    """
    if data_dir is None:
        return {
            "dynamic_available": False,
            "recommended_basis": "hfq",
            "reason": "未提供数据目录，推荐本地后复权 (hfq) 作为无锚点前视失真的研究基准。",
        }
    try:
        from tivelo_extensions.store import EnginePackageStore

        from app.backtest.dynamic_daily import PRO_PROVIDER, supports_ordinary_replay

        store = EnginePackageStore(data_dir)
        pin = store.resolve(PRO_PROVIDER)
        if supports_ordinary_replay(pin.version):
            return {
                "dynamic_available": True,
                "recommended_basis": "dynamic",
                "reason": f"检测到 {PRO_PROVIDER} v{pin.version}，正式研究建议启用动态复权 (dynamic)。",
            }
    except Exception:  # noqa: BLE001
        pass
    return {
        "dynamic_available": False,
        "recommended_basis": "hfq",
        "reason": "当前环境未启用 Tivelo Pro 动态复权扩展，正式研究推荐以本地后复权 (hfq) 对照静态前复权 (qfq)。",
    }


def scan_local_pit_universe(data_dir: Path) -> dict[str, Any]:
    """扫描本地 `enriched_daily` 与 `instruments.parquet`，盘点退市/停牌历史标的与当前 ST 标的。"""
    from app.tickflow.repository import enriched_dirname

    inst_path = data_dir / "instruments" / "instruments.parquet"
    daily_dir = data_dir / enriched_dirname("stock")
    if not daily_dir.exists():
        return {
            "ok": False,
            "message": f"未找到本地日线目录: {daily_dir}",
            "summary": get_pit_universe_summary(data_dir),
        }

    inst_df = pl.read_parquet(inst_path) if inst_path.is_file() else pl.DataFrame()
    inst_syms: set[str] = set(inst_df["symbol"].to_list()) if not inst_df.is_empty() and "symbol" in inst_df.columns else set()
    inst_names: dict[str, str] = {}
    inst_listing: dict[str, date | None] = {}
    if not inst_df.is_empty() and "symbol" in inst_df.columns:
        for row in inst_df.select(
            [c for c in ("symbol", "name", "listing_date") if c in inst_df.columns]
        ).iter_rows(named=True):
            sym = str(row["symbol"])
            inst_names[sym] = str(row.get("name") or "")
            ld = row.get("listing_date")
            inst_listing[sym] = ld if isinstance(ld, date) else None

    pattern = str(daily_dir / "**" / "*.parquet").replace("\\", "/")
    try:
        agg = (
            pl.scan_parquet(pattern)
            .select(["symbol", "date"])
            .group_by("symbol")
            .agg([
                pl.col("date").min().alias("first_date"),
                pl.col("date").max().alias("last_date"),
            ])
            .collect()
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("扫描本地 enriched_daily 失败: %s", exc)
        return {
            "ok": False,
            "message": f"扫描本地日线失败: {exc}",
            "summary": get_pit_universe_summary(data_dir),
        }

    if agg.is_empty():
        return {
            "ok": True,
            "message": "本地日线为空",
            "delisted_detected": 0,
            "st_detected": 0,
            "summary": get_pit_universe_summary(data_dir),
        }

    latest_date = agg["last_date"].max()
    stale_cutoff = latest_date - timedelta(days=60) if isinstance(latest_date, date) else None

    delisted_records: list[dict[str, Any]] = []
    for row in agg.iter_rows(named=True):
        sym = str(row["symbol"])
        last_d = row["last_date"]
        name = inst_names.get(sym, "")
        missing_in_inst = sym not in inst_syms
        long_inactive = stale_cutoff is not None and isinstance(last_d, date) and last_d < stale_cutoff
        if missing_in_inst or (long_inactive and is_risk_warning_name(name)):
            delisted_records.append({
                "symbol": sym,
                "name": name or sym,
                "listing_date": inst_listing.get(sym) or row["first_date"],
                "delist_date": last_d if missing_in_inst else None,
                "last_trade_date": last_d,
                "source": "local_scan",
            })

    delisted_res = save_delisted_instruments(
        data_dir, delisted_records, merge=True, default_source="local_scan"
    )

    # A currently observed name is evidence for its observation date only.
    # A stale K-line tail or an IPO date is not a timestamp for this name.
    st_records: list[dict[str, Any]] = []
    if not inst_df.is_empty() and "name" in inst_df.columns:
        observed_on = cn_today()
        existing = load_st_history(data_dir)
        observed_flags = dict(
            existing.filter((pl.col("source") == _OBSERVATION) & (pl.col("start_date") == observed_on))
            .select(["symbol", "is_st"]).iter_rows()
        )
        authoritative_today = set(existing.filter(
            (pl.col("start_date") == observed_on) & (pl.col("end_date") == observed_on)
            & (_st_priority() > 1)
        )["symbol"].to_list())
        tracked = set(existing["symbol"].to_list())
        for sym, name in inst_names.items():
            if not name.strip() or sym in authoritative_today:
                continue
            flag = is_risk_warning_name(name)
            if (flag or sym in tracked) and observed_flags.get(sym) != flag:
                st_records.append({
                    "symbol": sym, "start_date": observed_on, "end_date": observed_on,
                    "is_st": flag, "name": name, "source": _OBSERVATION,
                })
    st_res = save_st_history(
        data_dir, st_records, merge=True, default_source=_OBSERVATION
    ) if st_records else {
        "rows_total": int(load_st_history(data_dir).height),
        "symbols_covered": int(load_st_history(data_dir)["symbol"].n_unique()) if not load_st_history(data_dir).is_empty() else 0,
        "rows_written": 0,
    }

    return {
        "ok": True,
        "latest_daily_date": latest_date.isoformat() if isinstance(latest_date, date) else None,
        "total_daily_symbols": int(agg.height),
        "delisted_detected": len(delisted_records),
        "delisted_saved": delisted_res["rows_total"],
        "st_snapshot_added": st_res["rows_written"],
        "summary": get_pit_universe_summary(data_dir),
    }


def get_pit_universe_summary(data_dir: Path | None) -> dict[str, Any]:
    from app.strategy.listing_filter import local_listing_evidence

    st_df = load_st_history(data_dir)
    delisted_df = load_delisted_instruments(data_dir)
    st_rows = int(st_df.height)
    st_syms = int(st_df["symbol"].n_unique()) if not st_df.is_empty() else 0
    imported_rows = int(st_df.filter(pl.col("source").is_in(["imported", "official"])).height) if not st_df.is_empty() and "source" in st_df.columns else 0
    events = _st_events(st_df)
    intervals = events.filter(pl.col("_prio") >= 2)
    observed_rows = int(events.filter(pl.col("source") == _OBSERVATION).height)
    legacy_rows = int(st_df.filter(pl.col("source") == _LEGACY_SNAPSHOT).height) if "source" in st_df.columns else 0
    if intervals.height:
        scope, note = "partial_intervals", "有明确日期的历史区间；不代表全部股票、全部日期均有权威覆盖。"
    elif observed_rows:
        scope, note = "observed_dates_only", "仅有本地扫描当日的名称观察，不回填历史，也不证明其余日期为正常状态。"
    elif st_rows:
        scope, note = "legacy_unverified", "旧快照没有可信观察日期，不用来推断历史 ST。请导入权威历史区间。"
    else:
        scope, note = "static_fallback", "没有历史 ST 记录，按名称兼容回退；存在前视风险，不能作为正式检验。"
    delisted_rows = int(delisted_df.height)
    basis = resolve_research_price_basis(data_dir)
    return {
        **local_listing_evidence(data_dir),
        "st_mask_mode": "pit_interval" if intervals.height else "static_fallback",
        "st_evidence_scope": scope,
        "st_evidence_note": note,
        "st_interval_symbols": int(intervals["symbol"].n_unique()),
        "st_observed_rows": observed_rows,
        "st_legacy_unverified_rows": legacy_rows,
        "st_history_rows": st_rows,
        "st_history_symbols": st_syms,
        "st_imported_rows": imported_rows,
        "delisted_count": delisted_rows,
        "dynamic_available": basis["dynamic_available"],
        "recommended_research_basis": basis["recommended_basis"],
        "basis_reason": basis["reason"],
    }
