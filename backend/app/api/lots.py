"""批次登记 API — 薄"批次"页 (持仓提醒), 只做胶水, 不含会计语义。

映射/校验/持久化在 strategy.lots 域; 写完派生规则后复用 monitor_rules 的 _sync_engine 同步引擎。
"""
from __future__ import annotations

import base64
import logging
import secrets
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.market_time import cn_today
from app.strategy import lots as lots_domain
from app.strategy import monitor_rules

router = APIRouter(prefix="/api/lots", tags=["lots"])

# 批次 + 派生规则 + 引擎重载的跨请求互斥; 规则全部校验通过才落盘, 避免半成品 (镜像 watchlist 服务层)。
_write_lock = threading.Lock()


def _data_dir(request: Request) -> Path:
    return request.app.state.repo.store.data_dir


def _resolve_asset_type(request: Request, symbol: str) -> str:
    """按 symbol 解析资产类型 (stock/etf); 解析失败默认 stock (fail-safe)。"""
    repo = getattr(request.app.state, "repo", None)
    try:
        return repo.resolve_asset_type(symbol) if repo is not None else "stock"
    except Exception:
        # 回退为 stock 会让 etf 批次的止盈止损规则落入错误的监控轮, 必须留痕排查
        logging.getLogger(__name__).warning(
            "resolve_asset_type failed for %s, falling back to stock", symbol, exc_info=True
        )
        return "stock"


class LotModel(BaseModel):
    id: str | None = None
    symbol: str
    account: str | None = None
    qty: float = 0
    cost_price: float = 0
    buy_date: str | None = None
    target_pct: float = 0
    stop_pct: float = 0
    trailing_stop_pct: float = 0
    breakeven_trigger_pct: float = 0
    peak_price: float | None = None
    remind_date: str | None = None
    lead_days: int = 1


def _reload_engine(request: Request) -> None:
    """批次规则保存/删除后重载引擎 — 复用监控规则 API 的共享重载 (含指数纠正)。"""
    from app.api.monitor_rules import _sync_engine

    _sync_engine(request)


def sync_lot(request: Request, lot: dict) -> None:
    """写批次文件 + 同步其两条派生监控规则 + 重载引擎。

    派生规则继承用户默认推送渠道 (webhook_default_channels), 否则批次告警会静默只走应用内。
    """
    from app.services import preferences

    data_dir = _data_dir(request)
    with _write_lock:
        default_channels = preferences.get_webhook_default_channels()
        # ETF/指数等资产类型解析 (止盈止损价格规则须走对应资产监控轮才会触发)
        asset_type = _resolve_asset_type(request, lot["symbol"])
        price_rule, date_rule = lots_domain.lot_to_rules(lot)
        rules_to_write: list[dict] = []
        rules_to_delete: list[str] = []
        for rid, rule in ((f"{lot['id']}_p", price_rule), (f"{lot['id']}_d", date_rule)):
            if rule is None:
                rules_to_delete.append(rid)
                continue
            rule["asset_type"] = asset_type
            rule.setdefault("webhook_channels", list(default_channels))
            # 保留旧 created_at, 避免编辑批次后派生规则在监控中心列表跳位
            existing = monitor_rules.load_one(data_dir, rid)
            if existing and existing.get("created_at"):
                rule["created_at"] = existing["created_at"]
            try:
                monitor_rules.validate(rule)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
            rules_to_write.append(monitor_rules.normalize(rule))
        lots_domain.save_one(data_dir, lot)
        for rid in rules_to_delete:
            monitor_rules.delete_one(data_dir, rid)
        for rule in rules_to_write:
            monitor_rules.save_one(data_dir, rule)
    _reload_engine(request)


@router.get("")
def list_lots(request: Request):
    return {"lots": lots_domain.load_all(_data_dir(request))}


@router.post("")
def upsert_lot(lot_in: LotModel, request: Request):
    """新建/更新一个批次。id 缺省时服务端生成 (紧凑, 保证 {id}_p/_d 规则 id ≤ 40 字符)。"""
    lot = lot_in.model_dump()
    if not lot.get("id"):
        lot["id"] = f"lot_{int(time.time() * 1000):x}_{secrets.token_hex(2)}"
    try:
        lots_domain.validate_lot(lot)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    lot = lots_domain.normalize_lot(lot)
    sync_lot(request, lot)
    return {"ok": True, "lot": lot}


class CloseLotModel(BaseModel):
    sell_qty: float = Field(..., gt=0)
    sell_price: float = Field(..., gt=0)
    sell_date: str | None = None
    fees: float = Field(default=0.0, ge=0)
    note: str = ""
    strategy_tag: str = ""
    behavior_tags: list[str] = Field(default_factory=list)


class ImportBrokerCsvModel(BaseModel):
    content_text: str | None = None
    content_base64: str | None = None
    account: str | None = None
    default_stop_pct: float = Field(default=5.0, ge=0, lt=100)
    attach_default_stop: bool = True
    dry_run: bool = True


def _known_symbols(request: Request) -> set[str]:
    repo = getattr(request.app.state, "repo", None)
    if repo is None:
        return set()
    try:
        df = repo.load_instruments()
        if df is not None and not df.is_empty() and "symbol" in df.columns:
            return set(df["symbol"].to_list())
    except Exception:  # noqa: BLE001
        return set()
    return set()


def _sync_lot_rules_unlocked(request: Request, data_dir: Path, lot: dict, default_channels: list[str]) -> None:
    asset_type = _resolve_asset_type(request, lot["symbol"])
    price_rule, date_rule = lots_domain.lot_to_rules(lot)
    rules_to_write: list[dict] = []
    rules_to_delete: list[str] = []
    for rid, rule in ((f"{lot['id']}_p", price_rule), (f"{lot['id']}_d", date_rule)):
        if rule is None:
            rules_to_delete.append(rid)
            continue
        rule["asset_type"] = asset_type
        rule.setdefault("webhook_channels", list(default_channels))
        existing = monitor_rules.load_one(data_dir, rid)
        if existing and existing.get("created_at"):
            rule["created_at"] = existing["created_at"]
        try:
            monitor_rules.validate(rule)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        rules_to_write.append(monitor_rules.normalize(rule))
    lots_domain.save_one(data_dir, lot)
    for rid in rules_to_delete:
        monitor_rules.delete_one(data_dir, rid)
    for rule in rules_to_write:
        monitor_rules.save_one(data_dir, rule)


@router.get("/closed")
def list_closed_trades(
    request: Request,
    account: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
):
    trades = lots_domain.load_closed_trades(_data_dir(request))
    if account:
        acc_clean = account.strip()
        trades = [t for t in trades if (t.get("account") or lots_domain.DEFAULT_ACCOUNT) == acc_clean]
    if symbol:
        sym_clean = symbol.strip().upper()
        trades = [t for t in trades if (t.get("symbol") or "").upper() == sym_clean]
    if start:
        trades = [t for t in trades if (t.get("sell_date") or "") >= start]
    if end:
        trades = [t for t in trades if (t.get("sell_date") or "") <= end]
    trades.sort(key=lambda t: (t.get("sell_date") or "", t.get("closed_at") or ""), reverse=True)
    return {"trades": trades, "summary": lots_domain.summarize_closed_trades(trades)}


@router.delete("/closed/{trade_id}")
def remove_closed_trade(trade_id: str, request: Request):
    deleted = lots_domain.delete_closed_trade(_data_dir(request), trade_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="未找到该平仓记录")
    return {"ok": True}


@router.post("/{lot_id}/close")
def close_lot(lot_id: str, body: CloseLotModel, request: Request):
    """部分减仓或全部平仓并归档到已平仓台账 (closed_trades.json)。"""
    from app.services import preferences

    if not monitor_rules.ID_RE.match(lot_id):
        raise HTTPException(status_code=400, detail="批次 id 非法")
    data_dir = _data_dir(request)
    sell_date = (body.sell_date or "").strip() or cn_today().isoformat()
    remaining_lot: dict | None = None

    with _write_lock:
        all_lots = lots_domain.load_all(data_dir)
        target = next((lt for lt in all_lots if lt.get("id") == lot_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail="未找到对应持仓批次")
        cur_qty = float(target.get("qty") or 0)
        if cur_qty <= 0:
            raise HTTPException(status_code=400, detail="该批次数量为 0，无法减仓/平仓")
        if body.sell_qty > cur_qty + 1e-6:
            raise HTTPException(status_code=400, detail=f"卖出数量 ({body.sell_qty:g}) 超过当前持仓 ({cur_qty:g})")

        close_qty = min(float(body.sell_qty), cur_qty)
        closed_rec = lots_domain.compute_closed_trade(
            lot_id=lot_id,
            symbol=target["symbol"],
            account=target.get("account") or lots_domain.DEFAULT_ACCOUNT,
            qty=close_qty,
            buy_price=float(target.get("cost_price") or 0) or None,
            sell_price=body.sell_price,
            buy_date=target.get("buy_date"),
            sell_date=sell_date,
            fees=body.fees,
            stop_pct=float(target.get("stop_pct") or 0) or None,
            source="manual",
            note=body.note,
            strategy_tag=body.strategy_tag,
            behavior_tags=body.behavior_tags,
        )

        rem_qty = round(cur_qty - close_qty, 4)
        if rem_qty <= 1e-6:
            lots_domain.delete_one(data_dir, lot_id)
            monitor_rules.delete_one(data_dir, f"{lot_id}_p")
            monitor_rules.delete_one(data_dir, f"{lot_id}_d")
            remaining_lot = None
        else:
            updated = dict(target)
            updated["qty"] = rem_qty
            default_channels = preferences.get_webhook_default_channels()
            _sync_lot_rules_unlocked(request, data_dir, updated, default_channels)
            remaining_lot = updated

        lots_domain.append_closed_trades(data_dir, [closed_rec])

    _reload_engine(request)
    return {"ok": True, "closed_trade": closed_rec, "remaining_lot": remaining_lot}


@router.post("/import-csv")
def import_broker_csv(body: ImportBrokerCsvModel, request: Request):
    """同花顺 (THS) 优先的券商交割单 CSV/TSV 预览与原子导入。"""
    from app.services import preferences

    if body.content_base64:
        try:
            raw_bytes = base64.b64decode(body.content_base64)
        except Exception as err:
            raise HTTPException(status_code=400, detail="交割单 base64 内容无效") from err
    elif body.content_text:
        raw_bytes = body.content_text.encode("utf-8")
    else:
        raise HTTPException(status_code=400, detail="请上传交割单文件或粘贴内容")

    data_dir = _data_dir(request)
    existing_refs = lots_domain.load_import_refs(data_dir)
    known = _known_symbols(request)
    try:
        parsed = lots_domain.parse_broker_csv(
            raw_bytes,
            existing_refs=existing_refs,
            known_symbols=known,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    if body.dry_run:
        return {"ok": True, "dry_run": True, **parsed}

    target_account = (body.account or "").strip() or lots_domain.DEFAULT_ACCOUNT
    active_rows = [r for r in parsed["rows"] if not r.get("duplicate")]
    # 按成交日期正序执行 FIFO 配对
    active_rows.sort(key=lambda r: (r.get("date") or "0000-00-00", r.get("row") or 0))

    created_lots = 0
    closed_records: list[dict] = []
    unmatched_sells = 0
    new_refs: set[str] = set()
    dirty_engine = False

    with _write_lock:
        default_channels = preferences.get_webhook_default_channels()
        open_lots = [
            lt for lt in lots_domain.load_all(data_dir)
            if ((lt.get("account") or "").strip() or lots_domain.DEFAULT_ACCOUNT) == target_account
        ]
        # 按买入日期升序排列用于 FIFO 扣减
        open_lots.sort(key=lambda lt: (lt.get("buy_date") or "0000-00-00", lt.get("created_at") or ""))

        for row in active_rows:
            sym = row["symbol"]
            qty = float(row["qty"])
            price = float(row["price"])
            fees = float(row.get("fees") or 0.0)
            trade_date = row.get("date") or cn_today().isoformat()
            name = row.get("name") or sym

            if row["side"] == "buy":
                lot_id = f"lot_{int(time.time() * 1000):x}_{secrets.token_hex(2)}"
                stop_pct = float(body.default_stop_pct) if body.attach_default_stop else 0.0
                lot = lots_domain.normalize_lot({
                    "id": lot_id,
                    "symbol": sym,
                    "account": target_account,
                    "qty": qty,
                    "cost_price": price,
                    "buy_date": trade_date,
                    "target_pct": 0,
                    "stop_pct": stop_pct,
                    "lead_days": 1,
                })
                _sync_lot_rules_unlocked(request, data_dir, lot, default_channels)
                open_lots.append(lot)
                created_lots += 1
                dirty_engine = True
            else:
                # 卖出 FIFO 核销同账户同标的历史批次
                rem = qty
                candidates = [lt for lt in open_lots if lt.get("symbol") == sym and float(lt.get("qty") or 0) > 0]
                for lt in candidates:
                    if rem <= 1e-6:
                        break
                    avail = float(lt.get("qty") or 0)
                    take = min(avail, rem)
                    fee_share = round(fees * (take / qty), 2) if qty > 0 else 0.0
                    rec = lots_domain.compute_closed_trade(
                        lot_id=lt["id"],
                        symbol=sym,
                        name=name,
                        account=target_account,
                        qty=take,
                        buy_price=float(lt.get("cost_price") or 0) or None,
                        sell_price=price,
                        buy_date=lt.get("buy_date"),
                        sell_date=trade_date,
                        fees=fee_share,
                        stop_pct=float(lt.get("stop_pct") or 0) or None,
                        source="csv_import",
                        note=f"交割单导入 ({parsed['broker_hint']})",
                    )
                    closed_records.append(rec)
                    new_qty = round(avail - take, 4)
                    if new_qty <= 1e-6:
                        lt["qty"] = 0
                        lots_domain.delete_one(data_dir, lt["id"])
                        monitor_rules.delete_one(data_dir, f"{lt['id']}_p")
                        monitor_rules.delete_one(data_dir, f"{lt['id']}_d")
                    else:
                        lt["qty"] = new_qty
                        _sync_lot_rules_unlocked(request, data_dir, lt, default_channels)
                    rem = round(rem - take, 4)
                    dirty_engine = True

                if rem > 1e-6:
                    # 无匹配买入批次时透明留痕, 不伪造买入成本或盈亏
                    fee_share = round(fees * (rem / qty), 2) if qty > 0 else 0.0
                    rec = lots_domain.compute_closed_trade(
                        lot_id=None,
                        symbol=sym,
                        name=name,
                        account=target_account,
                        qty=rem,
                        buy_price=None,
                        sell_price=price,
                        buy_date=None,
                        sell_date=trade_date,
                        fees=fee_share,
                        source="csv_import",
                        note="未匹配到历史买入批次",
                    )
                    closed_records.append(rec)
                    unmatched_sells += 1

            new_refs.add(row["fingerprint"])

        if closed_records:
            lots_domain.append_closed_trades(data_dir, closed_records)
        if new_refs:
            lots_domain.save_import_refs(data_dir, new_refs)

    if dirty_engine:
        _reload_engine(request)

    return {
        "ok": True,
        "dry_run": False,
        "broker_hint": parsed["broker_hint"],
        "encoding": parsed["encoding"],
        "created_lots": created_lots,
        "closed_count": len(closed_records),
        "unmatched_sells": unmatched_sells,
        "duplicate_count": parsed["duplicate_count"],
        "skipped_count": parsed["skipped_count"],
        "warnings": parsed["warnings"],
    }


@router.delete("/{lot_id}")
def delete_lot(lot_id: str, request: Request):
    if not monitor_rules.ID_RE.match(lot_id):
        raise HTTPException(status_code=400, detail="批次 id 非法")
    data_dir = _data_dir(request)
    with _write_lock:
        deleted = lots_domain.delete_one(data_dir, lot_id)
        # 两条派生规则都要删 (用 or 会短路跳过第二条)
        deleted_p = monitor_rules.delete_one(data_dir, f"{lot_id}_p")
        deleted_d = monitor_rules.delete_one(data_dir, f"{lot_id}_d")
    if deleted or deleted_p or deleted_d:
        _reload_engine(request)
    return {"ok": True}
