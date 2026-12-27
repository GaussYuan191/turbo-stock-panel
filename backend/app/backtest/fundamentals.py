"""财务因子: 基于本地财务快照的点时 (point-in-time) 无未来函数接入。

数据契约:
- 输入为 data/financials/metrics/part.parquet, 以及可选的 income / balance_sheet /
  cash_flow 三张表 (同目录下 part.parquet), 每行一份报告期指标;
- ``announce_date`` 是公告日。因子只在 **严格晚于公告日的交易日** 才有值
  (公告多在盘后发布, 保守取 T+1 生效), 此前保持 null;
- 财报历史按 (symbol, period_end) 累积 (见 services/financial_sync.py),
  同一期以最新公告为准; 同一公告日包含同期比较期时按最新 ``period_end`` 取值;
- 无财务数据的标的/日期一律为 null, 绝不填 0 (填 0 会污染截面排名,
  例如资产负债率 0 会被当成最优杠杆)。下游 IC/分层/评分对 null 自动剔除。

性能:
- 财务快照按 (data_dir, 4 文件 mtime) 缓存, 避免多策略扫描/回测重复重建 TTM;
- join_asof 按 symbol 分组回填, 对百万行面板的代价是毫秒级;
- 矩阵路径每个因子只物化一张 float32 TxN 矩阵, 且仅在策略/挖掘请求时构建。
"""
from __future__ import annotations

import logging
import math
import threading
from datetime import date, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any

import numpy as np
import polars as pl

logger = logging.getLogger(__name__)

# 财务因子名 -> 源列与计算模式:
# - raw: 直接使用快照列 (公告日次日生效, 前向填充)
# - price_div_col: raw_close / col (要求 col > 0, 用于 pb_latest)
# - mcap_div_nonzero: market_cap / col (保留正负号, 要求 market_cap > 0 且 col != 0)
# - mcap_div_positive: market_cap / col (要求 market_cap > 0 且 col > 0)
# - div_mcap: col / market_cap (要求 market_cap > 0)
# - growth_242d: (col_t - col_{t-242}) / abs(col_{t-242}) * 100
FUNDAMENTAL_FACTORS: dict[str, dict[str, Any]] = {
    "pb_latest": {"column": "bps", "price_ratio": True, "mode": "price_div_col"},
    "roe_latest": {"column": "roe", "price_ratio": False, "mode": "raw"},
    "gross_margin_latest": {"column": "gross_margin", "price_ratio": False, "mode": "raw"},
    "net_margin_latest": {"column": "net_margin", "price_ratio": False, "mode": "raw"},
    "revenue_yoy_latest": {"column": "revenue_yoy", "price_ratio": False, "mode": "raw"},
    "net_income_yoy_latest": {"column": "net_income_yoy", "price_ratio": False, "mode": "raw"},
    "debt_ratio_latest": {"column": "debt_to_asset_ratio", "price_ratio": False, "mode": "raw"},
    # --- 扩充: 三表 PIT TTM 估值、质量与成长 ---
    "pe_ttm": {"column": "profit_ttm", "price_ratio": False, "mode": "mcap_div_nonzero"},
    "ep_ttm": {"column": "profit_ttm", "price_ratio": False, "mode": "div_mcap"},
    "ps_ttm": {"column": "revenue_ttm", "price_ratio": False, "mode": "mcap_div_positive"},
    "pcf_ttm": {"column": "ocf_ttm", "price_ratio": False, "mode": "mcap_div_nonzero"},
    "cash_yield_ttm": {"column": "ocf_ttm", "price_ratio": False, "mode": "div_mcap"},
    "ocf_margin_ttm": {"column": "ocf_margin_ttm", "price_ratio": False, "mode": "raw"},
    "roa_ttm": {"column": "roa_ttm", "price_ratio": False, "mode": "raw"},
    "ocf_assets_ttm": {"column": "ocf_assets_ttm", "price_ratio": False, "mode": "raw"},
    "q_sales_yoy": {"column": "q_sales_yoy", "price_ratio": False, "mode": "raw"},
    "q_profit_yoy": {"column": "q_profit_yoy", "price_ratio": False, "mode": "raw"},
    "sales_growth_242d": {"column": "revenue_ttm", "price_ratio": False, "mode": "growth_242d"},
    "profit_growth_242d": {"column": "profit_ttm", "price_ratio": False, "mode": "growth_242d"},
    "ocf_growth_242d": {"column": "ocf_ttm", "price_ratio": False, "mode": "growth_242d"},
    # --- 扩充: 已实施现金分红 PIT 股息率与连续分红年数 ---
    "dividend_yield_ttm": {"column": "dps_ttm", "price_ratio": True, "mode": "col_div_price_pct"},
    "dividend_years_3y": {"column": "div_years_3y", "price_ratio": False, "mode": "raw"},
}

FUNDAMENTAL_FACTOR_NAMES = frozenset(FUNDAMENTAL_FACTORS)
MARKET_CAP_FUNDAMENTAL_FACTORS = frozenset({
    name for name, spec in FUNDAMENTAL_FACTORS.items()
    if spec["mode"] in {"mcap_div_nonzero", "mcap_div_positive", "div_mcap"}
})
GROWTH_242D_FUNDAMENTAL_FACTORS = frozenset({
    name for name, spec in FUNDAMENTAL_FACTORS.items()
    if spec["mode"] == "growth_242d"
})

FUNDAMENTAL_TABLE_LABELS: dict[str, str] = {
    "metrics": "核心指标",
    "income": "利润表",
    "balance_sheet": "资产负债表",
    "cash_flow": "现金流量表",
    "dividends": "分红数据",
}

_FACTOR_REQUIRED_TABLES: dict[str, tuple[str, ...]] = {
    "pb_latest": ("metrics",),
    "roe_latest": ("metrics",),
    "gross_margin_latest": ("metrics",),
    "net_margin_latest": ("metrics",),
    "revenue_yoy_latest": ("metrics",),
    "net_income_yoy_latest": ("metrics",),
    "debt_ratio_latest": ("metrics",),
    "pe_ttm": ("income",),
    "ep_ttm": ("income",),
    "ps_ttm": ("income",),
    "q_sales_yoy": ("income",),
    "q_profit_yoy": ("income",),
    "sales_growth_242d": ("income",),
    "profit_growth_242d": ("income",),
    "pcf_ttm": ("cash_flow",),
    "cash_yield_ttm": ("cash_flow",),
    "ocf_margin_ttm": ("cash_flow",),
    "ocf_growth_242d": ("cash_flow",),
    "roa_ttm": ("income", "balance_sheet"),
    "ocf_assets_ttm": ("cash_flow", "balance_sheet"),
    "dividend_yield_ttm": ("dividends",),
    "dividend_years_3y": ("dividends",),
}


def missing_fundamental_datasets(data_dir: Path, required_factors: Any) -> list[str]:
    """返回策略所需但本地尚未落盘的财务/分红表名列表 (fail-closed)."""
    needed_tables: set[str] = set()
    for name in required_factors or ():
        for tbl in _FACTOR_REQUIRED_TABLES.get(str(name), ()):
            needed_tables.add(tbl)
    missing: list[str] = []
    for tbl in sorted(needed_tables):
        path = data_dir / "financials" / tbl / "part.parquet"
        try:
            if not path.is_file() or path.stat().st_size <= 0:
                missing.append(tbl)
        except OSError:
            missing.append(tbl)
    return missing


def format_missing_fundamental_error(missing_tables: list[str]) -> str:
    labels = "、".join(FUNDAMENTAL_TABLE_LABELS.get(t, t) for t in missing_tables)
    return f"缺少财务/分红数据（{labels}），请先前往「财务概况」页同步后再回测"

_METRICS_COLUMNS = (
    "bps",
    "roe",
    "gross_margin",
    "net_margin",
    "revenue_yoy",
    "net_income_yoy",
    "debt_to_asset_ratio",
)
_DERIVED_COLUMNS = (
    "revenue_ttm",
    "profit_ttm",
    "ocf_ttm",
    "ocf_margin_ttm",
    "roa_ttm",
    "ocf_assets_ttm",
    "q_sales_yoy",
    "q_profit_yoy",
)
_GROWTH_LOOKBACK_BARS = 242
_DIVIDEND_COLUMNS = ("dps_ttm", "div_years_3y")
_DIVIDEND_STALE_DAYS = 450

_CACHE_LOCK = threading.RLock()
_SNAPSHOT_CACHE: dict[tuple[str, tuple[tuple[int, int] | None, ...]], pl.DataFrame | None] = {}


def _file_sig(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _period_key(text: str | None) -> tuple[int, int] | None:
    if not text or len(text) < 7:
        return None
    try:
        year = int(text[:4])
        month = int(text[5:7])
    except ValueError:
        return None
    if month in (3, 6, 9, 12):
        return (year, month // 3)
    return None


def _finite(val: Any) -> float | None:
    if val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _compute_ttm(ytd_map: dict[tuple[int, int], float], period: tuple[int, int]) -> float | None:
    year, quarter = period
    cur = ytd_map.get((year, quarter))
    if cur is None:
        return None
    if quarter == 4:
        return cur
    prev_fy = ytd_map.get((year - 1, 4))
    prev_q = ytd_map.get((year - 1, quarter))
    if prev_fy is None or prev_q is None:
        return None
    return cur + prev_fy - prev_q


def _compute_single_q(ytd_map: dict[tuple[int, int], float], period: tuple[int, int]) -> float | None:
    year, quarter = period
    cur = ytd_map.get((year, quarter))
    if cur is None:
        return None
    if quarter == 1:
        return cur
    prev = ytd_map.get((year, quarter - 1))
    if prev is None:
        return None
    return cur - prev


def _compute_q_yoy(ytd_map: dict[tuple[int, int], float], period: tuple[int, int]) -> float | None:
    year, quarter = period
    cur_q = _compute_single_q(ytd_map, (year, quarter))
    prev_q = _compute_single_q(ytd_map, (year - 1, quarter))
    if cur_q is None or prev_q is None or prev_q == 0.0:
        return None
    return (cur_q - prev_q) / abs(prev_q) * 100.0


def _read_statement(
    path: Path,
    columns: tuple[str, ...],
) -> dict[str, dict[str, list[tuple[tuple[int, int], dict[str, float | None]]]]]:
    """Read a financial statement into symbol -> announce_date -> [(period_key, values)]."""
    if not path.exists():
        return {}
    needed = {"symbol", "period_end", "announce_date", *columns}
    try:
        frame = pl.read_parquet(path, glob=False)
    except (OSError, pl.exceptions.PolarsError) as exc:
        logger.warning("读取财务报表 %s 失败: %s", path.name, exc)
        return {}
    if not needed.issubset(frame.columns):
        logger.warning("财务报表 %s 缺少列: %s", path.name, sorted(needed - set(frame.columns)))
        return {}
    sub = (
        frame.select(sorted(needed))
        .filter(
            pl.col("symbol").is_not_null()
            & pl.col("period_end").is_not_null()
            & pl.col("announce_date").is_not_null()
        )
        .with_columns([
            pl.col("period_end").cast(pl.Utf8).str.slice(0, 10).alias("_p"),
            pl.col("announce_date").cast(pl.Utf8).str.slice(0, 10).alias("_a"),
        ])
        .sort(["symbol", "_a", "_p"])
    )
    if sub.is_empty():
        return {}
    out: dict[str, dict[str, list[tuple[tuple[int, int], dict[str, float | None]]]]] = {}
    symbols = sub["symbol"].to_list()
    periods = sub["_p"].to_list()
    announces = sub["_a"].to_list()
    col_lists = {col: sub[col].to_list() for col in columns}
    for i, sym in enumerate(symbols):
        pk = _period_key(periods[i])
        ann = announces[i]
        if pk is None or not ann:
            continue
        vals = {col: _finite(col_lists[col][i]) for col in columns}
        out.setdefault(sym, {}).setdefault(ann, []).append((pk, vals))
    return out


def _build_derived_table(data_dir: Path) -> pl.DataFrame | None:
    """Reconstruct strict PIT TTM, single-quarter YoY, and balance-sheet ratios."""
    inc_path = data_dir / "financials" / "income" / "part.parquet"
    bs_path = data_dir / "financials" / "balance_sheet" / "part.parquet"
    cf_path = data_dir / "financials" / "cash_flow" / "part.parquet"
    if not (inc_path.exists() or bs_path.exists() or cf_path.exists()):
        return None

    inc_map = _read_statement(inc_path, ("revenue", "net_income_attributable"))
    bs_cols: tuple[str, ...] = ("total_assets",)
    if bs_path.exists():
        try:
            bs_schema = pl.scan_parquet(bs_path, glob=False).collect_schema().names()
            if "total_liabilities" in bs_schema:
                bs_cols = ("total_assets", "total_liabilities")
        except (OSError, pl.exceptions.PolarsError):
            pass
    bs_map = _read_statement(bs_path, bs_cols)
    cf_map = _read_statement(cf_path, ("net_operating_cash_flow",))

    symbols = sorted(set(inc_map) | set(bs_map) | set(cf_map))
    if not symbols:
        return None

    helper_cols = ("_debt_ratio_bs", "_net_margin_inc")
    out_rows: dict[str, list[Any]] = {
        "symbol": [],
        "announce_date": [],
        **{col: [] for col in (*_DERIVED_COLUMNS, *helper_cols)},
    }
    for sym in symbols:
        s_inc = inc_map.get(sym, {})
        s_bs = bs_map.get(sym, {})
        s_cf = cf_map.get(sym, {})
        ann_dates = sorted(set(s_inc) | set(s_bs) | set(s_cf))

        rev_ytd: dict[tuple[int, int], float] = {}
        ni_ytd: dict[tuple[int, int], float] = {}
        ocf_ytd: dict[tuple[int, int], float] = {}
        latest_inc_p: tuple[int, int] | None = None
        latest_cf_p: tuple[int, int] | None = None
        latest_bs_p: tuple[int, int] | None = None
        latest_assets: float | None = None
        latest_liab: float | None = None

        for ann in ann_dates:
            for pk, vals in s_inc.get(ann, ()):
                r = vals["revenue"]
                n = vals["net_income_attributable"]
                if r is not None:
                    rev_ytd[pk] = r
                if n is not None:
                    ni_ytd[pk] = n
                if latest_inc_p is None or pk >= latest_inc_p:
                    latest_inc_p = pk
            for pk, vals in s_cf.get(ann, ()):
                c = vals["net_operating_cash_flow"]
                if c is not None:
                    ocf_ytd[pk] = c
                if latest_cf_p is None or pk >= latest_cf_p:
                    latest_cf_p = pk
            for pk, vals in s_bs.get(ann, ()):
                a = vals["total_assets"]
                liab = vals.get("total_liabilities")
                if latest_bs_p is None or pk >= latest_bs_p:
                    latest_bs_p = pk
                    latest_assets = a
                    latest_liab = liab

            rev_ttm = _compute_ttm(rev_ytd, latest_inc_p) if latest_inc_p is not None else None
            prof_ttm = _compute_ttm(ni_ytd, latest_inc_p) if latest_inc_p is not None else None
            ocf_ttm = _compute_ttm(ocf_ytd, latest_cf_p) if latest_cf_p is not None else None
            q_sales = _compute_q_yoy(rev_ytd, latest_inc_p) if latest_inc_p is not None else None
            q_profit = _compute_q_yoy(ni_ytd, latest_inc_p) if latest_inc_p is not None else None

            ocf_margin = (
                ocf_ttm / rev_ttm
                if ocf_ttm is not None and rev_ttm is not None and rev_ttm > 0.0
                else None
            )
            roa = (
                prof_ttm / latest_assets
                if prof_ttm is not None and latest_assets is not None and latest_assets > 0.0
                else None
            )
            ocf_assets = (
                ocf_ttm / latest_assets
                if ocf_ttm is not None and latest_assets is not None and latest_assets > 0.0
                else None
            )
            debt_ratio_bs = (
                latest_liab / latest_assets * 100.0
                if (
                    latest_assets is not None
                    and latest_assets > 0.0
                    and latest_liab is not None
                    and latest_liab >= 0.0
                )
                else None
            )
            inc_rev = rev_ytd.get(latest_inc_p) if latest_inc_p is not None else None
            inc_ni = ni_ytd.get(latest_inc_p) if latest_inc_p is not None else None
            net_margin_inc = (
                inc_ni / inc_rev * 100.0
                if (inc_rev is not None and inc_rev > 0.0 and inc_ni is not None)
                else None
            )

            out_rows["symbol"].append(sym)
            out_rows["announce_date"].append(ann)
            out_rows["revenue_ttm"].append(rev_ttm)
            out_rows["profit_ttm"].append(prof_ttm)
            out_rows["ocf_ttm"].append(ocf_ttm)
            out_rows["ocf_margin_ttm"].append(ocf_margin)
            out_rows["roa_ttm"].append(roa)
            out_rows["ocf_assets_ttm"].append(ocf_assets)
            out_rows["q_sales_yoy"].append(q_sales)
            out_rows["q_profit_yoy"].append(q_profit)
            out_rows["_debt_ratio_bs"].append(debt_ratio_bs)
            out_rows["_net_margin_inc"].append(net_margin_inc)

    if not out_rows["symbol"]:
        return None
    schema: dict[str, Any] = {"symbol": pl.Utf8, "announce_date": pl.Utf8}
    for col in (*_DERIVED_COLUMNS, *helper_cols):
        schema[col] = pl.Float64
    return (
        pl.DataFrame(out_rows, schema=schema)
        .with_columns(pl.col("announce_date").str.to_date().alias("_announce"))
        .sort(["symbol", "_announce"])
    )


def _shift_quarter(period: tuple[int, int], delta_q: int) -> tuple[int, int]:
    year, quarter = period
    total = year * 4 + (quarter - 1) + delta_q
    return (total // 4, (total % 4) + 1)


def _build_dividend_table(data_dir: Path) -> pl.DataFrame | None:
    """Reconstruct strict PIT trailing 4-quarter cash DPS and 3-year payout count.

    Uses implemented dividends with ex-dividend date as ``announce_date`` (effective T+1).
    Emits a staleness reset row (0.0) after 450 days without a dividend so cutters expire cleanly.
    """
    div_path = data_dir / "financials" / "dividends" / "part.parquet"
    if not div_path.exists():
        return None
    needed = {"symbol", "period_end", "announce_date", "cash_div_per_share"}
    try:
        frame = pl.read_parquet(div_path, glob=False)
    except (OSError, pl.exceptions.PolarsError) as exc:
        logger.warning("读取分红表 %s 失败: %s", div_path.name, exc)
        return None
    if frame.is_empty() or not needed.issubset(frame.columns):
        return None

    sub = (
        frame.select(sorted(needed))
        .filter(
            pl.col("symbol").is_not_null()
            & pl.col("period_end").is_not_null()
            & pl.col("announce_date").is_not_null()
            & pl.col("cash_div_per_share").is_not_null()
        )
        .with_columns([
            pl.col("period_end").cast(pl.Utf8).str.slice(0, 10).alias("_p"),
            pl.col("announce_date").cast(pl.Utf8).str.slice(0, 10).alias("_a"),
            pl.col("cash_div_per_share").cast(pl.Float64, strict=False).alias("_dps"),
        ])
        .filter(pl.col("_dps").is_finite() & (pl.col("_dps") > 0.0))
        .sort(["symbol", "_a", "_p"])
    )
    if sub.is_empty():
        return None

    by_sym: dict[str, dict[str, list[tuple[tuple[int, int], float]]]] = {}
    for sym, p_str, a_str, dps in zip(
        sub["symbol"].to_list(),
        sub["_p"].to_list(),
        sub["_a"].to_list(),
        sub["_dps"].to_list(),
        strict=True,
    ):
        pk = _period_key(p_str)
        if pk is None or not a_str or len(a_str) < 10:
            continue
        by_sym.setdefault(sym, {}).setdefault(a_str, []).append((pk, float(dps)))

    out_rows: dict[str, list[Any]] = {
        "symbol": [],
        "announce_date": [],
        "dps_ttm": [],
        "div_years_3y": [],
    }
    stale_delta = timedelta(days=_DIVIDEND_STALE_DAYS)

    for sym in sorted(by_sym):
        events_by_ann = by_sym[sym]
        ann_dates = sorted(events_by_ann)
        dps_by_period: dict[tuple[int, int], float] = {}
        paid_years: set[int] = set()
        latest_period: tuple[int, int] | None = None
        prev_ann_dt: date | None = None

        for ann in ann_dates:
            try:
                cur_ann_dt = date.fromisoformat(ann)
            except ValueError:
                continue
            if prev_ann_dt is not None and (cur_ann_dt - prev_ann_dt).days > _DIVIDEND_STALE_DAYS:
                reset_str = (prev_ann_dt + stale_delta).isoformat()
                out_rows["symbol"].append(sym)
                out_rows["announce_date"].append(reset_str)
                out_rows["dps_ttm"].append(0.0)
                out_rows["div_years_3y"].append(0.0)
            for pk, dps in events_by_ann[ann]:
                dps_by_period[pk] = dps_by_period.get(pk, 0.0) + dps
                paid_years.add(pk[0])
                if latest_period is None or pk >= latest_period:
                    latest_period = pk
            assert latest_period is not None
            win_start = _shift_quarter(latest_period, -3)
            dps_ttm = sum(v for pk, v in dps_by_period.items() if win_start <= pk <= latest_period)
            ly = latest_period[0]
            div_years = float(sum(1 for y in (ly, ly - 1, ly - 2) if y in paid_years))
            out_rows["symbol"].append(sym)
            out_rows["announce_date"].append(ann)
            out_rows["dps_ttm"].append(dps_ttm)
            out_rows["div_years_3y"].append(div_years)
            prev_ann_dt = cur_ann_dt

        if prev_ann_dt is not None:
            reset_str = (prev_ann_dt + stale_delta).isoformat()
            out_rows["symbol"].append(sym)
            out_rows["announce_date"].append(reset_str)
            out_rows["dps_ttm"].append(0.0)
            out_rows["div_years_3y"].append(0.0)

    if not out_rows["symbol"]:
        return None
    return (
        pl.DataFrame(
            out_rows,
            schema={
                "symbol": pl.Utf8,
                "announce_date": pl.Utf8,
                "dps_ttm": pl.Float64,
                "div_years_3y": pl.Float64,
            },
        )
        .with_columns(pl.col("announce_date").str.to_date().alias("_announce"))
        .sort(["symbol", "_announce"])
    )


def _fill_fundamental_segments_fallback(
    sym_idx: np.ndarray,
    start_pos: np.ndarray,
    end_pos: np.ndarray,
    vals_2d: np.ndarray,
    out_k_t_n: np.ndarray,
) -> None:
    n_cols = vals_2d.shape[1]
    for r in range(sym_idx.shape[0]):
        s = int(start_pos[r])
        e = int(end_pos[r])
        if e <= s:
            continue
        si = int(sym_idx[r])
        for k in range(n_cols):
            out_k_t_n[k, s:e, si] = vals_2d[r, k]


try:
    from numba import njit as _numba_njit
except ImportError:  # pragma: no cover — macOS Intel 等无 numba 平台回退纯 NumPy
    _fill_fundamental_segments = _fill_fundamental_segments_fallback
else:
    @_numba_njit(cache=True)
    def _fill_fundamental_segments(
        sym_idx: np.ndarray,
        start_pos: np.ndarray,
        end_pos: np.ndarray,
        vals_2d: np.ndarray,
        out_k_t_n: np.ndarray,
    ) -> None:
        n_cols = vals_2d.shape[1]
        for r in range(sym_idx.shape[0]):
            s = start_pos[r]
            e = end_pos[r]
            if e <= s:
                continue
            si = sym_idx[r]
            for k in range(n_cols):
                v = vals_2d[r, k]
                for t in range(s, e):
                    out_k_t_n[k, t, si] = v


def _snapshot_ipc_path(data_dir: Path, sig: tuple) -> Path:
    import hashlib
    import json

    fp = hashlib.sha256(json.dumps(sig, default=str).encode("utf-8")).hexdigest()[:16]
    cache_dir = data_dir / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / f"fundamentals_snapshot_v2_{fp}.ipc"


def _write_snapshot_ipc(data_dir: Path, path: Path, snapshot: pl.DataFrame) -> None:
    import os

    tmp = path.with_name(f"{path.name}.tmp")
    try:
        snapshot.write_ipc(tmp, compression="uncompressed")
        os.replace(tmp, path)
        for old in path.parent.glob("fundamentals_snapshot_v*.ipc"):
            if old != path:
                old.unlink(missing_ok=True)
    except OSError as exc:
        logger.debug("写入财务快照 IPC 缓存失败: %s", exc)
        tmp.unlink(missing_ok=True)


def load_fundamental_snapshot(data_dir: Path | None) -> pl.DataFrame | None:
    """读取财务指标快照并按公告日点时合并三表 TTM/单季同比; 文件缺失返回 None。

    返回列: symbol, announce_date (Utf8), _announce (Date), 7 项 metrics 列,
    以及 (若三表存在) 8 项 TTM/单季同比/质量派生列。
    同一 (symbol, _announce) 按最新 period_end 去重保留最后一条, 防止比较期覆盖当期。
    """
    if data_dir is None:
        return None
    metrics_path = data_dir / "financials" / "metrics" / "part.parquet"
    if not metrics_path.exists():
        return None
    sig = (
        _file_sig(metrics_path),
        _file_sig(data_dir / "financials" / "income" / "part.parquet"),
        _file_sig(data_dir / "financials" / "balance_sheet" / "part.parquet"),
        _file_sig(data_dir / "financials" / "cash_flow" / "part.parquet"),
        _file_sig(data_dir / "financials" / "dividends" / "part.parquet"),
    )
    cache_key = (str(data_dir), sig)
    with _CACHE_LOCK:
        if cache_key in _SNAPSHOT_CACHE:
            return _SNAPSHOT_CACHE[cache_key]

    ipc_path = _snapshot_ipc_path(data_dir, sig)
    if ipc_path.is_file():
        try:
            snapshot = pl.read_ipc(ipc_path)
            with _CACHE_LOCK:
                _SNAPSHOT_CACHE.clear()
                _SNAPSHOT_CACHE[cache_key] = snapshot
            return snapshot
        except (OSError, pl.exceptions.PolarsError) as exc:
            logger.debug("读取财务快照 IPC 缓存失败，重建: %s", exc)

    try:
        frame = pl.read_parquet(metrics_path, glob=False)
    except (OSError, pl.exceptions.PolarsError) as exc:
        logger.warning("读取财务指标快照失败: %s", exc)
        return None
    required_keys = {"symbol", "announce_date"}
    if not required_keys.issubset(frame.columns):
        logger.warning("财务指标快照缺少必要列: %s", sorted(required_keys - set(frame.columns)))
        return None

    missing_metrics = [col for col in _METRICS_COLUMNS if col not in frame.columns]
    if missing_metrics:
        # 降级源 (如 RPT_LICO_FN_CPD) 可能缺部分指标列：缺失列严格补 null (绝不填 0)，
        # 避免因缺个别非必需列而整份丢弃全部 6 张财务/分红表。
        logger.info("财务指标快照缺少部分指标列 (将保持 null 并尝试从三表推导): %s", missing_metrics)
        frame = frame.with_columns([pl.lit(None, dtype=pl.Float64).alias(col) for col in missing_metrics])

    needed = required_keys | set(_METRICS_COLUMNS)
    has_period = "period_end" in frame.columns
    select_cols = sorted(needed | ({"period_end"} if has_period else set()))
    sort_cols = ["symbol", "_announce", "_period"] if has_period else ["symbol", "_announce"]
    snapshot = (
        frame.select(select_cols)
        .filter(
            pl.col("symbol").is_not_null()
            & pl.col("announce_date").is_not_null()
        )
        .with_columns([
            pl.col("announce_date").cast(pl.Utf8).str.slice(0, 10).alias("announce_date"),
            pl.col("announce_date").cast(pl.Utf8).str.slice(0, 10).str.to_date().alias("_announce"),
            *(
                [pl.col("period_end").cast(pl.Utf8).str.slice(0, 10).alias("_period")]
                if has_period
                else []
            ),
        ])
        .sort(sort_cols)
        .unique(subset=["symbol", "_announce"], keep="last", maintain_order=True)
    )
    if has_period:
        snapshot = snapshot.drop(["period_end", "_period"], strict=False)
    if snapshot.is_empty():
        with _CACHE_LOCK:
            _SNAPSHOT_CACHE.clear()
            _SNAPSHOT_CACHE[cache_key] = None
        return None

    derived = _build_derived_table(data_dir)
    if derived is not None and not derived.is_empty():
        # 全外连接时间轴: 以 (symbol, _announce) 并集前向填充 metrics 与 derived,
        # 保证仅三表有更新或仅 metrics 有更新的公告日都不丢失。
        timeline = (
            pl.concat([
                snapshot.select(["symbol", "_announce"]),
                derived.select(["symbol", "_announce"]),
            ])
            .unique()
            .sort(["symbol", "_announce"])
        )
        merged = (
            timeline
            .join_asof(
                snapshot.drop("announce_date"),
                on="_announce",
                by="symbol",
                strategy="backward",
                check_sortedness=False,
            )
            .join_asof(
                derived.drop("announce_date"),
                on="_announce",
                by="symbol",
                strategy="backward",
                check_sortedness=False,
            )
            .with_columns(pl.col("_announce").cast(pl.Utf8).alias("announce_date"))
            .sort(["symbol", "_announce"])
        )
        coalesce_exprs = []
        if "_debt_ratio_bs" in merged.columns:
            coalesce_exprs.append(
                pl.coalesce(pl.col("debt_to_asset_ratio"), pl.col("_debt_ratio_bs")).alias("debt_to_asset_ratio")
            )
        if "_net_margin_inc" in merged.columns:
            coalesce_exprs.append(
                pl.coalesce(pl.col("net_margin"), pl.col("_net_margin_inc")).alias("net_margin")
            )
        if coalesce_exprs:
            merged = merged.with_columns(coalesce_exprs).drop(["_debt_ratio_bs", "_net_margin_inc"], strict=False)
        snapshot = merged

    dividends = _build_dividend_table(data_dir)
    if dividends is not None and not dividends.is_empty():
        timeline = (
            pl.concat([
                snapshot.select(["symbol", "_announce"]),
                dividends.select(["symbol", "_announce"]),
            ])
            .unique()
            .sort(["symbol", "_announce"])
        )
        merged = (
            timeline
            .join_asof(
                snapshot.drop("announce_date"),
                on="_announce",
                by="symbol",
                strategy="backward",
                check_sortedness=False,
            )
            .join_asof(
                dividends.drop("announce_date"),
                on="_announce",
                by="symbol",
                strategy="backward",
                check_sortedness=False,
            )
            .with_columns(pl.col("_announce").cast(pl.Utf8).alias("announce_date"))
            .sort(["symbol", "_announce"])
        )
        snapshot = merged

    _write_snapshot_ipc(data_dir, ipc_path, snapshot)
    with _CACHE_LOCK:
        _SNAPSHOT_CACHE.clear()
        _SNAPSHOT_CACHE[cache_key] = snapshot
    return snapshot


def _available_snapshot_columns(snapshot: pl.DataFrame | None, names: list[str]) -> list[str]:
    if snapshot is None:
        return []
    return sorted({
        FUNDAMENTAL_FACTORS[name]["column"]
        for name in names
        if FUNDAMENTAL_FACTORS[name]["column"] in snapshot.columns
    })


def attach_fundamental_factors(
    panel: pl.DataFrame,
    snapshot: pl.DataFrame | None,
    names: Any,
) -> pl.DataFrame:
    """把财务因子列按公告日门控地并入日频面板。

    - snapshot 为 None 或缺对应源列: 产出全 null 列, 绝不填 0;
    - 面板必须已按 (symbol, date) 排序 (存储与挖掘路径均满足)。
    """
    requested = [str(name) for name in names if str(name) in FUNDAMENTAL_FACTOR_NAMES]
    missing_columns = [name for name in requested if name not in panel.columns]
    if not missing_columns:
        return panel

    columns = _available_snapshot_columns(snapshot, missing_columns)
    if snapshot is None or not columns:
        return panel.with_columns([
            pl.lit(None, dtype=pl.Float64).alias(name)
            for name in missing_columns
        ])

    # asof 键取生效日 (公告日次日) 而非公告日: 直接用公告日回看会在换报告期的
    # 公告当日取到「尚未生效」的新一期并被门控置 null, 打断上一期的前向填充,
    # 与矩阵路径 (searchsorted side="right") 不一致。
    right = (
        snapshot.select(["symbol", "_announce", *columns])
        .with_columns(pl.col("_announce").dt.offset_by("1d").alias("_effective"))
        .sort(["symbol", "_effective"])
    )
    temp_cols = [col for col in columns if col not in panel.columns and col not in missing_columns]
    joined = panel.join_asof(
        right,
        left_on="date",
        right_on="_effective",
        by="symbol",
        strategy="backward",
        check_sortedness=False,  # 双侧均已按 (symbol, key) 排序, 免除逐组检查开销
    )
    announced = pl.col("_announce").is_not_null() & (pl.col("date") > pl.col("_announce"))
    quote = pl.col("raw_close" if "raw_close" in panel.columns else "close")
    has_shares = "total_shares" in joined.columns
    mcap = (quote * pl.col("total_shares")) if has_shares else None

    expressions: list[pl.Expr] = []
    for name in missing_columns:
        spec = FUNDAMENTAL_FACTORS[name]
        col_name = spec["column"]
        mode = spec["mode"]
        if col_name not in joined.columns:
            expressions.append(pl.lit(None, dtype=pl.Float64).alias(name))
            continue
        source = pl.col(col_name)
        if mode == "price_div_col":
            value = pl.when(source > 0).then(quote / source).otherwise(None)
            expressions.append(pl.when(announced).then(value).otherwise(None).alias(name))
        elif mode == "col_div_price_pct":
            value = pl.when((quote > 0) & source.is_not_null() & (source >= 0)).then(source / quote * 100.0).otherwise(None)
            expressions.append(pl.when(announced).then(value).otherwise(None).alias(name))
        elif mode == "mcap_div_nonzero":
            if mcap is None:
                expressions.append(pl.lit(None, dtype=pl.Float64).alias(name))
            else:
                value = pl.when((mcap > 0) & source.is_not_null() & (source != 0)).then(mcap / source).otherwise(None)
                expressions.append(pl.when(announced).then(value).otherwise(None).alias(name))
        elif mode == "mcap_div_positive":
            if mcap is None:
                expressions.append(pl.lit(None, dtype=pl.Float64).alias(name))
            else:
                value = pl.when((mcap > 0) & (source > 0)).then(mcap / source).otherwise(None)
                expressions.append(pl.when(announced).then(value).otherwise(None).alias(name))
        elif mode == "div_mcap":
            if mcap is None:
                expressions.append(pl.lit(None, dtype=pl.Float64).alias(name))
            else:
                value = pl.when((mcap > 0) & source.is_not_null()).then(source / mcap).otherwise(None)
                expressions.append(pl.when(announced).then(value).otherwise(None).alias(name))
        elif mode == "growth_242d":
            gated = pl.when(announced).then(source).otherwise(None)
            prev = gated.shift(_GROWTH_LOOKBACK_BARS).over("symbol")
            value = (
                pl.when(gated.is_not_null() & prev.is_not_null() & (prev != 0))
                .then((gated - prev) / prev.abs() * 100.0)
                .otherwise(None)
            )
            expressions.append(value.alias(name))
        else:
            expressions.append(pl.when(announced).then(source).otherwise(None).alias(name))

    result = joined.with_columns(expressions)
    drop_cols = ["_effective", "_announce", *temp_cols]
    existing_drop = [c for c in drop_cols if c in result.columns and c not in panel.columns]
    return result.drop(existing_drop, strict=False)


def _broadcast_shares(shares: np.ndarray | None, shape: tuple[int, int]) -> np.ndarray | None:
    if shares is None:
        return None
    if shares.ndim == 1 and shares.shape[0] == shape[1]:
        return np.broadcast_to(shares.reshape(1, -1), shape)
    if shares.shape == shape:
        return shares
    return None


def build_fundamental_matrices(
    market: Any,
    snapshot: pl.DataFrame | None,
    names: Any,
) -> dict[str, np.ndarray]:
    """为 MarketDataMatrix 构建财务因子 TxN float32 字段。

    与 attach_fundamental_factors 同一口径: 公告日次一交易日起前向填充,
    无数据为 NaN。PB/PE/EP/PS/PCF/现金收益率使用原始收盘价 (fallback close)。
    """
    requested = [str(name) for name in names if str(name) in FUNDAMENTAL_FACTOR_NAMES]
    if not requested:
        return {}

    shape = market.shape
    result: dict[str, np.ndarray] = {}
    columns = _available_snapshot_columns(snapshot, requested)
    if snapshot is None or not columns:
        for name in requested:
            result[name] = np.full(shape, np.nan, dtype=np.float32)
        return result

    asset_index = {symbol: index for index, symbol in enumerate(market.symbols)}
    labels = market.timestamp_labels
    label_dates = np.array([label[:10] for label in labels], dtype="datetime64[D]")

    s_sub = snapshot.filter(pl.col("symbol").is_in(list(asset_index)))
    raw_columns: dict[str, np.ndarray]
    if s_sub.is_empty() or shape[0] == 0 or shape[1] == 0:
        raw_columns = {
            col: np.full(shape, np.nan, dtype=np.float32)
            for col in columns
        }
    else:
        s_sub = s_sub.with_columns([
            pl.col("announce_date").cast(pl.Utf8).str.slice(0, 10).str.to_date(strict=False).alias("_ann_dt"),
            pl.arange(0, s_sub.height, eager=False).alias("_orig_ord"),
        ]).filter(pl.col("_ann_dt").is_not_null())
        if s_sub.is_empty():
            raw_columns = {
                col: np.full(shape, np.nan, dtype=np.float32)
                for col in columns
            }
        else:
            # 稳定排序按 (symbol, announce_date, 原始行序) 保留与逐行覆盖完全一致的语义
            s_sub = s_sub.sort(["symbol", "_ann_dt", "_orig_ord"])
            ann_np = s_sub["_ann_dt"].to_numpy().astype("datetime64[D]")
            sym_idx = s_sub["symbol"].replace_strict(asset_index).to_numpy().astype(np.int64)
            start_pos = np.searchsorted(label_dates, ann_np, side="right").astype(np.int64)
            valid = start_pos < shape[0]
            if not np.any(valid):
                raw_columns = {
                    col: np.full(shape, np.nan, dtype=np.float32)
                    for col in columns
                }
            else:
                sym_idx = sym_idx[valid]
                start_pos = start_pos[valid]
                n_rows = sym_idx.size
                is_last = np.empty(n_rows, dtype=bool)
                is_last[:-1] = sym_idx[:-1] != sym_idx[1:]
                is_last[-1] = True
                end_pos = np.where(is_last, shape[0], np.roll(start_pos, -1)).astype(np.int64)
                vals_2d = np.ascontiguousarray(
                    s_sub.select([
                        pl.when(pl.col(c).cast(pl.Float64).is_finite())
                        .then(pl.col(c).cast(pl.Float64))
                        .otherwise(None)
                        .cast(pl.Float32)
                        .alias(c)
                        for c in columns
                    ]).to_numpy()[valid],
                    dtype=np.float32,
                )
                out_k_t_n = np.full((len(columns), shape[0], shape[1]), np.nan, dtype=np.float32)
                _fill_fundamental_segments(sym_idx, start_pos, end_pos, vals_2d, out_k_t_n)
                raw_columns = {col: out_k_t_n[idx] for idx, col in enumerate(columns)}

    quote = market.fields.get("raw_close", market.close)
    total_shares = _broadcast_shares(market.fields.get("total_shares"), shape)
    mcap: np.ndarray | None = None
    if total_shares is not None:
        with np.errstate(invalid="ignore"):
            mcap = quote.astype(np.float64, copy=False) * total_shares.astype(np.float64, copy=False)
        mcap[~np.isfinite(mcap) | (mcap <= 0)] = np.nan

    for name in requested:
        spec = FUNDAMENTAL_FACTORS[name]
        col_name = spec["column"]
        mode = spec["mode"]
        if col_name not in raw_columns:
            result[name] = np.full(shape, np.nan, dtype=np.float32)
            continue
        source = raw_columns[col_name]
        if mode == "price_div_col":
            with np.errstate(divide="ignore", invalid="ignore"):
                matrix = (quote / source).astype(np.float32)
            matrix[~(source > 0)] = np.nan
            matrix[~np.isfinite(matrix)] = np.nan
        elif mode == "col_div_price_pct":
            src64 = source.astype(np.float64, copy=False)
            q64 = quote.astype(np.float64, copy=False)
            with np.errstate(divide="ignore", invalid="ignore"):
                matrix = (src64 / q64 * 100.0).astype(np.float32)
            matrix[~np.isfinite(src64) | (src64 < 0) | ~np.isfinite(q64) | ~(q64 > 0)] = np.nan
            matrix[~np.isfinite(matrix)] = np.nan
        elif mode == "mcap_div_nonzero":
            if mcap is None:
                matrix = np.full(shape, np.nan, dtype=np.float32)
            else:
                src64 = source.astype(np.float64, copy=False)
                with np.errstate(divide="ignore", invalid="ignore"):
                    matrix = (mcap / src64).astype(np.float32)
                matrix[~np.isfinite(src64) | (src64 == 0) | ~np.isfinite(mcap)] = np.nan
                matrix[~np.isfinite(matrix)] = np.nan
        elif mode == "mcap_div_positive":
            if mcap is None:
                matrix = np.full(shape, np.nan, dtype=np.float32)
            else:
                src64 = source.astype(np.float64, copy=False)
                with np.errstate(divide="ignore", invalid="ignore"):
                    matrix = (mcap / src64).astype(np.float32)
                matrix[~np.isfinite(src64) | (src64 <= 0) | ~np.isfinite(mcap)] = np.nan
                matrix[~np.isfinite(matrix)] = np.nan
        elif mode == "div_mcap":
            if mcap is None:
                matrix = np.full(shape, np.nan, dtype=np.float32)
            else:
                src64 = source.astype(np.float64, copy=False)
                with np.errstate(divide="ignore", invalid="ignore"):
                    matrix = (src64 / mcap).astype(np.float32)
                matrix[~np.isfinite(src64) | ~np.isfinite(mcap)] = np.nan
                matrix[~np.isfinite(matrix)] = np.nan
        elif mode == "growth_242d":
            matrix = np.full(shape, np.nan, dtype=np.float32)
            if shape[0] > _GROWTH_LOOKBACK_BARS:
                cur = source[_GROWTH_LOOKBACK_BARS:].astype(np.float64, copy=False)
                prev = source[:-_GROWTH_LOOKBACK_BARS].astype(np.float64, copy=False)
                valid = np.isfinite(cur) & np.isfinite(prev) & (prev != 0.0)
                with np.errstate(divide="ignore", invalid="ignore"):
                    out = np.full(cur.shape, np.nan, dtype=np.float64)
                    out[valid] = (cur[valid] - prev[valid]) / np.abs(prev[valid]) * 100.0
                out[~np.isfinite(out)] = np.nan
                matrix[_GROWTH_LOOKBACK_BARS:] = out.astype(np.float32)
        else:
            matrix = source
        result[name] = matrix
    return result


def attach_matrix_fundamental_fields(
    market: Any,
    data_dir: Path | None,
    names: Any,
    *,
    evidence=None,
) -> Any:
    """把财务因子作为 matrix fields 附加到 (frozen) MarketDataMatrix 副本。"""
    import dataclasses

    requested = [str(name) for name in names if str(name) in FUNDAMENTAL_FACTOR_NAMES]
    if not requested:
        return market
    snapshot = load_fundamental_snapshot(data_dir)
    if evidence is not None and snapshot is not None:
        evidence.record_frame("financial_announcements", snapshot)
    extra = build_fundamental_matrices(market, snapshot, requested)
    if not extra:
        return market
    merged = {**dict(market.fields), **extra}
    for array in extra.values():
        array.flags.writeable = False
    return dataclasses.replace(market, fields=MappingProxyType(merged))
