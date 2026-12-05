"""Dated local facts for the short-term and sector workbenches."""

from datetime import date, datetime, time, timedelta

import polars as pl

from app.services.daily_health import DailyIntegrityError
from app.services.rps_rotation import _load_concept_map_df
from app.services.shared_work import SharedWork

_WORK = SharedWork("research.short_term", max_entries=24, wait_timeout_s=20)


def closed_day(repo, now: datetime) -> date:
    limit = now.date() if now.time() >= time(15, 1) else now.date() - timedelta(days=1)
    return repo.latest_enriched_date(through=limit) or limit


def _history(repo, day: date, lookback: int, fields: list[str]) -> pl.DataFrame:
    try:
        frame = repo.get_persisted_enriched_range(day - timedelta(days=lookback), day, ["date", "symbol", *fields])
    except DailyIntegrityError:
        frame = None
    return frame.sort(["symbol", "date"]) if frame is not None else pl.DataFrame()


def _bare_symbol() -> pl.Expr:
    return pl.col("symbol").str.split(".").list.first().alias("_sym_up")


def _mapping(repo, kind: str):
    mapping, _ = _load_concept_map_df(repo, kind)
    return mapping.with_columns(pl.col("_sym_up").str.split(".").list.first()).unique()


def sector_direction(repo, scope: str, day: date) -> dict:
    def load():
        bars = _history(repo, day, 14, ["close", "amount"])
        mapping = _mapping(repo, scope)
        if bars.is_empty() or mapping.is_empty():
            return []
        facts = bars.with_columns(pl.col("close").shift(1).over("symbol").alias("previous")).filter(pl.col("date") == day)
        if facts.is_empty():
            return []
        facts = facts.with_columns(
            _bare_symbol(),
            pl.when((pl.col("previous") > 0) & (pl.col("close") > 0))
            .then(pl.col("close") / pl.col("previous") - 1).alias("change"),
        ).filter(pl.col("change").is_finite())
        facts = facts.with_columns(
            pl.when(pl.col("amount").is_finite() & (pl.col("amount") > 0)).then(pl.col("amount")).alias("amount"),
        ).with_columns((pl.col("amount") * pl.col("change").sign()).alias("direction"))
        groups = facts.join(mapping, on="_sym_up").sort(["change", "symbol"], descending=[True, False]).group_by(scope).agg(
            pl.col("direction").sum().alias("direction"),
            pl.col("amount").sum().alias("turnover"),
            pl.col("direction").count().alias("amount_covered"),
            (pl.col("change") > 0).sum().alias("up"),
            pl.col("change").count().alias("covered"),
            pl.col("change").mean().alias("change"),
            pl.col("symbol").first().alias("leader"),
        )
        return groups.with_columns(
            pl.when(pl.col("amount_covered") > 0).then(pl.col("direction")).alias("direction"),
            pl.when(pl.col("amount_covered") > 0).then(pl.col("turnover")).alias("turnover"),
        ).sort("direction", descending=True, nulls_last=True).rename({scope: "name"}).to_dicts()

    items = _WORK.run((repo.store.data_dir, "sector", scope, day), load, ttl_s=30)
    return {"date": day.isoformat(), "scope": scope, "items": items}


def board_context(repo, day: date) -> dict:
    def load():
        bars = _history(repo, day, 14, ["turnover_rate", "consecutive_limit_ups"])
        if bars.is_empty():
            return {}
        previous = bars.filter(pl.col("date") < day)["date"].max()
        previous_rows = bars.filter(pl.col("date") == previous) if previous is not None else bars.head(0)
        prior = previous_rows.select(
            "symbol", pl.col("turnover_rate").alias("previous_turnover"),
            pl.col("consecutive_limit_ups").alias("previous_boards"),
        )
        latest = bars.filter(pl.col("date") == day).join(prior, on="symbol", how="left").filter(
            (pl.col("previous_boards") > 0) | (pl.col("consecutive_limit_ups") > 0),
        ).with_columns(_bare_symbol())
        mapping = _mapping(repo, "concept").group_by("_sym_up").agg(pl.col("concept").sort())
        return {
            row["symbol"]: {
                "themes": row["concept"] or [],
                "turnover": row["turnover_rate"] / 100
                if row["turnover_rate"] is not None else None,
                "previous_turnover": row["previous_turnover"] / 100
                if row["previous_turnover"] is not None else None,
            }
            for row in latest.join(mapping, on="_sym_up", how="left").iter_rows(named=True)
        }

    items = _WORK.run((repo.store.data_dir, "board", day), load, ttl_s=30)
    return {"date": day.isoformat(), "items": items}


def dip_buy(repo, day: date) -> dict:
    def load():
        bars = _history(repo, day, 95, ["close", "consecutive_limit_ups"])
        if bars.is_empty():
            return "missing", []
        dates = bars["date"].unique().sort()
        if dates[-1] != day:
            return "missing", []
        if len(dates) < 31:
            return "insufficient", []
        recent = dates[-30:].to_list()
        candidates = bars.filter(
            pl.col("date").is_in(recent) & (pl.col("date") < day) & (pl.col("consecutive_limit_ups") >= 2),
        ).group_by("symbol").agg(pl.col("consecutive_limit_ups").max().alias("recent_boards"))
        quotes = bars.join(candidates, on="symbol").with_columns(
            pl.col("close").rolling_mean(10).over("symbol").alias("ma10"),
            pl.col("close").rolling_mean(20).over("symbol").alias("ma20"),
            pl.col("close").rolling_mean(30).over("symbol").alias("ma30"),
        ).with_columns(
            pl.col("ma20").shift(1).over("symbol").alias("prior_ma20"),
            pl.col("date").shift(1).over("symbol").alias("previous_date"),
            pl.col("close").shift(1).over("symbol").alias("prior_close"),
        ).filter(pl.col("date") == day, pl.col("previous_date") == dates[-2]).with_columns(
            (pl.col("close") / pl.col("ma10") - 1).alias("distance10"),
            (pl.col("close") / pl.col("ma20") - 1).alias("distance20"),
            (pl.col("close") / pl.col("prior_close") - 1).alias("change"),
        ).filter(
            pl.col("close") >= pl.col("ma30"),
            pl.col("ma20") >= pl.col("prior_ma20"),
            (pl.col("distance10").abs() <= 0.02) | (pl.col("distance20").abs() <= 0.02),
        ).with_columns(pl.min_horizontal(pl.col("distance10").abs(), pl.col("distance20").abs()).alias("distance"))
        rows = quotes.sort(["distance", "symbol"]).select(
            "symbol", "close", "change", "recent_boards", "ma10", "ma20", "ma30", "distance10", "distance20",
        ).to_dicts()
        names = repo.get_name_map([row["symbol"] for row in rows]) if rows else {}
        return "ok", [{**row, "name": names.get(row["symbol"])} for row in rows]

    status, items = _WORK.run((repo.store.data_dir, "dip", day), load, ttl_s=30)
    return {"date": day.isoformat(), "items": items, "status": status}
