"""批次登记域 — 薄"批次"页 (持仓提醒): 只生成监控规则, 不做会计。

每行一个买入批次 → 派生两条规则: lot_{id}_p (price 止盈止损) / lot_{id}_d (date 到期提醒)。
记账/加减仓属"交易口径", 不在本模块 (issue #230)。纯函数 + 文件存储 (统一契约 Store,
收口见 app/definitions.py), 不做 API、不做引擎重载。
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import secrets
import time
from datetime import UTC, datetime
from datetime import date as _date
from math import isfinite
from pathlib import Path
from threading import Lock
from typing import Any

from app.definitions import JsonDefinitionStore
from app.strategy import monitor_rules
from app.strategy.monitor import MonitorRuleEngine  # 复用条件文本拼装 (静态方法)

# id 需满足规则 id 同款正则, 且为后缀留位: 派生规则 {id}_p/_d 不得超过 40 字符
_ID = monitor_rules.ID_RE
_MAX_ID_LEN = 40 - 2  # 派生规则 id 后缀 "_p" / "_d"
DEFAULT_ACCOUNT = "默认账户"
_MAX_ACCOUNT_LEN = 40
_revision_lock = Lock()
_revision = 0


def revision() -> int:
    return _revision


def _changed() -> None:
    global _revision
    with _revision_lock:
        _revision += 1


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


# ── 校验与归一化 ────────────────────────────────────────
def validate_lot(lot: dict) -> None:
    """校验批次字段, 非法抛 ValueError (中文信息)。"""
    lot_id = lot.get("id")
    if lot_id is not None and (
        not isinstance(lot_id, str) or not _ID.match(lot_id) or len(lot_id) > _MAX_ID_LEN
    ):
        raise ValueError(f"批次 id 非法 (仅小写字母数字下划线, 且需为派生规则 id 留位): {lot_id!r}")
    if not (lot.get("symbol") or "").strip():
        raise ValueError("symbol 不能为空")
    cost = lot.get("cost_price")
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not isfinite(cost) or cost <= 0:
        raise ValueError("cost_price 必须是正数")
    for key, label in (
        ("qty", "数量"),
        ("target_pct", "止盈%"),
        ("stop_pct", "止损%"),
        ("trailing_stop_pct", "移动止损%"),
        ("breakeven_trigger_pct", "保本触发%"),
    ):
        v = lot.get(key, 0)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v) or v < 0:
            raise ValueError(f"{label} 不能为负数")
    peak = lot.get("peak_price")
    if peak is not None and (isinstance(peak, bool) or not isinstance(peak, (int, float)) or not isfinite(peak) or peak < 0):
        raise ValueError("peak_price 不能为负数")
    lead = lot.get("lead_days", 0)
    if isinstance(lead, bool) or not isinstance(lead, int) or lead < 0:
        raise ValueError("lead_days 必须是非负整数")
    for key, label in (("buy_date", "买入日期"), ("remind_date", "到期日")):
        raw = lot.get(key)
        if raw not in (None, ""):
            try:
                _date.fromisoformat(raw)
            except ValueError:
                raise ValueError(f"{label} 必须是 YYYY-MM-DD: {raw!r}") from None
    if not (
        lot.get("qty", 0) > 0
        or lot.get("target_pct", 0) > 0
        or lot.get("stop_pct", 0) > 0
        or lot.get("trailing_stop_pct", 0) > 0
        or lot.get("breakeven_trigger_pct", 0) > 0
        or lot.get("remind_date")
    ):
        raise ValueError("止盈% / 止损% / 移动止损% / 到期日 至少设置一项 (否则无监控点)")
    account = lot.get("account")
    if account is not None:
        if not isinstance(account, str):
            raise ValueError("account 必须是字符串")
        if len(account.strip()) > _MAX_ACCOUNT_LEN:
            raise ValueError(f"账户名称不能超过 {_MAX_ACCOUNT_LEN} 个字符")


def normalize_lot(lot: dict) -> dict:
    """补全默认字段, 返回规范化后的批次 (不校验)。"""
    d = dict(lot)
    d["symbol"] = (d.get("symbol") or "").strip()
    d["account"] = (d.get("account") or "").strip() or DEFAULT_ACCOUNT
    d.setdefault("qty", 0)
    d.setdefault("cost_price", 0)
    d.setdefault("buy_date", None)
    d.setdefault("target_pct", 0)
    d.setdefault("stop_pct", 0)
    d.setdefault("trailing_stop_pct", 0)
    d.setdefault("breakeven_trigger_pct", 0)
    d.setdefault("peak_price", None)
    d.setdefault("remind_date", None)
    d.setdefault("lead_days", 1)
    d.setdefault("created_at", _now_iso())
    return d


# ── 持久化 (统一契约 Store; normalize_lot 在上方定义) ────
# 只认 lot_*.json — 目录里的其他文件 (误放的导出等) 不进读取面。
_LOT_STORE = JsonDefinitionStore(
    "user_data/lots", glob_pattern="lot_*.json", label="lot", normalize=normalize_lot
)


def load_all(data_dir: Path) -> list[dict]:
    """读取全部批次。损坏的文件被跳过。"""
    return _LOT_STORE.load_all(data_dir)


def save_one(data_dir: Path, lot: dict) -> None:
    _LOT_STORE.save_one(data_dir, lot)
    _changed()


def delete_one(data_dir: Path, lot_id: str) -> bool:
    deleted = _LOT_STORE.delete_one(data_dir, lot_id)
    if deleted:
        _changed()
    return deleted


# ── 批次 → 监控规则 (纯映射) ───────────────────────────
def lot_to_rules(lot: dict) -> tuple[dict | None, dict | None]:
    """批次 → (price 止盈止损规则, date 到期规则); 无对应监控点时返回 None。

    纯映射不做 I/O; 规则 id 派生自批次 id ({lot_id}_p/_d), 保证稳定可级联。
    """
    symbol = lot["symbol"]
    lot_id = lot["id"]
    cost = float(lot["cost_price"])
    target = float(lot.get("target_pct", 0))
    stop = float(lot.get("stop_pct", 0))
    trailing = float(lot.get("trailing_stop_pct", 0) or 0)
    breakeven_trigger = float(lot.get("breakeven_trigger_pct", 0) or 0)
    peak_raw = lot.get("peak_price")
    peak = float(peak_raw) if (peak_raw is not None and float(peak_raw) > 0) else cost
    qty = float(lot.get("qty", 0) or 0)
    qty_text = f" · {qty:g}股" if qty > 0 else ""

    conds: list[dict] = []
    if target > 0:
        conds.append({"field": "close", "op": ">=", "value": round(cost * (1 + target / 100), 4)})

    # 综合静态止损 / 保本止损 / 移动止损 (统一原始价口径, 取最紧防线)
    stop_candidates: list[tuple[float, str]] = []
    if stop > 0:
        stop_candidates.append((round(cost * (1 - stop / 100), 4), f"止损{stop:g}%"))
    if breakeven_trigger > 0 and peak >= cost * (1 + breakeven_trigger / 100):
        stop_candidates.append((round(cost * 1.0015, 4), f"保本止损(触发{breakeven_trigger:g}%)"))
    if trailing > 0 and peak > 0:
        stop_candidates.append((round(peak * (1 - trailing / 100), 4), f"移动止损{trailing:g}%(峰{peak:g})"))

    stop_note = ""
    if stop_candidates:
        best_stop_price, stop_note = max(stop_candidates, key=lambda x: x[0])
        conds.append({"field": "close", "op": "<=", "value": best_stop_price})

    price_rule = None
    if conds:
        msg = f"批次止盈止损 · 成本{cost:g}"
        if target > 0:
            msg += f" · 止盈{target:g}%"
        if stop_note:
            msg += f" · {stop_note}"
        msg += qty_text
        cond_text = MonitorRuleEngine._format_conditions_text({"logic": "or"}, conds)
        if cond_text:
            msg += f" · {cond_text}"
        price_rule = {
            "id": f"{lot_id}_p",
            "name": f"批次止盈止损 · {symbol}",
            "type": "price",
            "asset_type": "stock",
            "scope": "symbols",
            "symbols": [symbol],
            "conditions": conds,
            "logic": "or",
            "cooldown_seconds": 86400,
            "severity": "warn",
            "message": msg,
            "enabled": True,
            "lot_id": lot_id,
        }

    date_rule = None
    if lot.get("remind_date"):
        lead = int(lot.get("lead_days", 1))
        date_rule = {
            "id": f"{lot_id}_d",
            "name": f"批次到期 · {symbol}",
            "type": "date",
            "asset_type": "stock",
            "scope": "symbols",
            "symbols": [symbol],
            "remind_date": lot["remind_date"],
            "lead_days": lead,
            "cooldown_seconds": 86400,
            "severity": "info",
            # 提前天数由引擎 evaluate_date_rules 统一追加, 这里只放静态部分
            "message": f"批次到期提醒 · {lot['remind_date']}{qty_text}",
            "enabled": True,
            "lot_id": lot_id,
        }
    return price_rule, date_rule


# ── 已平仓台账与券商交割单 (同花顺优先) 导入 ─────────────────────────
_CLOSED_LOCK = Lock()
_CLOSED_FILENAME = "closed_trades.json"
_IMPORT_REFS_FILENAME = "lot_import_refs.json"

_EXCEL_WRAP_RE = re.compile(r'^=?"?(.*?)"?$')
_DIGIT6_RE = re.compile(r"^(\d{6})$")


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _read_json_list(path: Path) -> list[Any]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return data if isinstance(data, list) else []


def _closed_path(data_dir: Path) -> Path:
    return data_dir / "user_data" / _CLOSED_FILENAME


def _import_refs_path(data_dir: Path) -> Path:
    return data_dir / "user_data" / _IMPORT_REFS_FILENAME


def load_closed_trades(data_dir: Path) -> list[dict]:
    with _CLOSED_LOCK:
        rows = _read_json_list(_closed_path(data_dir))
    return [r for r in rows if isinstance(r, dict)]


def append_closed_trades(data_dir: Path, records: list[dict]) -> list[dict]:
    if not records:
        return []
    with _CLOSED_LOCK:
        p = _closed_path(data_dir)
        existing = [r for r in _read_json_list(p) if isinstance(r, dict)]
        existing.extend(records)
        _atomic_write_json(p, existing)
    _changed()
    return records


def delete_closed_trade(data_dir: Path, trade_id: str) -> bool:
    with _CLOSED_LOCK:
        p = _closed_path(data_dir)
        existing = [r for r in _read_json_list(p) if isinstance(r, dict)]
        kept = [r for r in existing if r.get("id") != trade_id]
        if len(kept) == len(existing):
            return False
        _atomic_write_json(p, kept)
    _changed()
    return True


def load_import_refs(data_dir: Path) -> set[str]:
    with _CLOSED_LOCK:
        rows = _read_json_list(_import_refs_path(data_dir))
    return {str(r) for r in rows if r}


def save_import_refs(data_dir: Path, refs: set[str]) -> None:
    if not refs:
        return
    with _CLOSED_LOCK:
        p = _import_refs_path(data_dir)
        existing = {str(r) for r in _read_json_list(p) if r}
        existing.update(refs)
        _atomic_write_json(p, sorted(existing))


def compute_closed_trade(
    *,
    lot_id: str | None,
    symbol: str,
    account: str,
    qty: float,
    buy_price: float | None,
    sell_price: float,
    buy_date: str | None = None,
    sell_date: str | None = None,
    fees: float = 0.0,
    stop_pct: float | None = None,
    source: str = "manual",
    note: str = "",
    strategy_tag: str = "",
    behavior_tags: list[str] | None = None,
    name: str = "",
) -> dict:
    """构造单笔已平仓记录 (统一原始价口径, realized_pnl_pct 为百分数值)。"""
    trade_id = f"ct_{int(time.time() * 1000):x}_{secrets.token_hex(3)}"
    clean_fees = round(max(0.0, float(fees or 0.0)), 2)
    clean_qty = float(qty)
    clean_sell = float(sell_price)
    clean_buy = float(buy_price) if (buy_price is not None and buy_price > 0) else None

    realized_pnl: float | None = None
    realized_pnl_pct: float | None = None
    r_multiple: float | None = None
    initial_stop_price: float | None = None

    if clean_buy is not None:
        realized_pnl = round((clean_sell - clean_buy) * clean_qty - clean_fees, 2)
        realized_pnl_pct = round((clean_sell - clean_buy) / clean_buy * 100.0, 2)
        if stop_pct is not None and stop_pct > 0:
            initial_stop_price = round(clean_buy * (1.0 - float(stop_pct) / 100.0), 4)
            one_r = (clean_buy - initial_stop_price) * clean_qty
            if one_r > 0:
                r_multiple = round(realized_pnl / one_r, 2)

    hold_days: int | None = None
    if buy_date and sell_date:
        try:
            hold_days = max(0, (_date.fromisoformat(sell_date) - _date.fromisoformat(buy_date)).days)
        except ValueError:
            hold_days = None

    return {
        "id": trade_id,
        "lot_id": lot_id,
        "symbol": symbol,
        "name": name or symbol,
        "account": (account or "").strip() or DEFAULT_ACCOUNT,
        "qty": round(clean_qty, 4),
        "buy_date": buy_date or None,
        "buy_price": round(clean_buy, 4) if clean_buy is not None else None,
        "sell_date": sell_date or None,
        "sell_price": round(clean_sell, 4),
        "fees": clean_fees,
        "realized_pnl": realized_pnl,
        "realized_pnl_pct": realized_pnl_pct,
        "initial_stop_price": initial_stop_price,
        "r_multiple": r_multiple,
        "hold_days": hold_days,
        "source": source,
        "strategy_tag": strategy_tag.strip(),
        "behavior_tags": [str(t).strip() for t in (behavior_tags or []) if str(t).strip()],
        "note": note.strip(),
        "closed_at": _now_iso(),
    }


def summarize_closed_trades(trades: list[dict]) -> dict:
    """汇总已平仓绩效 (无样本返回 None, 严禁伪造零值)。"""
    count = len(trades)
    pnl_rows = [float(t["realized_pnl"]) for t in trades if t.get("realized_pnl") is not None]
    r_rows = [float(t["r_multiple"]) for t in trades if t.get("r_multiple") is not None]

    wins = [p for p in pnl_rows if p > 0]
    losses = [p for p in pnl_rows if p < 0]
    matched_count = len(pnl_rows)

    win_rate_pct = round(len(wins) / matched_count * 100.0, 2) if matched_count > 0 else None
    total_pnl = round(sum(pnl_rows), 2) if matched_count > 0 else None
    avg_win = round(sum(wins) / len(wins), 2) if wins else None
    avg_loss = round(sum(losses) / len(losses), 2) if losses else None
    profit_factor: float | None = None
    if wins and losses:
        gross_loss = abs(sum(losses))
        if gross_loss > 0:
            profit_factor = round(sum(wins) / gross_loss, 2)
    avg_r = round(sum(r_rows) / len(r_rows), 2) if r_rows else None

    return {
        "count": count,
        "matched_count": matched_count,
        "unmatched_count": count - matched_count,
        "win_count": len(wins),
        "loss_count": len(losses),
        "win_rate_pct": win_rate_pct,
        "total_realized_pnl": total_pnl,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "profit_factor": profit_factor,
        "avg_r_multiple": avg_r,
    }


# ── 同花顺 (THS) 优先的券商交割单解析器 ────────────────────────────
_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "date": ("成交日期", "发生日期", "交易日期", "交割日期", "日期", "date"),
    "symbol": ("证券代码", "股票代码", "代码", "symbol"),
    "name": ("证券名称", "股票名称", "名称", "name"),
    "side": ("操作", "买卖标志", "业务名称", "委托方向", "买卖", "方向", "side"),
    "qty": ("成交数量", "发生数量", "数量", "qty"),
    "price": ("成交均价", "成交价格", "成交价", "均价", "价格", "price"),
    "amount": ("成交金额", "发生金额", "金额", "amount"),
    "ref": ("合同编号", "成交编号", "委托编号", "流水号", "ref"),
}
_FEE_ALIASES: tuple[str, ...] = (
    "手续费", "佣金", "净佣金", "印花税", "过户费", "其他杂费", "交易规费", "证管费", "经手费", "fees",
)


def _clean_cell(val: str | None) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    m = _EXCEL_WRAP_RE.match(s)
    if m and (s.startswith("=") or (s.startswith('"') and s.endswith('"'))):
        s = m.group(1).strip()
    if s.startswith("'"):
        s = s[1:].strip()
    return s


def _parse_float(raw: str | None) -> float | None:
    s = _clean_cell(raw).replace(",", "")
    if not s or s in ("--", "-", "N/A", "null"):
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if isfinite(v) else None


def _normalize_date_str(raw: str | None) -> str | None:
    s = _clean_cell(raw)
    if not s:
        return None
    digits = re.sub(r"\D", "", s)
    if len(digits) >= 8:
        iso = f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
        try:
            _date.fromisoformat(iso)
            return iso
        except ValueError:
            return None
    for sep in ("/", "."):
        if sep in s:
            parts = s.split(" ")[0].split(sep)
            if len(parts) == 3:
                iso = f"{parts[0].zfill(4)}-{parts[1].zfill(2)}-{parts[2].zfill(2)}"
                try:
                    _date.fromisoformat(iso)
                    return iso
                except ValueError:
                    return None
    return None


def _normalize_symbol(raw: str | None, known_symbols: set[str] | None = None) -> str | None:
    s = _clean_cell(raw).upper()
    if not s:
        return None
    if "." in s and len(s) >= 8:
        return s
    # 处理部分券商导出的纯数字 6 位代码 (如前导零缺失补齐 6 位)
    if s.isdigit() and 1 <= len(s) <= 6:
        s = s.zfill(6)
    m = _DIGIT6_RE.match(s)
    if not m:
        return None
    code = m.group(1)
    if known_symbols:
        for suffix in (".SH", ".SZ", ".BJ"):
            cand = f"{code}{suffix}"
            if cand in known_symbols:
                return cand
    if code.startswith(("6", "50", "51", "56", "58", "900")):
        return f"{code}.SH"
    if code.startswith(("0", "3", "15", "16", "12", "200")):
        return f"{code}.SZ"
    if code.startswith(("4", "8", "92")):
        return f"{code}.BJ"
    return f"{code}.SH"


def _classify_side(op_text: str) -> str | None:
    t = op_text.strip().lower()
    if not t:
        return None
    # 排除非真实股票成交的常见交割单操作
    for skip_kw in ("申购", "配号", "中签", "红利", "股息", "派息", "转托管", "质押", "逆回购", "回购", "利息", "银证", "银行转"):
        if skip_kw in t:
            return None
    if "买" in t or t == "buy":
        return "buy"
    if "卖" in t or t == "sell":
        return "sell"
    return None


def _decode_broker_bytes(raw_bytes: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig", "gb18030", "gbk", "utf-8"):
        try:
            return raw_bytes.decode(enc), enc
        except UnicodeDecodeError:
            continue
    raise ValueError("无法识别交割单文件编码，请使用 UTF-8 或 GBK/GB18030 格式导出。")


def parse_broker_csv(
    raw_bytes: bytes,
    *,
    existing_refs: set[str] | None = None,
    known_symbols: set[str] | None = None,
) -> dict:
    """解析同花顺 (THS) / 东财 / 通达信导出的 CSV 或制表符文本交割单。"""
    text, encoding = _decode_broker_bytes(raw_bytes)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise ValueError("交割单内容为空")

    # 跳过券商导出文件顶部可能存在的说明/标题行, 定位真正表头行
    sample = "\n".join(lines[:5])
    delimiter = "\t" if sample.count("\t") >= sample.count(",") else ","

    header_idx = -1
    headers: list[str] = []
    for idx, line in enumerate(lines[:10]):
        cols = [_clean_cell(c) for c in next(csv.reader([line], delimiter=delimiter))]
        if any(c in ("证券代码", "股票代码", "代码", "symbol") for c in cols):
            header_idx = idx
            headers = cols
            break
    if header_idx < 0:
        raise ValueError("未在交割单前 10 行找到「证券代码」列，请确认导出格式为同花顺/券商交割单。")

    col_map: dict[str, int] = {}
    for field, aliases in _HEADER_ALIASES.items():
        for alias in aliases:
            if alias in headers:
                col_map[field] = headers.index(alias)
                break
    fee_indices = [i for i, h in enumerate(headers) if h in _FEE_ALIASES]

    broker_hint = "同花顺 (THS)" if ("操作" in headers and "成交均价" in headers) else "通用券商 CSV"
    if "成交日期" in headers and "证券代码" in headers and "合同编号" in headers:
        broker_hint = "同花顺 (THS)"

    refs_seen = set(existing_refs or ())
    parsed_rows: list[dict] = []
    buys: list[dict] = []
    sells: list[dict] = []
    skipped: list[dict] = []
    duplicates: list[dict] = []
    warnings: list[str] = []

    reader = csv.reader(lines[header_idx + 1 :], delimiter=delimiter)
    for row_num, raw_cols in enumerate(reader, start=header_idx + 2):
        if not raw_cols or not any(_clean_cell(c) for c in raw_cols):
            continue

        def _get(field: str, _cols: list[str] = raw_cols) -> str:
            idx = col_map.get(field)
            if idx is None or idx >= len(_cols):
                return ""
            return _clean_cell(_cols[idx])

        op_text = _get("side")
        side = _classify_side(op_text)
        sym_raw = _get("symbol")
        name = _get("name")
        trade_date = _normalize_date_str(_get("date"))
        if side is None:
            skipped.append({"row": row_num, "reason": op_text or "非买卖记录", "symbol": sym_raw, "name": name})
            continue

        symbol = _normalize_symbol(sym_raw, known_symbols)
        qty_raw = _parse_float(_get("qty"))
        price_raw = _parse_float(_get("price"))
        amount_raw = _parse_float(_get("amount"))
        if not symbol or qty_raw is None or abs(qty_raw) <= 0:
            skipped.append({"row": row_num, "reason": "缺少有效代码或数量", "symbol": sym_raw, "name": name})
            continue

        qty = abs(qty_raw)
        price = abs(price_raw) if (price_raw is not None and price_raw > 0) else None
        if price is None and amount_raw is not None and abs(amount_raw) > 0:
            price = round(abs(amount_raw) / qty, 4)
        if price is None or price <= 0:
            skipped.append({"row": row_num, "reason": "缺少有效成交价", "symbol": symbol, "name": name})
            continue

        fees = 0.0
        for fi in fee_indices:
            if fi < len(raw_cols):
                fv = _parse_float(raw_cols[fi])
                if fv is not None:
                    fees += abs(fv)
        fees = round(fees, 2)
        ref = _get("ref")

        fp_src = f"{trade_date or ''}|{symbol}|{side}|{qty:g}|{price:.4f}|{ref}"
        fingerprint = hashlib.sha1(fp_src.encode("utf-8")).hexdigest()[:16]
        is_dup = fingerprint in refs_seen

        rec = {
            "row": row_num,
            "fingerprint": fingerprint,
            "date": trade_date,
            "symbol": symbol,
            "name": name or symbol,
            "side": side,
            "op_label": op_text,
            "qty": round(qty, 4),
            "price": round(price, 4),
            "fees": fees,
            "ref": ref,
            "duplicate": is_dup,
        }
        parsed_rows.append(rec)
        if is_dup:
            duplicates.append(rec)
        elif side == "buy":
            buys.append(rec)
        else:
            sells.append(rec)

    if not parsed_rows and not skipped:
        warnings.append("未解析到任何成交记录，请检查交割单导出内容。")
    if duplicates:
        warnings.append(f"检测到 {len(duplicates)} 条历史已导入的重复成交，正式导入时将自动跳过。")

    return {
        "encoding": encoding,
        "delimiter": "tab" if delimiter == "\t" else "comma",
        "broker_hint": broker_hint,
        "rows": parsed_rows,
        "buy_count": len(buys),
        "sell_count": len(sells),
        "duplicate_count": len(duplicates),
        "skipped_count": len(skipped),
        "skipped": skipped[:50],
        "warnings": warnings,
    }
