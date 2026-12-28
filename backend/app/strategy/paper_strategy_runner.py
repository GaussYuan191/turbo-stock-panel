"""自动策略跟踪执行器 — 让模拟盘策略账户自动选股、当日建仓、按风控/卖点自动平仓。

解决两个既有断层:
1. monitor.py 在策略命中 >5 只时会折成 `_batch` 事件, 且首轮 `prev_pool is None` 会吞掉
   当日选股, 导致自动跟单长期漏单。
2. 既有默认 `order_type="next_open"` 会把当日盘中/尾盘信号推迟到次日开盘成交, 用户在
   当日尾盘看不到今日持仓。

本模块直接调用 `StrategyEngine.run` 获取完整按评分排序的候选与出场信号:
- 盘中/尾盘 (`tick_intraday`): 尾盘策略在 14:30 前只做保护性出场, 14:30 后立即建仓。
- 盘后定版 (`daily_pipeline`): 使用当日最新日线 `raw_close` 立即执行并定版净值。
- 严格遵守 A 股不复权 `raw_close`、T+1 可卖、涨跌停、滑点、最低佣金与幂等去重。
- 跳过已启用 `paper_execution` 参数快照绑定的账户, 避免两套跟单源冲突。
"""
from __future__ import annotations

import json
import logging
import threading
import time as _time_mod
from datetime import date, time
from pathlib import Path
from typing import Any

from app.market_time import cn_now, cn_today
from app.services.fs_utils import atomic_write_text
from app.strategy import paper, paper_auto, paper_strategy_sync

logger = logging.getLogger(__name__)

SYNC_STATE_FILENAME = "strategy_sync_state.json"
_TAIL_START = time(14, 30)
_INTRADAY_MIN_INTERVAL_S = 60.0
_TAIL_MIN_INTERVAL_S = 30.0

_INTRADAY_LOCK = threading.Lock()
_LAST_INTRADAY_TS = 0.0
_RISK_FIELDS = (
    "stop_loss",
    "take_profit",
    "trailing_stop",
    "trailing_take_profit_activate",
    "trailing_take_profit_drawdown",
    "max_hold_days",
)


def _sync_state_path(data_dir: Path, account_id: str) -> Path:
    return paper._root(data_dir, account_id) / SYNC_STATE_FILENAME


def load_sync_state(data_dir: Path, account_id: str) -> dict[str, Any] | None:
    """读取账户最近一次自动策略跟踪状态 (不存在或损坏返回 None)。"""
    p = _sync_state_path(Path(data_dir), account_id)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def save_sync_state(data_dir: Path, account_id: str, state: dict[str, Any]) -> None:
    """原子落盘账户自动策略跟踪状态。"""
    p = _sync_state_path(Path(data_dir), account_id)
    atomic_write_text(p, json.dumps(state, ensure_ascii=False, indent=2))


def is_tail_strategy(strategy_def: Any) -> bool:
    """判断是否为尾盘策略 (14:30 前不建仓, 仅执行保护性出场)。"""
    meta = getattr(strategy_def, "meta", None) or {}
    sid = str(meta.get("id") or "")
    if sid.startswith("closing_"):
        return True
    name = str(meta.get("name") or "")
    desc = str(meta.get("description") or "")
    tags = [str(t) for t in (meta.get("tags") or [])]
    return "尾盘" in name or "尾盘" in desc or any("尾盘" in t for t in tags)


_STYLE_STATES: dict[str, tuple[str, ...]] = {
    "牛市进攻": ("strong", "lean_strong"),
    "熊市防守": ("weak", "lean_weak"),
}


def _load_prev_regime_state(data_dir: Path, trade_date: date) -> str | None:
    """读取严格早于 trade_date 的最近一个 T-1 市场环境状态 (缺失软降级返回 None)。"""
    try:
        from app.services import regime_builder

        df = regime_builder.load_regime_history(data_dir)
        if df is None or df.is_empty() or "date" not in df.columns or "state" not in df.columns:
            return None
        latest_state: str | None = None
        latest_date: date | None = None
        for row in df.select(["date", "state"]).iter_rows(named=True):
            d = row.get("date")
            if isinstance(d, str):
                try:
                    d = date.fromisoformat(d[:10])
                except ValueError:
                    continue
            if not isinstance(d, date) or d >= trade_date:
                continue
            if latest_date is None or d > latest_date:
                latest_date = d
                st = row.get("state")
                latest_state = str(st).strip() if st else None
        return latest_state
    except Exception:  # noqa: BLE001 — 环境表缺失时软降级不阻断模拟盘
        return None


def _effective_risk(data_dir: Path, strategy_def: Any, rule: dict[str, Any] | None = None) -> dict[str, Any]:
    """合并策略默认风控、用户 override 与模拟盘规则级风控覆盖。"""
    from app.strategy import config as strategy_config

    meta = getattr(strategy_def, "meta", None) or {}
    sid = str(meta.get("id") or "")
    override: dict[str, Any] = {}
    if sid:
        try:
            loaded = strategy_config.load_override(Path(data_dir), sid)
            if isinstance(loaded, dict):
                override = loaded
        except (OSError, ValueError):
            override = {}
    out: dict[str, Any] = {}
    for key in _RISK_FIELDS:
        val = override.get(key) if key in override and override.get(key) is not None else getattr(strategy_def, key, None)
        if rule is not None and key in rule and rule.get(key) is not None:
            val = rule.get(key)
        out[key] = val
    if (
        out.get("max_hold_days") is None
        and rule is not None
        and rule.get("holding_days")
        and not (getattr(strategy_def, "exit_signals", None) or [])
    ):
        out["max_hold_days"] = int(rule["holding_days"])
    return out


def _has_enabled_execution_binding(data_dir: Path, account_id: str) -> bool:
    p = Path(data_dir) / "user_data" / "extensions" / "paper_execution" / f"{account_id}.json"
    if not p.is_file():
        return False
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return isinstance(data, dict) and data.get("enabled") is True
    except (OSError, json.JSONDecodeError, ValueError):
        return False


def _default_rule_for_account(strategy_id: str) -> dict[str, Any]:
    return paper_auto.normalize_rule({
        "id": f"implicit_{strategy_id}",
        "name": f"策略·{strategy_id}",
        "match_kind": "strategy",
        "match_id": strategy_id,
        "side": "auto",
        "size_mode": paper_strategy_sync.DEFAULT_STRATEGY_SIZE_MODE,
        "size_value": paper_strategy_sync.DEFAULT_STRATEGY_SIZE_VALUE,
        "position_sizing": paper_strategy_sync.DEFAULT_STRATEGY_POSITION_SIZING,
        "max_exposure_pct": paper_strategy_sync.DEFAULT_STRATEGY_MAX_EXPOSURE_PCT,
        "order_type": paper_strategy_sync.DEFAULT_STRATEGY_ORDER_TYPE,
        "entry_fill": paper_strategy_sync.DEFAULT_STRATEGY_ENTRY_FILL,
        "exit_fill": paper_strategy_sync.DEFAULT_STRATEGY_EXIT_FILL,
        "cooldown_days": paper_strategy_sync.DEFAULT_STRATEGY_COOLDOWN_DAYS,
        "max_positions": paper_strategy_sync.DEFAULT_STRATEGY_MAX_POSITIONS,
        "enabled": True,
    })


def _resolve_tracked_accounts(
    data_dir: Path,
    account_ids: list[str] | None = None,
) -> list[tuple[str, str, dict[str, Any]]]:
    """返回可自动执行的 (account_id, strategy_id, rule) 列表。"""
    data_dir = Path(data_dir)
    all_ids = paper.list_account_ids(data_dir)
    target_set = set(account_ids) if account_ids is not None else None
    out: list[tuple[str, str, dict[str, Any]]] = []
    for acc_id in all_ids:
        if target_set is not None and acc_id not in target_set:
            continue
        acc = paper.get_account(data_dir, acc_id)
        if not acc or acc.get("status") != "active":
            continue
        if _has_enabled_execution_binding(data_dir, acc_id):
            continue
        all_rules = paper_auto.load_auto_rules(data_dir, acc_id, enabled_only=False)
        strat_rules = [r for r in all_rules if r.get("match_kind") == "strategy" and r.get("match_id")]
        enabled_strat_rules = [r for r in strat_rules if r.get("enabled")]
        if enabled_strat_rules:
            rule = enabled_strat_rules[0]
            out.append((acc_id, str(rule["match_id"]), rule))
        elif not strat_rules and str(acc.get("strategy_id") or "").strip():
            sid = str(acc["strategy_id"]).strip()
            out.append((acc_id, sid, _default_rule_for_account(sid)))
    return out


def _in_any_cooldown(
    data_dir: Path,
    account_id: str,
    symbol: str,
    cooldown_days: int,
    as_of: date,
) -> bool:
    if cooldown_days <= 0:
        return False
    for order in paper.load_orders(data_dir, account_id):
        source = str(order.get("source") or "")
        if not (source.startswith("auto:") or source.startswith("auto_sync:")):
            continue
        if order.get("symbol") != symbol:
            continue
        if order.get("status") in ("cancelled", "expired"):
            continue
        try:
            created = date.fromisoformat(str(order.get("created_at") or "")[:10])
        except ValueError:
            continue
        diff = (as_of - created).days
        if 0 <= diff < cooldown_days:
            return True
    return False


def _price_map_from_frame(df: Any) -> dict[str, float]:
    out: dict[str, float] = {}
    if df is None or getattr(df, "is_empty", lambda: True)():
        return out
    cols = set(df.columns)
    if "symbol" not in cols:
        return out
    price_col = "raw_close" if "raw_close" in cols else ("close" if "close" in cols else None)
    if price_col is None:
        return out
    for sym, price in zip(df["symbol"].to_list(), df[price_col].to_list(), strict=False):
        if sym and price is not None and float(price) > 0:
            out[str(sym)] = float(price)
    return out


def _check_exit_reason(
    symbol: str,
    pos: dict[str, Any],
    price: float,
    peak: float,
    risk: dict[str, Any],
    exit_signal_set: set[str],
    day_str: str,
) -> str | None:
    avg_cost = float(pos.get("avg_cost") or 0.0)
    if avg_cost > 0:
        pnl_ratio = (price - avg_cost) / avg_cost
        stop_loss = risk.get("stop_loss")
        if stop_loss is not None and pnl_ratio <= -abs(float(stop_loss)):
            return "stop_loss"
        take_profit = risk.get("take_profit")
        if take_profit is not None and pnl_ratio >= abs(float(take_profit)):
            return "take_profit"
        trailing_stop = risk.get("trailing_stop")
        if trailing_stop is not None and peak > 0 and (price - peak) / peak <= -abs(float(trailing_stop)):
            return "trailing_stop"
        tt_act = risk.get("trailing_take_profit_activate")
        tt_dd = risk.get("trailing_take_profit_drawdown")
        if (
            tt_act is not None
            and tt_dd is not None
            and peak > 0
            and (peak - avg_cost) / avg_cost >= abs(float(tt_act))
            and (price - peak) / peak <= -abs(float(tt_dd))
        ):
            return "trailing_take_profit"
    max_hold = risk.get("max_hold_days")
    if max_hold is not None and int(max_hold) > 0:
        lots = pos.get("lots") or []
        dates = [str(lot.get("date") or "") for lot in lots if lot.get("date")]
        if dates and paper._days_between(min(dates), day_str) >= int(max_hold):
            return "max_hold"
    if symbol in exit_signal_set:
        return "signal"
    return None


def _account_equity(acc: dict[str, Any], positions: dict[str, dict[str, Any]], price_map: dict[str, float]) -> float:
    cash = float(acc.get("cash") or 0.0)
    mv = 0.0
    for sym, pos in positions.items():
        qty = float(pos.get("qty") or 0.0)
        if qty <= 0:
            continue
        mv += qty * float(price_map.get(sym, pos.get("avg_cost") or 0.0))
    return cash + mv


def _strategy_timeframe(strategy_def: Any) -> str:
    meta = getattr(strategy_def, "meta", None) or {}
    tfs = meta.get("timeframes") or ["1d"]
    if "1d" in tfs:
        return "1d"
    return "1m" if "1m" in tfs else "1d"


def run_for_date(
    data_dir: Path,
    repo: Any,
    strategy_engine: Any,
    trade_date: date,
    *,
    mode: str = "close",
    live_df: Any = None,
    account_ids: list[str] | None = None,
    force: bool = False,
    switch_next_open_to_market: bool = False,
) -> dict[str, Any]:
    """按指定交易日执行策略模拟账户自动选股、风控与建仓/平仓。"""
    data_dir = Path(data_dir)
    day_str = trade_date.isoformat()
    summary: dict[str, Any] = {
        "trade_date": day_str,
        "mode": mode,
        "evaluated": 0,
        "buys": 0,
        "sells": 0,
        "pending": 0,
        "fills": [],
        "accounts": [],
    }
    if strategy_engine is None:
        return summary

    tracked = _resolve_tracked_accounts(data_dir, account_ids=account_ids)
    if not tracked:
        return summary

    # 可选: 一键将选中账户的 next_open 策略规则升级为当日即时/尾盘成交 (market)
    if switch_next_open_to_market:
        upgraded: list[tuple[str, str, dict[str, Any]]] = []
        for acc_id, sid, rule in tracked:
            rid = str(rule.get("id") or "")
            if (rule.get("order_type") == "next_open" or rule.get("entry_fill") == "open_t+1" or rule.get("exit_fill") == "open_t+1") and rid.startswith("arule_"):
                updated = paper_auto.update_auto_rule(
                    data_dir,
                    rid,
                    {"order_type": "market", "entry_fill": "market", "exit_fill": "market"},
                    account_id=acc_id,
                )
                if updated is not None:
                    rule = updated
            upgraded.append((acc_id, sid, rule))
        tracked = upgraded

    # 过滤掉当日已完成收盘定版且未 force 的账户
    pending_accounts: list[tuple[str, str, dict[str, Any], Any]] = []
    for acc_id, sid, rule in tracked:
        state = load_sync_state(data_dir, acc_id)
        if not force and state and state.get("last_run_date") == day_str and state.get("last_run_mode") == "close":
            continue
        try:
            strat_def = strategy_engine.get(sid)
        except ValueError:
            logger.debug("paper strategy runner: unknown strategy %s for %s", sid, acc_id)
            continue
        if strat_def.meta.get("research_only"):
            continue
        pending_accounts.append((acc_id, sid, rule, strat_def))

    if not pending_accounts:
        return summary

    from app.services.screener import ScreenerService

    screener = ScreenerService(repo)
    daily_sids = sorted({sid for _, sid, _, sd in pending_accounts if _strategy_timeframe(sd) == "1d"})
    minute_sids = sorted({sid for _, sid, _, sd in pending_accounts if _strategy_timeframe(sd) == "1m"})

    strategy_results: dict[str, Any] = {}
    price_map: dict[str, float] = {}

    if daily_sids:
        try:
            context = screener.build_strategy_context(
                strategy_engine,
                trade_date,
                daily_sids,
                timeframe="1d",
                current=live_df,
            )
            price_map.update(_price_map_from_frame(context.current))
            for sid in daily_sids:
                try:
                    strategy_results[sid] = strategy_engine.run(sid, context)
                except Exception as exc:  # noqa: BLE001 — 单策略失败不影响其他账户
                    logger.warning("paper strategy runner failed %s on %s: %s", sid, day_str, exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("paper strategy runner build 1d context failed on %s: %s", day_str, exc)

    if minute_sids:
        try:
            m_ctx = screener.build_strategy_context(
                strategy_engine,
                trade_date,
                minute_sids,
                timeframe="1m",
                local_only=True,
            )
            for k, v in _price_map_from_frame(m_ctx.current).items():
                price_map.setdefault(k, v)
            for sid in minute_sids:
                try:
                    strategy_results[sid] = strategy_engine.run(sid, m_ctx)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("paper strategy runner minute %s failed on %s: %s", sid, day_str, exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("paper strategy runner build 1m context skipped on %s: %s", day_str, exc)

    now_dt = cn_now()
    order_ts = now_dt.isoformat() if mode in ("intraday", "tail") else f"{day_str}T14:55:00+08:00"
    in_tail_or_close = mode in ("tail", "close") or now_dt.time() >= _TAIL_START
    prev_regime_state = _load_prev_regime_state(data_dir, trade_date)

    for acc_id, sid, rule, strat_def in pending_accounts:
        result = strategy_results.get(sid)
        if result is None:
            continue
        prev_state = load_sync_state(data_dir, acc_id) or {}
        peak_prices: dict[str, float] = {
            str(k): float(v)
            for k, v in (prev_state.get("peak_prices") or {}).items()
            if isinstance(v, (int, float)) and v > 0
        }
        acc_buys = 0
        acc_sells = 0
        acc_pending = 0
        acc_error: str | None = None

        try:
            risk = _effective_risk(data_dir, strat_def, rule)
            positions = paper.load_positions(data_dir, acc_id)
            for sym, pos in positions.items():
                if pos.get("qty", 0) <= 0:
                    peak_prices.pop(sym, None)
                    continue
                if sym not in price_map:
                    bar = paper.read_daily_bar(data_dir, sym, pos.get("asset_type", "stock"), day_str)
                    if bar and bar.get("close", 0) > 0:
                        price_map[sym] = float(bar["close"])
                px = price_map.get(sym)
                if px and px > 0:
                    peak_prices[sym] = max(peak_prices.get(sym, px), px)

            existing_orders = paper.load_orders(data_dir, acc_id)
            existing_sources = {str(o.get("source") or "") for o in existing_orders}
            traded_today = {
                str(o.get("symbol") or "")
                for o in existing_orders
                if str(o.get("source") or "").startswith(f"auto_sync:{day_str}:{sid}:")
                and o.get("status") in ("filled", "pending")
            }
            exit_signal_set = {str(h.get("symbol") or "") for h in (result.exit_signal_hits or []) if h.get("symbol")}
            fallback_order_type = str(rule.get("order_type") or "next_open")
            fallback_fill = paper_auto._ORDER_TYPE_TO_FILL.get(fallback_order_type, "open_t+1")
            entry_fill = str(rule.get("entry_fill") or fallback_fill)
            exit_fill = str(rule.get("exit_fill") or fallback_fill)
            side_cfg = str(rule.get("side") or "auto")
            entry_immediate = entry_fill in ("market", "close_t")
            exit_immediate = exit_fill in ("market", "close_t")
            entry_exec_type = "close" if (entry_fill == "close_t" or mode == "close") else "market"
            exit_exec_type = "close" if (exit_fill == "close_t" or mode == "close") else "market"

            # Step A: 出场 (严格遵守 T+1; 市场环境门控不拦截卖出)
            allow_exit_now = side_cfg in ("auto", "sell")
            if allow_exit_now and exit_fill == "close_t" and mode == "intraday" and not in_tail_or_close:
                allow_exit_now = False
            if allow_exit_now:
                for sym, pos in sorted(positions.items()):
                    if pos.get("qty", 0) <= 0:
                        continue
                    avail = paper._available_of(pos, day_str)
                    if avail <= 0:
                        continue
                    px = price_map.get(sym)
                    if not px or px <= 0:
                        continue
                    reason = _check_exit_reason(
                        sym, pos, px, peak_prices.get(sym, px), risk, exit_signal_set, day_str
                    )
                    if reason is None:
                        continue
                    source = f"auto_sync:{day_str}:{sid}:sell:{sym}"
                    if source in existing_sources:
                        continue
                    if exit_immediate:
                        order, fill, err = paper.execute_order_on_day(
                            data_dir,
                            sym,
                            "sell",
                            day=day_str,
                            raw_price=px,
                            account_id=acc_id,
                            qty=avail,
                            order_type=exit_exec_type,
                            asset_type=pos.get("asset_type", "stock"),
                            source=source,
                            created_at=order_ts,
                        )
                        if fill is not None:
                            acc_sells += 1
                            summary["sells"] += 1
                            summary["fills"].append({"account": acc_id, "fill": fill})
                            existing_sources.add(source)
                            traded_today.add(sym)
                            peak_prices.pop(sym, None)
                        elif err:
                            logger.debug("paper sync sell skipped %s %s: %s", acc_id, sym, err)
                    else:
                        order, err = paper.create_order(
                            data_dir,
                            sym,
                            "sell",
                            account_id=acc_id,
                            qty=avail,
                            order_type="next_open",
                            ref_price=px,
                            source=source,
                        )
                        if order is not None:
                            acc_pending += 1
                            summary["pending"] += 1
                            existing_sources.add(source)
                            traded_today.add(sym)

            # Step B: 入场 (按策略评分降序, 无 _batch 截断; 应用 T-1 市场环境门控)
            allow_entry = side_cfg in ("auto", "buy")
            if allow_entry:
                allowed_states: tuple[str, ...] | None = None
                meta_info = getattr(strat_def, "meta", None) or {}
                if rule.get("match_regime_label") is True:
                    allowed_states = _STYLE_STATES.get(str(meta_info.get("regime_label") or ""))
                elif isinstance(rule.get("regime_filter"), dict) and rule["regime_filter"].get("states"):
                    allowed_states = tuple(rule["regime_filter"]["states"])
                elif rule.get("regime_filter") is None and meta_info.get("backtest_regime_states"):
                    allowed_states = tuple(meta_info["backtest_regime_states"])
                if allowed_states and prev_regime_state is not None and prev_regime_state not in allowed_states:
                    allow_entry = False

            if (
                allow_entry
                and mode == "intraday"
                and not in_tail_or_close
                and (is_tail_strategy(strat_def) or entry_fill == "close_t")
            ):
                allow_entry = False

            if allow_entry:
                positions = paper.load_positions(data_dir, acc_id)
                acc = paper.get_account(data_dir, acc_id)
                if acc is not None:
                    orders_now = paper.load_orders(data_dir, acc_id)
                    used_slots = {s for s, p in positions.items() if p.get("qty", 0) > 0}
                    used_slots.update(
                        str(o["symbol"]) for o in orders_now if o.get("status") == "pending" and o.get("side") == "buy"
                    )
                    used_slots.update(traded_today)
                    max_positions = int(rule.get("max_positions", 0) or 0)
                    cooldown_days = int(rule.get("cooldown_days", 0) or 0)
                    size_mode = str(rule.get("size_mode") or "pct_equity")
                    size_value = float(rule.get("size_value") or 20.0)
                    position_sizing = str(rule.get("position_sizing") or size_mode)
                    max_exposure_pct = float(rule.get("max_exposure_pct") or 1.0)
                    available_cash = float(acc.get("cash") or 0.0)
                    equity = _account_equity(acc, positions, price_map)
                    held_mv = sum(
                        float(p.get("qty") or 0.0) * float(price_map.get(s, p.get("avg_cost") or 0.0))
                        for s, p in positions.items()
                        if p.get("qty", 0) > 0
                    )
                    pending_buy_mv = sum(
                        float(o.get("qty") or 0.0) * float(o.get("ref_price") or price_map.get(str(o.get("symbol") or ""), 0.0))
                        for o in orders_now
                        if o.get("status") == "pending" and o.get("side") == "buy"
                    )
                    remaining_exposure = max(0.0, equity * max_exposure_pct - (held_mv + pending_buy_mv))

                    # 预筛符合冷却与去重条件的候选 (不预先按 open_slots 截断, 以便涨停拒单时自动顺延)
                    eligible_candidates: list[tuple[str, float, float]] = []
                    seen_candidates = set(used_slots)
                    open_slots = (max_positions - len(used_slots)) if max_positions > 0 else None
                    for row in result.rows or []:
                        sym = str(row.get("symbol") or "").strip()
                        if not sym or sym in seen_candidates or sym in exit_signal_set:
                            continue
                        if _in_any_cooldown(data_dir, acc_id, sym, cooldown_days, trade_date):
                            continue
                        raw_px = row.get("raw_close")
                        px = float(raw_px) if raw_px is not None and float(raw_px) > 0 else price_map.get(sym, 0.0)
                        if px <= 0:
                            continue
                        raw_score = row.get("score")
                        score_val = float(raw_score) if isinstance(raw_score, (int, float)) and raw_score > 0 else 0.0
                        eligible_candidates.append((sym, px, score_val))
                        seen_candidates.add(sym)

                    weight_basis = eligible_candidates[:open_slots] if open_slots is not None else eligible_candidates
                    total_score = sum(s for _, _, s in weight_basis)
                    budget_pool = min(remaining_exposure, available_cash * 0.995)

                    for sym, px, score_val in eligible_candidates:
                        if max_positions > 0 and len(used_slots) >= max_positions:
                            break
                        if remaining_exposure <= 0 or available_cash <= 0:
                            break
                        if position_sizing == "fixed_amount":
                            target_amt = size_value
                        elif position_sizing == "equal":
                            if max_positions > 0:
                                target_amt = equity * max_exposure_pct / max_positions
                            else:
                                target_amt = equity * size_value / 100.0
                        elif position_sizing == "score_weight":
                            if total_score > 0 and score_val > 0:
                                target_amt = budget_pool * (score_val / total_score)
                            elif weight_basis:
                                target_amt = budget_pool / len(weight_basis)
                            else:
                                target_amt = 0.0
                        else:  # pct_equity
                            target_amt = equity * size_value / 100.0
                        target_amt = min(target_amt, remaining_exposure, available_cash * 0.995)
                        qty = paper.qty_from_amount(target_amt, px)
                        if qty <= 0:
                            continue
                        source = f"auto_sync:{day_str}:{sid}:buy:{sym}"
                        if source in existing_sources:
                            continue
                        if entry_immediate:
                            order, fill, err = paper.execute_order_on_day(
                                data_dir,
                                sym,
                                "buy",
                                day=day_str,
                                raw_price=px,
                                account_id=acc_id,
                                qty=qty,
                                order_type=entry_exec_type,
                                source=source,
                                created_at=order_ts,
                            )
                            if fill is not None:
                                acc_buys += 1
                                summary["buys"] += 1
                                summary["fills"].append({"account": acc_id, "fill": fill})
                                existing_sources.add(source)
                                used_slots.add(sym)
                                peak_prices[sym] = float(fill["price"])
                                spent = float(fill["qty"]) * float(fill["price"])
                                remaining_exposure = max(0.0, remaining_exposure - spent)
                                refreshed_acc = paper.get_account(data_dir, acc_id)
                                available_cash = float(refreshed_acc["cash"]) if refreshed_acc else available_cash
                            elif err:
                                logger.debug("paper sync buy skipped %s %s: %s", acc_id, sym, err)
                        else:
                            order, err = paper.create_order(
                                data_dir,
                                sym,
                                "buy",
                                account_id=acc_id,
                                qty=qty,
                                order_type="next_open",
                                ref_price=px,
                                source=source,
                            )
                            if order is not None:
                                acc_pending += 1
                                summary["pending"] += 1
                                existing_sources.add(source)
                                used_slots.add(sym)
                                est_cost = qty * px
                                remaining_exposure = max(0.0, remaining_exposure - est_cost)
                                available_cash = max(0.0, available_cash - est_cost)

            # Step C: 收盘模式定版当日净值
            if mode == "close":
                nav = paper.daily_nav(data_dir, day_str, price_map=price_map, account_id=acc_id)
                if nav is not None:
                    benchmark = paper._index_close(data_dir, day_str)
                    if benchmark is not None:
                        nav["benchmark_close"] = benchmark
                    paper._write_nav_line(data_dir, day_str, nav, acc_id)
        except Exception as exc:  # noqa: BLE001 — 单账户故障不拖垮其他账户
            acc_error = str(exc)
            logger.warning("paper strategy runner account %s failed: %s", acc_id, exc)

        state = {
            "last_run_date": day_str,
            "last_run_at": cn_now().isoformat(),
            "last_run_mode": mode,
            "strategy_id": sid,
            "last_signal_count": len(result.rows or []),
            "last_buy_count": acc_buys,
            "last_sell_count": acc_sells,
            "last_pending_count": acc_pending,
            "last_picks": [str(r.get("symbol") or "") for r in (result.rows or [])[:5] if r.get("symbol")],
            "peak_prices": peak_prices,
            "last_error": acc_error,
        }
        save_sync_state(data_dir, acc_id, state)
        summary["evaluated"] += 1
        summary["accounts"].append({
            "account": acc_id,
            "strategy_id": sid,
            "signals": state["last_signal_count"],
            "buys": acc_buys,
            "sells": acc_sells,
            "pending": acc_pending,
            "error": acc_error,
        })

    return summary


def tick_intraday(
    data_dir: Path,
    repo: Any,
    strategy_engine: Any,
    enriched_today: Any,
    enriched_date: date,
) -> list[dict[str, Any]]:
    """盘中/尾盘限频触发器: 14:30 前 60s, 14:30 后尾盘 30s。返回成交事件列表。"""
    global _LAST_INTRADAY_TS
    if strategy_engine is None or enriched_today is None:
        return []
    now_dt = cn_now()
    mode = "tail" if now_dt.time() >= _TAIL_START else "intraday"
    interval = _TAIL_MIN_INTERVAL_S if mode == "tail" else _INTRADAY_MIN_INTERVAL_S
    now_mono = _time_mod.monotonic()
    with _INTRADAY_LOCK:
        if now_mono - _LAST_INTRADAY_TS < interval:
            return []
        _LAST_INTRADAY_TS = now_mono
    summary = run_for_date(
        Path(data_dir),
        repo,
        strategy_engine,
        enriched_date,
        mode=mode,
        live_df=enriched_today,
    )
    return [paper._fill_event(item["fill"], item["account"]) for item in summary.get("fills") or []]


def run_catchup_if_needed(
    data_dir: Path,
    repo: Any,
    strategy_engine: Any,
) -> dict[str, Any] | None:
    """启动预热后补跑: 仅针对从未运行过的账户, 或今日 15:00 后未完成当日跟踪的账户。"""
    if strategy_engine is None or repo is None:
        return None
    latest = repo.latest_enriched_date("stock")
    if latest is None:
        return None
    latest_str = latest.isoformat()
    today = cn_today()
    after_close = latest == today and cn_now().time() >= time(15, 0)
    stale_ids: list[str] = []
    for acc_id, _sid, _rule in _resolve_tracked_accounts(Path(data_dir)):
        state = load_sync_state(Path(data_dir), acc_id)
        if state is None or (after_close and state.get("last_run_date") != latest_str):
            stale_ids.append(acc_id)
    if not stale_ids:
        return None
    logger.info("paper strategy catchup: %d accounts on %s", len(stale_ids), latest_str)
    return run_for_date(
        Path(data_dir),
        repo,
        strategy_engine,
        latest,
        mode="close",
        account_ids=stale_ids,
    )
