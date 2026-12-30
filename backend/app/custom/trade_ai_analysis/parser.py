"""Sandbox broker CSV parser, FIFO trade pairing, and LLM privacy sanitizer."""
from __future__ import annotations

import base64
import copy
import re
import secrets
import time
from datetime import date as _date
from pathlib import Path
from typing import Any

from app.market_time import cn_today
from app.strategy import lots as lots_domain

from .schemas import (
    ManualTradeInput,
    OpenPositionLot,
    PairedTrade,
    PairMode,
    ParseTradesRequest,
    ParseTradesResponse,
    PrivacyMode,
    UnmatchedSell,
)

_SENSITIVE_DIGIT_RE = re.compile(r"\b\d{8,}\b")
_SENSITIVE_KEY_WORDS = ("资金账号", "客户号", "股东代码", "身份证", "手机号", "电话", "姓名", "账户")


def _clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    text = str(raw).strip()
    text = _SENSITIVE_DIGIT_RE.sub("***", text)
    for kw in _SENSITIVE_KEY_WORDS:
        if kw in text:
            text = re.sub(rf"{kw}\s*[:：]?\s*\S+", f"{kw}:***", text)
    return text


def _calc_calendar_days(buy_date: str | None, sell_date: str | None) -> int | None:
    if not buy_date or not sell_date:
        return None
    try:
        return max(0, (_date.fromisoformat(sell_date) - _date.fromisoformat(buy_date)).days)
    except ValueError:
        return None


def _build_paired_trade(
    *,
    symbol: str,
    name: str,
    account: str,
    buy_date: str | None,
    sell_date: str | None,
    buy_price: float,
    sell_price: float,
    qty: float,
    fees: float,
    source: str,
    note: str = "",
    r_multiple: float | None = None,
) -> PairedTrade:
    clean_qty = round(float(qty), 4)
    clean_buy = round(float(buy_price), 4)
    clean_sell = round(float(sell_price), 4)
    clean_fees = round(max(0.0, float(fees or 0.0)), 2)
    pnl = round((clean_sell - clean_buy) * clean_qty - clean_fees, 2)
    pnl_pct = round((clean_sell - clean_buy) / clean_buy * 100.0, 2) if clean_buy > 0 else None
    return PairedTrade(
        id=f"pt_{int(time.time() * 1000):x}_{secrets.token_hex(3)}",
        symbol=symbol,
        name=name or symbol,
        account=account or lots_domain.DEFAULT_ACCOUNT,
        buy_date=buy_date,
        sell_date=sell_date,
        buy_price=clean_buy,
        sell_price=clean_sell,
        qty=clean_qty,
        fees=clean_fees,
        realized_pnl=pnl,
        realized_pnl_pct=pnl_pct,
        hold_calendar_days=_calc_calendar_days(buy_date, sell_date),
        r_multiple=r_multiple,
        source=source,
        note=_clean_text(note),
    )


def fifo_pair_rows(
    rows: list[dict[str, Any]],
    *,
    pair_mode: PairMode = "round_trip",
    source: str = "csv",
    account: str = "",
) -> tuple[list[PairedTrade], list[OpenPositionLot], list[UnmatchedSell]]:
    """Pure in-memory FIFO matching sorted by (date, row)."""
    ordered = sorted(
        rows,
        key=lambda r: (r.get("date") or "0000-00-00", int(r.get("row") or 0)),
    )
    open_queue: dict[str, list[dict[str, Any]]] = {}
    paired: list[PairedTrade] = []
    unmatched: list[UnmatchedSell] = []

    for row in ordered:
        sym = str(row["symbol"]).strip().upper()
        name = str(row.get("name") or sym).strip()
        qty = float(row["qty"])
        price = float(row["price"])
        fees = max(0.0, float(row.get("fees") or 0.0))
        trade_date = row.get("date") or None
        side = row["side"]
        note = str(row.get("note") or "")

        if side == "buy":
            open_queue.setdefault(sym, []).append({
                "id": f"ol_{int(time.time() * 1000):x}_{secrets.token_hex(3)}",
                "symbol": sym,
                "name": name,
                "account": account or lots_domain.DEFAULT_ACCOUNT,
                "buy_date": trade_date,
                "cost_price": price,
                "qty": qty,
                "orig_qty": qty,
                "fees": fees,
            })
        else:
            rem = qty
            queue = open_queue.setdefault(sym, [])
            while rem > 1e-6 and queue:
                lot = queue[0]
                avail = float(lot["qty"])
                if avail <= 1e-6:
                    queue.pop(0)
                    continue
                take = min(avail, rem)
                buy_fee_share = float(lot["fees"]) * (take / float(lot["orig_qty"])) if float(lot["orig_qty"]) > 0 else 0.0
                sell_fee_share = fees * (take / qty) if qty > 0 else 0.0
                paired.append(
                    _build_paired_trade(
                        symbol=sym,
                        name=name or lot["name"],
                        account=account or lots_domain.DEFAULT_ACCOUNT,
                        buy_date=lot["buy_date"],
                        sell_date=trade_date,
                        buy_price=float(lot["cost_price"]),
                        sell_price=price,
                        qty=take,
                        fees=buy_fee_share + sell_fee_share,
                        source=source,
                        note=note,
                    )
                )
                lot["qty"] = round(avail - take, 4)
                if lot["qty"] <= 1e-6:
                    queue.pop(0)
                rem = round(rem - take, 4)

            if rem > 1e-6:
                sell_fee_share = round(fees * (rem / qty), 2) if qty > 0 else 0.0
                unmatched.append(
                    UnmatchedSell(
                        id=f"us_{int(time.time() * 1000):x}_{secrets.token_hex(3)}",
                        symbol=sym,
                        name=name,
                        sell_date=trade_date,
                        sell_price=round(price, 4),
                        qty=round(rem, 4),
                        fees=sell_fee_share,
                        reason="未匹配到历史买入批次（不伪造买入价与盈亏）",
                    )
                )

    open_lots: list[OpenPositionLot] = []
    for sym_lots in open_queue.values():
        for lot in sym_lots:
            if float(lot["qty"]) > 1e-6:
                buy_fee_rem = float(lot["fees"]) * (float(lot["qty"]) / float(lot["orig_qty"])) if float(lot["orig_qty"]) > 0 else 0.0
                open_lots.append(
                    OpenPositionLot(
                        id=lot["id"],
                        symbol=lot["symbol"],
                        name=lot["name"],
                        account=lot["account"],
                        buy_date=lot["buy_date"],
                        cost_price=round(float(lot["cost_price"]), 4),
                        qty=round(float(lot["qty"]), 4),
                        fees=round(buy_fee_rem, 2),
                    )
                )

    if pair_mode == "swing_merge" and paired:
        paired = _merge_swing_trades(paired)

    paired.sort(key=lambda t: (t.sell_date or "", t.buy_date or "", t.symbol), reverse=True)
    return paired, open_lots, unmatched


def _merge_swing_trades(trades: list[PairedTrade]) -> list[PairedTrade]:
    """Merge paired legs sharing same (symbol, buy_date, sell_date) into one swing row."""
    buckets: dict[tuple[str, str, str], list[PairedTrade]] = {}
    for t in trades:
        key = (t.symbol, t.buy_date or "", t.sell_date or "")
        buckets.setdefault(key, []).append(t)

    merged: list[PairedTrade] = []
    for (_sym, _bd, _sd), items in buckets.items():
        if len(items) == 1:
            merged.append(items[0])
            continue
        total_qty = sum(i.qty for i in items)
        if total_qty <= 0:
            continue
        avg_buy = sum((i.buy_price or 0.0) * i.qty for i in items) / total_qty
        avg_sell = sum((i.sell_price or 0.0) * i.qty for i in items) / total_qty
        total_fees = sum(i.fees for i in items)
        first = items[0]
        merged.append(
            _build_paired_trade(
                symbol=first.symbol,
                name=first.name,
                account=first.account,
                buy_date=first.buy_date,
                sell_date=first.sell_date,
                buy_price=avg_buy,
                sell_price=avg_sell,
                qty=total_qty,
                fees=total_fees,
                source=first.source,
                note=f"归并 {len(items)} 笔分批成交",
            )
        )
    return merged


def _normalize_manual_rows(rows: list[ManualTradeInput], known_symbols: set[str] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(rows, start=1):
        sym = lots_domain._normalize_symbol(r.symbol, known_symbols)
        if not sym:
            raise ValueError(f"第 {idx} 行股票代码无效: {r.symbol}")
        dt = lots_domain._normalize_date_str(r.date)
        if not dt:
            raise ValueError(f"第 {idx} 行日期格式无效: {r.date}")
        out.append({
            "row": idx,
            "date": dt,
            "symbol": sym,
            "name": (r.name or sym).strip(),
            "side": r.side,
            "qty": float(r.qty),
            "price": float(r.price),
            "fees": float(r.fees or 0.0),
            "note": r.note or "",
        })
    return out


_SYMBOL_HEADER_TOKENS = ("证券代码", "股票代码", "代码", "symbol")


def _normalize_whitespace_table_if_needed(raw_bytes: bytes) -> bytes:
    """Convert space-delimited pasted broker tables to TSV when no tab/comma exists."""
    try:
        text, _enc = lots_domain._decode_broker_bytes(raw_bytes)
    except ValueError:
        return raw_bytes
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return raw_bytes
    sample = lines[:10]
    if any(("," in ln or "\t" in ln) for ln in sample):
        return raw_bytes
    has_symbol_header = any(
        any(tok in _SYMBOL_HEADER_TOKENS for tok in re.split(r"\s+", ln.strip()))
        for ln in sample
    )
    if not has_symbol_header:
        return raw_bytes
    normalized = ["\t".join(re.split(r"\s+", ln.strip())) for ln in lines]
    return "\n".join(normalized).encode("utf-8")


def parse_trades_sandbox(
    req: ParseTradesRequest,
    data_dir: Path,
    *,
    known_symbols: set[str] | None = None,
) -> ParseTradesResponse:
    """Parse trades in pure sandbox mode without touching live lots/rules."""
    warnings: list[str] = []

    if req.source == "csv":
        if req.content_base64:
            try:
                raw_bytes = base64.b64decode(req.content_base64)
            except Exception as err:
                raise ValueError("交割单文件 base64 解码失败") from err
        elif req.content_text and req.content_text.strip():
            raw_bytes = req.content_text.encode("utf-8")
        else:
            raise ValueError("请上传交割单 CSV/TSV 文件或粘贴成交文本")

        raw_bytes = _normalize_whitespace_table_if_needed(raw_bytes)
        parsed = lots_domain.parse_broker_csv(
            raw_bytes,
            existing_refs=set(),
            known_symbols=known_symbols,
        )
        active_rows = parsed["rows"]
        seen_fp: set[str] = set()
        dedup_rows: list[dict[str, Any]] = []
        dup_count = 0
        for row in active_rows:
            fp = row.get("fingerprint")
            if fp and fp in seen_fp:
                dup_count += 1
                continue
            if fp:
                seen_fp.add(fp)
            dedup_rows.append(row)

        if req.start_date:
            dedup_rows = [r for r in dedup_rows if not r.get("date") or r["date"] >= req.start_date]
        if req.end_date:
            dedup_rows = [r for r in dedup_rows if not r.get("date") or r["date"] <= req.end_date]

        paired, open_lots, unmatched = fifo_pair_rows(
            dedup_rows,
            pair_mode=req.pair_mode,
            source="csv_sandbox",
            account=(req.account or "").strip() or lots_domain.DEFAULT_ACCOUNT,
        )
        warnings.extend(parsed.get("warnings", []))
        if dup_count > 0:
            warnings.append(f"已自动跳过文件内 {dup_count} 条重复成交记录。")
        if unmatched:
            warnings.append(f"有 {len(unmatched)} 条卖出记录未匹配到买入批次（已单独列示，不伪造盈亏）。")

        return ParseTradesResponse(
            source="csv",
            broker_hint=parsed.get("broker_hint", ""),
            encoding=parsed.get("encoding", ""),
            pair_mode=req.pair_mode,
            paired_trades=paired,
            open_lots=open_lots,
            unmatched_sells=unmatched,
            duplicate_count=dup_count,
            skipped_count=parsed.get("skipped_count", 0),
            skipped=parsed.get("skipped", []),
            warnings=warnings,
            raw_buy_count=sum(1 for r in dedup_rows if r.get("side") == "buy"),
            raw_sell_count=sum(1 for r in dedup_rows if r.get("side") == "sell"),
        )

    if req.source == "closed_trades":
        closed = lots_domain.load_closed_trades(data_dir)
        acc = (req.account or "").strip()
        if acc:
            closed = [t for t in closed if (t.get("account") or lots_domain.DEFAULT_ACCOUNT) == acc]
        if req.start_date:
            closed = [t for t in closed if (t.get("sell_date") or "") >= req.start_date]
        if req.end_date:
            closed = [t for t in closed if (t.get("sell_date") or "") <= req.end_date]

        paired = []
        unmatched = []
        for t in closed:
            bp = t.get("buy_price")
            sp = t.get("sell_price")
            qty = float(t.get("qty") or 0)
            if bp is not None and float(bp) > 0 and sp is not None and float(sp) > 0 and qty > 0:
                paired.append(
                    PairedTrade(
                        id=str(t.get("id") or f"pt_{secrets.token_hex(4)}"),
                        symbol=str(t.get("symbol") or ""),
                        name=str(t.get("name") or t.get("symbol") or ""),
                        account=str(t.get("account") or lots_domain.DEFAULT_ACCOUNT),
                        buy_date=t.get("buy_date"),
                        sell_date=t.get("sell_date"),
                        buy_price=round(float(bp), 4),
                        sell_price=round(float(sp), 4),
                        qty=round(qty, 4),
                        fees=round(float(t.get("fees") or 0.0), 2),
                        realized_pnl=t.get("realized_pnl"),
                        realized_pnl_pct=t.get("realized_pnl_pct"),
                        hold_calendar_days=_calc_calendar_days(t.get("buy_date"), t.get("sell_date")),
                        r_multiple=t.get("r_multiple"),
                        source="closed_trades",
                        note=_clean_text(t.get("note")),
                    )
                )
            elif sp is not None and float(sp) > 0 and qty > 0:
                unmatched.append(
                    UnmatchedSell(
                        id=str(t.get("id") or f"us_{secrets.token_hex(4)}"),
                        symbol=str(t.get("symbol") or ""),
                        name=str(t.get("name") or t.get("symbol") or ""),
                        sell_date=t.get("sell_date"),
                        sell_price=round(float(sp), 4),
                        qty=round(qty, 4),
                        fees=round(float(t.get("fees") or 0.0), 2),
                        reason=_clean_text(t.get("note")) or "未匹配到历史买入批次",
                    )
                )

        if req.pair_mode == "swing_merge" and paired:
            paired = _merge_swing_trades(paired)
        paired.sort(key=lambda t: (t.sell_date or "", t.buy_date or "", t.symbol), reverse=True)

        open_lots = []
        if req.include_open_lots:
            raw_lots = lots_domain.load_all(data_dir)
            if acc:
                raw_lots = [lt for lt in raw_lots if (lt.get("account") or lots_domain.DEFAULT_ACCOUNT) == acc]
            for lt in raw_lots:
                open_lots.append(
                    OpenPositionLot(
                        id=str(lt.get("id") or f"ol_{secrets.token_hex(4)}"),
                        symbol=str(lt.get("symbol") or ""),
                        name=str(lt.get("symbol") or ""),
                        account=str(lt.get("account") or lots_domain.DEFAULT_ACCOUNT),
                        buy_date=lt.get("buy_date"),
                        cost_price=round(float(lt.get("cost_price") or 0.0), 4),
                        qty=round(float(lt.get("qty") or 0.0), 4),
                        fees=0.0,
                    )
                )

        if not paired and not open_lots and not unmatched:
            warnings.append("当前筛选条件下系统平仓台账暂无记录，请切换为上传 CSV/TSV 或手动录入。")

        return ParseTradesResponse(
            source="closed_trades",
            broker_hint="系统已平仓台账",
            encoding="json",
            pair_mode=req.pair_mode,
            paired_trades=paired,
            open_lots=open_lots,
            unmatched_sells=unmatched,
            warnings=warnings,
            raw_buy_count=len(paired) + len(open_lots),
            raw_sell_count=len(paired) + len(unmatched),
        )

    if req.source == "manual":
        if not req.manual_rows:
            raise ValueError("请至少录入一条成交记录")
        norm_rows = _normalize_manual_rows(req.manual_rows, known_symbols)
        paired, open_lots, unmatched = fifo_pair_rows(
            norm_rows,
            pair_mode=req.pair_mode,
            source="manual_sandbox",
            account=(req.account or "").strip() or lots_domain.DEFAULT_ACCOUNT,
        )
        if unmatched:
            warnings.append(f"有 {len(unmatched)} 条卖出记录未匹配到买入批次（已单独列示）。")
        return ParseTradesResponse(
            source="manual",
            broker_hint="手动录入",
            encoding="json",
            pair_mode=req.pair_mode,
            paired_trades=paired,
            open_lots=open_lots,
            unmatched_sells=unmatched,
            warnings=warnings,
            raw_buy_count=sum(1 for r in norm_rows if r["side"] == "buy"),
            raw_sell_count=sum(1 for r in norm_rows if r["side"] == "sell"),
        )

    raise ValueError(f"不支持的导入来源: {req.source}")


def sanitize_for_llm(
    diagnosis: dict[str, Any],
    profile: dict[str, Any],
    *,
    privacy_mode: PrivacyMode = "strict",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Strip sensitive PII/account details before sending context to external LLMs."""
    d_copy = copy.deepcopy(diagnosis or {})
    p_copy = copy.deepcopy(profile or {})

    for key in ("notes", "entry_notes", "exit_notes"):
        if key in p_copy and isinstance(p_copy[key], str):
            p_copy[key] = _clean_text(p_copy[key])
    p_copy.pop("id", None)

    if privacy_mode == "strict":
        p_copy.pop("initial_capital", None)
        summary = d_copy.get("summary")
        if isinstance(summary, dict):
            for money_key in ("total_realized_pnl", "total_fees", "avg_win_yuan", "avg_loss_yuan"):
                summary.pop(money_key, None)

        symbol_map: dict[str, str] = {}

        def _anon_symbol(raw_sym: str) -> str:
            if not raw_sym:
                return ""
            if raw_sym not in symbol_map:
                symbol_map[raw_sym] = f"STOCK_{len(symbol_map) + 1:02d}"
            return symbol_map[raw_sym]

        for list_key in ("top_wins", "top_losses"):
            items = d_copy.get(list_key)
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                anon = _anon_symbol(str(item.get("symbol") or ""))
                item["symbol"] = anon
                item["name"] = anon.replace("STOCK_", "标的")
                for sensitive_key in ("account", "realized_pnl", "fees", "qty", "buy_price", "sell_price"):
                    item.pop(sensitive_key, None)
                if "note" in item:
                    item["note"] = _clean_text(item.get("note"))

        for m in d_copy.get("monthly_breakdown") or []:
            if isinstance(m, dict):
                m.pop("total_pnl", None)
        for rg in d_copy.get("regime_breakdown") or []:
            if isinstance(rg, dict):
                rg.pop("total_pnl", None)
    else:
        for list_key in ("top_wins", "top_losses"):
            for item in d_copy.get(list_key) or []:
                if isinstance(item, dict):
                    item.pop("account", None)
                    if "note" in item:
                        item["note"] = _clean_text(item.get("note"))

    d_copy.pop("aligned_trades", None)
    return d_copy, p_copy


def safe_today_iso() -> str:
    return cn_today().isoformat()
