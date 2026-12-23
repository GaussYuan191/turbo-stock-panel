"""Dated local facts for the short-term and sector workbenches."""

from datetime import date, datetime, time, timedelta
from math import isfinite

import polars as pl

from app.services.daily_health import DailyIntegrityError
from app.services.rps_rotation import _load_concept_map_df
from app.services.shared_work import SharedWork

_WORK = SharedWork("research.short_term", max_entries=24, wait_timeout_s=20)
_DIP_FIELDS = [
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "turnover_rate",
    "consecutive_limit_ups",
]


def _finite(value) -> bool:
    return value is not None and isfinite(value)


def _finite_pos(value) -> bool:
    return _finite(value) and value > 0


def _score_dip_setup(row: dict) -> tuple[int, dict[str, int], list[str]]:
    """Compute transparent 0-100 dip-buy quality breakdown and diagnostic tags."""
    tags: list[str] = []

    vol_ratio = row.get("vol_ratio_5d")
    if _finite_pos(vol_ratio):
        if vol_ratio <= 0.65:
            vol_score = 25
            tags.append("极致缩量")
        elif vol_ratio <= 0.85:
            vol_score = 21
            tags.append("缩量回踩")
        elif vol_ratio <= 1.15:
            vol_score = 15
        elif vol_ratio <= 1.60:
            vol_score = 8
        else:
            vol_score = 3
            tags.append("放量警惕")
    else:
        vol_score = 12

    d10 = row.get("distance10")
    d20 = row.get("distance20")
    dist_vals = [abs(v) for v in (d10, d20) if _finite(v)]
    min_dist = min(dist_vals) if dist_vals else 0.02
    closeness = 13 if min_dist <= 0.008 else 10 if min_dist <= 0.015 else 6
    stop_buf = row.get("stop_buffer_ma30")
    if _finite(stop_buf):
        if stop_buf <= 0.04:
            stop_pts = 12
            tags.append("紧贴防守线")
        elif stop_buf <= 0.05:
            stop_pts = 9
            tags.append("紧贴防守线")
        elif stop_buf <= 0.07:
            stop_pts = 9
        elif stop_buf <= 0.11:
            stop_pts = 5
        else:
            stop_pts = 2
    else:
        stop_pts = 5
    rr_score = closeness + stop_pts

    close = row.get("close")
    ma10 = row.get("ma10")
    ma20 = row.get("ma20")
    ma_bullish = bool(row.get("ma_bullish"))
    if ma_bullish:
        struct_pts = 14
        tags.append("均线多头")
    elif _finite_pos(ma10) and _finite_pos(ma20) and ma10 > ma20:
        struct_pts = 8
    else:
        struct_pts = 3
    if _finite_pos(close) and (
        (_finite_pos(ma10) and close >= ma10) or (_finite_pos(ma20) and close >= ma20)
    ):
        struct_pts += 6

    change = row.get("change")
    lower_shadow = row.get("lower_shadow_ratio")
    bullish = row.get("is_bullish_candle")
    if _finite(change) and change <= -0.05 and (not _finite(lower_shadow) or lower_shadow < 0.25):
        candle_score = 2
        tags.append("阴线承压")
    else:
        candle_score = 7 if bullish is True else 3 if bullish is False else 4
        if bullish is True:
            tags.append("收阳企稳")
        if _finite(lower_shadow):
            if lower_shadow >= 0.35:
                candle_score += 8
                tags.append("长下影承接")
            elif lower_shadow >= 0.20:
                candle_score += 4

    boards = row.get("recent_boards") or 0
    if boards >= 4:
        pedigree_pts = 10
        tags.append("高标基因")
    elif boards == 3:
        pedigree_pts = 8
    elif boards == 2:
        pedigree_pts = 6
    else:
        pedigree_pts = 4
    pb = row.get("pullback_from_high")
    if _finite(pb) and -0.22 <= pb <= -0.06:
        pedigree_pts += 5
    else:
        pedigree_pts += 2

    breakdown = {
        "volume": vol_score,
        "risk_reward": rr_score,
        "structure": struct_pts,
        "candle": candle_score,
        "pedigree": pedigree_pts,
    }
    total = sum(breakdown.values())
    return total, breakdown, tags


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
        rows = groups.with_columns(
            pl.when(pl.col("amount_covered") > 0).then(pl.col("direction")).alias("direction"),
            pl.when(pl.col("amount_covered") > 0).then(pl.col("turnover")).alias("turnover"),
        ).sort("direction", descending=True, nulls_last=True).rename({scope: "name"}).to_dicts()
        leaders = sorted({row["leader"] for row in rows if row.get("leader")})
        leader_names = repo.get_name_map(leaders) if leaders else {}
        for row in rows:
            sym = row.get("leader")
            row["leader_name"] = leader_names.get(sym) if sym else None
        return rows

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


def _symbol_theme_maps(repo, symbols: list[str]) -> tuple[dict[str, list[str]], dict[str, str]]:
    if not symbols:
        return {}, {}
    bare = sorted({sym.split(".")[0].upper() for sym in symbols})
    concepts, _ = _load_concept_map_df(repo, "concept")
    themes_map: dict[str, list[str]] = {}
    if not concepts.is_empty() and "concept" in concepts.columns:
        clean = concepts.with_columns(pl.col("_sym_up").str.split(".").list.first()).filter(
            pl.col("_sym_up").is_in(bare),
        )
        for item in clean.group_by("_sym_up").agg(pl.col("concept").unique().sort()).to_dicts():
            themes_map[item["_sym_up"]] = item["concept"] or []

    industries, _ = _load_concept_map_df(repo, "industry")
    industry_map: dict[str, str] = {}
    if not industries.is_empty() and "industry" in industries.columns:
        clean_ind = industries.with_columns(pl.col("_sym_up").str.split(".").list.first()).filter(
            pl.col("_sym_up").is_in(bare),
        )
        for item in clean_ind.group_by("_sym_up").agg(pl.col("industry").sort().first()).to_dicts():
            if item["industry"]:
                industry_map[item["_sym_up"]] = item["industry"]
    return themes_map, industry_map


def dip_buy(repo, day: date, *, min_boards: int = 2, tolerance: float = 0.02) -> dict:
    board_floor = max(1, int(min_boards))
    tol = max(0.005, min(0.08, float(tolerance)))

    def load():
        bars = _history(repo, day, 95, _DIP_FIELDS)
        if bars.is_empty():
            return "missing", [], []
        dates = bars["date"].unique().sort()
        trading_dates = [d.isoformat() for d in dates[-20:].to_list()]
        if dates[-1] != day:
            return "missing", [], trading_dates
        if len(dates) < 31:
            return "insufficient", [], trading_dates

        optional_floats = [c for c in ("open", "high", "low", "volume", "amount", "turnover_rate") if c not in bars.columns]
        if optional_floats:
            bars = bars.with_columns([pl.lit(None, dtype=pl.Float64).alias(col) for col in optional_floats])

        recent = dates[-30:].to_list()
        candidates = (
            bars.filter(
                pl.col("date").is_in(recent) & (pl.col("date") < day) & (pl.col("consecutive_limit_ups") >= board_floor),
            )
            .group_by("symbol")
            .agg(
                pl.col("consecutive_limit_ups").max().alias("recent_boards"),
                pl.col("date").max().alias("last_board_date"),
            )
        )
        if candidates.is_empty():
            return "ok", [], trading_dates

        quotes = (
            bars.join(candidates, on="symbol")
            .with_columns(
                pl.col("close").rolling_mean(5).over("symbol").alias("ma5"),
                pl.col("close").rolling_mean(10).over("symbol").alias("ma10"),
                pl.col("close").rolling_mean(20).over("symbol").alias("ma20"),
                pl.col("close").rolling_mean(30).over("symbol").alias("ma30"),
                pl.coalesce([pl.col("high"), pl.col("close")]).rolling_max(20).over("symbol").alias("high_20d"),
                pl.col("volume").shift(1).rolling_mean(5).over("symbol").alias("vol_ma5_prev"),
            )
            .with_columns(
                pl.col("ma20").shift(1).over("symbol").alias("prior_ma20"),
                pl.col("date").shift(1).over("symbol").alias("previous_date"),
                pl.col("close").shift(1).over("symbol").alias("prior_close"),
            )
            .filter(pl.col("date") == day, pl.col("previous_date") == dates[-2])
            .with_columns(
                (pl.col("close") / pl.col("ma5") - 1).alias("distance5"),
                (pl.col("close") / pl.col("ma10") - 1).alias("distance10"),
                (pl.col("close") / pl.col("ma20") - 1).alias("distance20"),
                (pl.col("close") / pl.col("prior_close") - 1).alias("change"),
                pl.when(pl.col("vol_ma5_prev").is_finite() & (pl.col("vol_ma5_prev") > 0) & pl.col("volume").is_finite())
                .then(pl.col("volume") / pl.col("vol_ma5_prev"))
                .otherwise(None)
                .alias("vol_ratio_5d"),
                pl.when(pl.col("turnover_rate").is_finite())
                .then(pl.col("turnover_rate") / 100.0)
                .otherwise(None)
                .alias("turnover_rate_norm"),
                pl.when(pl.col("high_20d").is_finite() & (pl.col("high_20d") > 0))
                .then(pl.col("close") / pl.col("high_20d") - 1)
                .otherwise(None)
                .alias("pullback_from_high"),
                ((pl.col("close") - pl.col("ma30")) / pl.col("close")).alias("stop_buffer_ma30"),
                pl.when(
                    pl.col("high").is_finite()
                    & pl.col("low").is_finite()
                    & pl.col("open").is_finite()
                    & (pl.col("high") > pl.col("low"))
                )
                .then((pl.min_horizontal(pl.col("open"), pl.col("close")) - pl.col("low")) / (pl.col("high") - pl.col("low")))
                .otherwise(None)
                .alias("lower_shadow_ratio"),
                pl.when(pl.col("open").is_finite() & (pl.col("open") > 0))
                .then(pl.col("close") >= pl.col("open"))
                .otherwise(None)
                .alias("is_bullish_candle"),
                (
                    pl.col("ma5").is_finite()
                    & pl.col("ma10").is_finite()
                    & pl.col("ma20").is_finite()
                    & (pl.col("ma5") > pl.col("ma10"))
                    & (pl.col("ma10") > pl.col("ma20"))
                ).alias("ma_bullish"),
            )
            .filter(
                pl.col("close") >= pl.col("ma30"),
                pl.col("ma20") >= pl.col("prior_ma20"),
                (pl.col("distance10").abs() <= tol) | (pl.col("distance20").abs() <= tol),
            )
            .with_columns(pl.min_horizontal(pl.col("distance10").abs(), pl.col("distance20").abs()).alias("distance"))
        )
        rows = quotes.sort(["distance", "symbol"]).select(
            "symbol",
            "close",
            "change",
            "recent_boards",
            "last_board_date",
            "ma5",
            "ma10",
            "ma20",
            "ma30",
            "high_20d",
            "distance",
            "distance5",
            "distance10",
            "distance20",
            "vol_ratio_5d",
            pl.col("turnover_rate_norm").alias("turnover_rate"),
            "amount",
            "pullback_from_high",
            "stop_buffer_ma30",
            "lower_shadow_ratio",
            "is_bullish_candle",
            "ma_bullish",
        ).to_dicts()
        symbols = [row["symbol"] for row in rows]
        names = repo.get_name_map(symbols) if symbols else {}
        themes_map, industry_map = _symbol_theme_maps(repo, symbols)

        enriched = []
        for row in rows:
            sym = row["symbol"]
            bare = sym.split(".")[0].upper()
            d10 = row.get("distance10")
            d20 = row.get("distance20")
            support_line = "ma10" if (_finite(d10) and (not _finite(d20) or abs(d10) <= abs(d20))) else "ma20"
            last_board = row.get("last_board_date")
            row["last_board_date"] = last_board.isoformat() if hasattr(last_board, "isoformat") else last_board
            row["support_line"] = support_line
            row["name"] = names.get(sym)
            row["industry"] = industry_map.get(bare)
            row["themes"] = themes_map.get(bare, [])
            score, breakdown, tags = _score_dip_setup(row)
            row["setup_score"] = score
            row["score_breakdown"] = breakdown
            row["setup_tags"] = tags
            enriched.append(row)

        enriched.sort(key=lambda item: (-item["setup_score"], item["distance"], item["symbol"]))
        for item in enriched:
            item.pop("distance", None)
        return "ok", enriched, trading_dates

    status, items, trading_dates = _WORK.run(
        (repo.store.data_dir, "dip", day, board_floor, round(tol, 4)),
        load,
        ttl_s=30,
    )
    return {"date": day.isoformat(), "trading_dates": trading_dates, "items": items, "status": status}
