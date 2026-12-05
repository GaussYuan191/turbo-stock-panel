"""Industry workbench inputs from TSP's mapped constituents and local sessions."""

from datetime import date, timedelta

import polars as pl

from app.services import sector_rotation
from app.services.daily_health import DailyIntegrityError
from app.services.rps_rotation import _load_concept_map_df
from app.services.shared_work import SharedWork

_WORK = SharedWork("research.industry", max_entries=12, wait_timeout_s=20)


def _same_day_rows(repo, day: date) -> pl.DataFrame | None:
    try:
        frame = repo.get_enriched_range(day, day, columns=["date", "symbol", "change_pct"])
        if frame is None and day == repo.latest_enriched_date():
            frame, _ = repo.get_enriched_latest(end=day, refresh=False)
    except DailyIntegrityError:
        return None
    if frame is None or "change_pct" not in frame.columns:
        return None
    return frame.filter(pl.col("date") == day).with_columns(pl.col("symbol").str.split(".").list.first().alias("_sym_up"))


def _daily_industries(repo, members: pl.DataFrame, day: date) -> dict:
    frame = _same_day_rows(repo, day)
    if frame is None or frame.is_empty():
        return {}
    facts = frame.filter(pl.col("change_pct").is_finite())
    rows = facts.join(members, on="_sym_up").group_by("industry").agg(
        pl.col("change_pct").mean().alias("change"),
        (pl.col("change_pct") > 0).sum().alias("up"),
        pl.len().alias("covered"),
    )
    return {row["industry"]: {key: row[key] for key in ("change", "up", "covered")} for row in rows.to_dicts()}


def market_session(repo, requested: date | None, today: date) -> dict:
    dates = repo.list_minute_dates(today - timedelta(days=120), today)
    day = requested or (dates[-1] if dates else repo.latest_daily_date()) or today
    payload = _WORK.run((repo.store.data_dir, day), lambda: _read_market_session(repo, day), ttl_s=30)
    return {**payload, "minute_dates": [item.isoformat() for item in dates]}


def _read_market_session(repo, day: date) -> dict:
    members, _ = _load_concept_map_df(repo, "industry")
    members = members.with_columns(pl.col("_sym_up").str.split(".").list.first()).unique()
    rotation = sector_rotation.build_sector_rotation(
        repo, kind="industry", bucket_minutes=1, trade_date=day, all_industries=True,
    )
    universe = {item["name"]: item for item in rotation.get("universe", [])}
    minute = rotation.get("series", {"buckets": [], "sectors": [], "matrix": []})
    curves = dict(zip(minute["sectors"], minute["matrix"], strict=True))
    daily = _daily_industries(repo, members, day) if not members.is_empty() else {}
    industries = []
    if not members.is_empty():
        for row in members.group_by("industry").len().sort("industry").to_dicts():
            name = row["industry"]
            facts = universe.get(name, {})
            industries.append({
                "name": name,
                "members": row["len"],
                "minute_members": facts.get("n_members_with_bars", 0),
                "daily": daily.get(name),
                "curve": curves.get(name, []),
            })
    return {
        "date": day.isoformat(),
        "times": minute["buckets"],
        "industries": industries,
        "minute_status": rotation["status"],
        "minute_reason": rotation.get("reason"),
        "basis": rotation.get("basis"),
    }


def industry_members(repo, industry: str, day: date) -> list[dict]:
    mapping, _ = _load_concept_map_df(repo, "industry")
    if mapping.is_empty():
        return []
    keys = mapping.filter(pl.col("industry") == industry)["_sym_up"].str.split(".").list.first().unique().to_list()
    if not keys:
        return []
    frame = _same_day_rows(repo, day)
    if frame is None or frame.is_empty():
        return []
    rows = frame.filter(pl.col("_sym_up").is_in(keys)).select(
        "symbol", pl.when(pl.col("change_pct").is_finite()).then(pl.col("change_pct")).otherwise(None).alias("change"),
    ).sort("change", descending=True, nulls_last=True).to_dicts()
    names = repo.get_name_map([row["symbol"] for row in rows])
    return [{**row, "name": names.get(row["symbol"])} for row in rows]
