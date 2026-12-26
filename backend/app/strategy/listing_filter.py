"""Listing-age entry filter. Dates are exchange listing dates, never first seen bars."""
from __future__ import annotations

from datetime import date
from math import ceil
from pathlib import Path

import polars as pl

LISTING_ORDINAL_FIELD = "_listing_date_ordinal"
EPOCH = date(1970, 1, 1)


def listing_age_days(config: dict) -> int:
    """The META "上市 N 天内" contract uses elapsed natural (calendar) days."""
    return max(0, ceil(float(config.get("exclude_new_days") or 0)))


def listing_date_expr(dtype: pl.DataType, column: str = "listing_date") -> pl.Expr:
    """Accept the instrument schema's Date, Datetime and ISO string, not arbitrary integers."""
    value = pl.col(column)
    if dtype == pl.Date or isinstance(dtype, pl.Datetime):
        return value.cast(pl.Date)
    if dtype == pl.String:
        return value.str.slice(0, 10).str.to_date("%Y-%m-%d", strict=False)
    return pl.lit(None, dtype=pl.Date)


def listing_dates(instruments: pl.DataFrame) -> pl.DataFrame | None:
    """One date per symbol, retaining unknown/conflicting metadata as null."""
    if not {"symbol", "listing_date"}.issubset(instruments.columns):
        return None
    return (
        instruments.select(
            "symbol", listing_date_expr(instruments.schema["listing_date"]).alias("listing_date")
        )
        .group_by("symbol")
        .agg(
            pl.when(pl.col("listing_date").drop_nulls().n_unique() == 1)
            .then(pl.col("listing_date").drop_nulls().first())
            .otherwise(None)
            .alias("listing_date")
        )
    )


def attach_listing_dates(panel: pl.DataFrame, instruments: pl.DataFrame) -> pl.DataFrame:
    """Join optional master metadata without altering historical bars or cached inputs."""
    if "listing_date" in panel.columns or "symbol" not in panel.columns:
        return panel
    dates = listing_dates(instruments)
    if dates is None:
        return panel
    return panel.join(dates, on="symbol", how="left", maintain_order="left")


def local_listing_evidence(data_dir: Path | None) -> dict:
    """Current instrument-master coverage only; it never certifies the historical universe."""
    empty = {
        "listing_age_evidence_scope": "missing_master",
        "listing_master_symbols": 0,
        "listing_master_known_dates": 0,
        "listing_age_evidence_note": "缺少可用上市日期维表；不能确认新股过滤覆盖。",
    }
    if data_dir is None:
        return empty
    path = data_dir / "instruments" / "instruments.parquet"
    try:
        names = set(pl.scan_parquet(path, glob=False).collect_schema().names()) if path.is_file() else set()
        if not {"symbol", "listing_date"}.issubset(names):
            return empty
        dates = listing_dates(pl.read_parquet(path, glob=False, columns=["symbol", "listing_date"]))
    except (OSError, pl.exceptions.PolarsError):
        return {**empty, "listing_age_evidence_scope": "unreadable_master"}
    if dates is None:
        return empty
    count = dates.height
    known = dates["listing_date"].drop_nulls().len()
    return {
        "listing_age_evidence_scope": "current_master_only",
        "listing_master_symbols": count,
        "listing_master_known_dates": known,
        "listing_age_evidence_note": (
            f"按信号日减真实上市日的自然日执行过滤；当前维表 {known}/{count} 有日期，"
            "未独立验证退市股、换码、历史覆盖及日期来源；日期未知不构成通过证据。"
        ),
    }
