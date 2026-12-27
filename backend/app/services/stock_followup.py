"""AI 个股报告后自由追问（Free Chat）服务。

设计要点:
  1. Prefix Cache 友好:
     messages[0] system Prompt 完全静态;
     messages[1] user 报告结构化锚点剔除 created_at 等易变时间戳;
     messages[2] assistant 回忆仅由程序校验字段与锚点 K1 几何事实拼装;
     历史对话轮次原样回放每轮的 rendered_user 与 answer(不带 reasoning_content),
     保证从第 2 轮起前缀逐字节一致, 稳定命中上游 API Prefix Cache。
  2. 幻觉隔离:
     绝不把原报告的整段自由散文作为“既定事实”塞回 assistant 上下文;
     仅注入程序计算的 anchor_k1 几何事实 + 提取的关键价位 + 受限长度的结论摘录,
     防止原报告中可能出现的棒型/影线误读在多轮追问中被循环放大。
  3. 实时快照注入:
     每次追问自动附带最新已收盘日 K 的几何事实、相对报告日的变化及模拟盘持仓(如有)。
  4. 合规红线与 stock_analyzer 保持一致: 客观中立, 不输出买卖/仓位/止损指令。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import polars as pl

from app.market_time import cn_now, cn_today
from app.services import stock_reports
from app.services.stock_continuity import (
    _iso_date,
    compute_bar_geometry,
    evaluate_levels_since,
    extract_key_levels,
    extract_report_digest,
    extract_report_state,
    format_bar_geometry_line,
)

logger = logging.getLogger(__name__)

MAX_TURNS_PER_REPORT = 30
MAX_THREADS = 80
MAX_QUESTION_LEN = 1000
_DIGEST_MAX_CHARS = 400


_FOLLOWUP_SYSTEM_PROMPT = """你是 Turbo Stock Panel 的【个股报告追问助手】，负责围绕已生成的个股分析报告与最新程序计算行情事实，直接、客观地回答用户追问。

## 核心红线（务必遵守）
- 绝对不输出"买入/卖出/加仓/减仓/观望/轻仓/重仓/止损/止盈/建议买入区间/操作建议"等任何交易指令或倾向性措辞。
- 当用户问题涉及买卖、仓位、目标价或涨跌预测时，将其转换为客观的技术状态、关键价位、空间不对称性、风险因素与条件情景进行回应。
- 仅在客观事实范围内分析；若数据不足或未提供，直接说明无法判断，严禁编造数值。

## 事实锚定原则（幻觉隔离）
1. K线阴阳、实体占比、上下影线比例、收盘位置及与 MA20 的相对位置，必须严格以「程序计算」的几何事实区块为准，禁止凭印象改写或沿用与数值矛盾的描述。
2. 回答保持精炼、结构清晰，使用 Markdown 输出；除非用户明确要求，不要重复输出整份六节长报告。
3. 直接切入问题给出带具体数值的依据与后续可观察的客观信号。"""


# ================================================================
# 1. 线程安全持久化存储 (动态读取 settings.data_dir 便于测试隔离)
# ================================================================

class FollowupStore:
    """按 report_id 持久化追问对话线程(原子写 + 实例锁)。"""

    def __init__(self, filename: str = "ai_stock_followups.json") -> None:
        self.filename = filename
        self._lock = threading.Lock()

    def _path(self) -> Path:
        from app.config import settings

        p = settings.data_dir / "user_data" / self.filename
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def _load_all(self) -> dict[str, dict[str, Any]]:
        p = self._path()
        if not p.exists():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s malformed: %s", self.filename, exc)
        return {}

    def _save_all(self, threads: dict[str, dict[str, Any]]) -> None:
        if len(threads) > MAX_THREADS:
            ordered = sorted(
                threads.items(),
                key=lambda kv: str(kv[1].get("updated_at") or ""),
                reverse=True,
            )[:MAX_THREADS]
            threads = dict(ordered)
        p = self._path()
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(threads, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)

    def get_thread(self, report_id: str) -> dict[str, Any] | None:
        with self._lock:
            thread = self._load_all().get(report_id)
            return dict(thread) if isinstance(thread, dict) else None

    def save_turn(
        self,
        report_id: str,
        *,
        symbol: str,
        anchor_k1: dict[str, Any] | None,
        prefix_hash: str,
        turn: dict[str, Any],
    ) -> dict[str, Any]:
        now_iso = cn_now().isoformat(timespec="seconds")
        with self._lock:
            threads = self._load_all()
            existing = threads.get(report_id)
            if isinstance(existing, dict):
                turns = list(existing.get("turns") or [])
                stored_anchor = existing.get("anchor_k1") if existing.get("anchor_k1") is not None else anchor_k1
                stored_hash = existing.get("prefix_hash") or prefix_hash
            else:
                turns = []
                stored_anchor = anchor_k1
                stored_hash = prefix_hash
            turns.append(turn)
            if len(turns) > MAX_TURNS_PER_REPORT:
                turns = turns[-MAX_TURNS_PER_REPORT:]
            threads[report_id] = {
                "report_id": report_id,
                "symbol": symbol,
                "anchor_k1": stored_anchor,
                "prefix_hash": stored_hash,
                "updated_at": now_iso,
                "turns": turns,
            }
            self._save_all(threads)
        return turn

    def clear_thread(self, report_id: str) -> bool:
        with self._lock:
            threads = self._load_all()
            if report_id not in threads:
                return False
            del threads[report_id]
            self._save_all(threads)
            return True

    def delete_thread(self, report_id: str) -> bool:
        return self.clear_thread(report_id)


_store = FollowupStore()


def get_thread_public(report_id: str) -> dict[str, Any]:
    """返回供前端展示的追问线程(剥离内部 rendered_user 文本)。"""
    thread = _store.get_thread(report_id)
    if not thread:
        return {
            "report_id": report_id,
            "symbol": "",
            "prefix_hash": "",
            "anchor_k1": None,
            "turns": [],
        }
    public_turns = [
        {k: v for k, v in t.items() if k != "rendered_user"}
        for t in (thread.get("turns") or [])
        if isinstance(t, dict)
    ]
    return {
        "report_id": thread.get("report_id") or report_id,
        "symbol": thread.get("symbol") or "",
        "prefix_hash": thread.get("prefix_hash") or "",
        "anchor_k1": thread.get("anchor_k1"),
        "turns": public_turns,
    }


def clear_thread(report_id: str) -> bool:
    return _store.clear_thread(report_id)


def delete_thread(report_id: str) -> bool:
    return _store.delete_thread(report_id)


# ================================================================
# 2. Token 估算、静态前缀与幻觉隔离回忆
# ================================================================

def estimate_tokens(messages: list[dict[str, str]]) -> int:
    """轻量 Token 估算(中文约 1.1~1.5 字符/token, 英文约 4 字符/token)。"""
    total = 0
    for msg in messages:
        text = str(msg.get("content") or "")
        ascii_chars = sum(1 for ch in text if ord(ch) < 128)
        non_ascii = len(text) - ascii_chars
        total += int(ascii_chars / 3.8 + non_ascii / 1.35) + 4
    return total


def build_followup_prefix(
    report: dict[str, Any],
    *,
    anchor_k1: dict[str, Any] | None,
    asset_type: str = "stock",
) -> tuple[list[dict[str, str]], str]:
    """构造逐字节稳定的 3 段静态前缀与前缀哈希(供 API Prefix Cache 复用)。

    故意剔除 created_at、当前系统时间等易变字段。
    """
    symbol = str(report.get("symbol") or "")
    close = report.get("close")
    state_tag = str(report.get("state_tag") or "").strip() or extract_report_state(str(report.get("content") or ""))
    as_of = _iso_date(report.get("as_of")) or (
        _iso_date(anchor_k1.get("date")) if isinstance(anchor_k1, dict) else ""
    )
    key_levels = extract_key_levels(report.get("levels"), close, max_each=2)
    continuity = report.get("continuity") if isinstance(report.get("continuity"), dict) else None

    ref: dict[str, Any] = {
        "symbol": symbol,
        "name": str(report.get("name") or ""),
        "asset_type": asset_type,
        "as_of": as_of,
        "close": close,
        "state_tag": state_tag,
        "summary": str(report.get("summary") or ""),
        "focus": str(report.get("focus") or ""),
        "key_levels": key_levels,
    }
    if continuity and continuity.get("has_previous"):
        ref["continuity"] = {
            "prev_as_of": continuity.get("prev_as_of") or "",
            "bars_elapsed": continuity.get("bars_elapsed"),
            "status": continuity.get("status") or "",
        }

    # assistant 回忆仅由程序计算事实 + 受限结论摘录拼装(幻觉隔离)
    recall_lines = [
        f"【报告锚点】{symbol} 基准日={as_of or '未知'} 收盘={close if close is not None else '未知'}"
        + (f" 状态={state_tag}" if state_tag else ""),
    ]
    if isinstance(anchor_k1, dict) and anchor_k1.get("date"):
        recall_lines.append(f"【锚点K1事实·程序计算】{format_bar_geometry_line(anchor_k1)}")
    if key_levels["resistance"]:
        res_txt = " / ".join(f"{x['label']} {x['value']:.2f}" for x in key_levels["resistance"])
        recall_lines.append(f"【上方关键压力位】{res_txt}")
    if key_levels["support"]:
        sup_txt = " / ".join(f"{x['label']} {x['value']:.2f}" for x in key_levels["support"])
        recall_lines.append(f"【下方关键支撑位】{sup_txt}")

    digest = extract_report_digest(str(report.get("content") or ""), max_chars=_DIGEST_MAX_CHARS)
    if digest:
        recall_lines.append(f"【原报告结论摘录（从属于上方程序计算事实）】{digest}")

    prefix: list[dict[str, str]] = [
        {"role": "system", "content": _FOLLOWUP_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                "## 本次追问锚定的结构化报告信息（静态上下文）\n"
                f"```json\n{json.dumps(ref, ensure_ascii=False, sort_keys=True, indent=2)}\n```"
            ),
        },
        {"role": "assistant", "content": "\n".join(recall_lines)},
    ]
    prefix_hash = hashlib.sha256(
        json.dumps(prefix, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]
    return prefix, prefix_hash


def _resolve_anchor_k1(df: pl.DataFrame, report: dict[str, Any]) -> dict[str, Any] | None:
    if df.is_empty():
        return None
    target_date = _iso_date(report.get("as_of")) or _iso_date(report.get("created_at"))
    if target_date and "date" in df.columns:
        dates = [_iso_date(d) for d in df["date"].to_list()]
        eligible = [i for i, d in enumerate(dates) if d <= target_date]
        if eligible:
            return compute_bar_geometry(df.row(eligible[-1], named=True))
    return compute_bar_geometry(df.tail(1).to_dicts()[0])


# ================================================================
# 3. 实时行情快照与多轮消息拼装
# ================================================================

def build_live_snapshot(
    repo,
    data_dir: Path,
    report: dict[str, Any],
    *,
    df: pl.DataFrame | None = None,
) -> tuple[dict[str, Any], str]:
    """构建追问时的最新已收盘日 K 快照与相对原报告的变化。"""
    symbol = str(report.get("symbol") or "")
    if df is None:
        end = cn_today()
        start = end - timedelta(days=90)
        df = repo.get_daily_asset(repo.resolve_asset_type(symbol), symbol, start, end)

    if df.is_empty():
        return {}, "【最新行情快照】暂无可用日 K 数据。"

    latest_row = df.tail(1).to_dicts()[0]
    geom = compute_bar_geometry(latest_row)
    report_as_of = _iso_date(report.get("as_of")) or _iso_date(report.get("created_at"))
    report_close = report.get("close")

    bars_after = df.head(0)
    if report_as_of and "date" in df.columns:
        dates = [_iso_date(d) for d in df["date"].to_list()]
        idx_after = [i for i, d in enumerate(dates) if d > report_as_of]
        if idx_after:
            bars_after = df.slice(idx_after[0])

    delta_pct = None
    if report_close and geom.get("close") is not None:
        try:
            rc = float(report_close)
            if rc > 0:
                delta_pct = round((float(geom["close"]) - rc) / rc * 100.0, 2)
        except (TypeError, ValueError):
            delta_pct = None

    checks = evaluate_levels_since(report.get("levels"), report_close, bars_after)
    meta = {
        "as_of": geom.get("date") or "",
        "close": geom.get("close"),
        "delta_vs_report_pct": delta_pct,
        "bar_pattern": geom.get("bar_pattern") or "",
        "bars_since_report": bars_after.height,
        "vs_ma20": geom.get("vs_ma20") or "",
    }

    lines = [
        f"【最新已收盘行情快照·程序计算】{format_bar_geometry_line(geom)}",
        f"- 距原报告基准日新增交易日: {bars_after.height} 根"
        + (f"，较报告收盘涨跌 {delta_pct:+.2f}%" if delta_pct is not None else ""),
    ]
    if checks:
        check_parts = [f"{c['label']}({c['value']:.2f}):{c['verdict']}" for c in checks]
        lines.append("- 原报告关键位最新状态: " + "；".join(check_parts))

    # 模拟盘虚拟持仓(与 stock_analyzer 一致: raw_close 优先口径)
    try:
        from app.services.stock_analyzer import _paper_position_part
        from app.strategy import paper as paper_trading

        paper_positions: list[dict[str, Any]] = []
        for acc_id in paper_trading.list_account_ids(data_dir):
            pos = paper_trading.load_positions(data_dir, account_id=acc_id).get(symbol)
            if pos and (pos.get("qty") or 0) > 0:
                paper_positions.append({"account_id": acc_id, **pos})
        raw_close = float(latest_row["raw_close"]) if latest_row.get("raw_close") is not None else None
        paper_block = _paper_position_part(paper_positions, geom.get("close"), raw_close)
        if paper_block:
            lines.append(paper_block.strip())
    except Exception as exc:  # noqa: BLE001
        logger.debug("追问读取模拟盘持仓失败(跳过): %s", exc)

    return meta, "\n".join(lines)


def build_followup_messages(
    report: dict[str, Any],
    thread: dict[str, Any] | None,
    question: str,
    *,
    live_snapshot_text: str,
    anchor_k1: dict[str, Any] | None,
    asset_type: str = "stock",
) -> tuple[list[dict[str, str]], str, str, int]:
    """组装保持 Prefix Cache 稳定的完整多轮 messages。"""
    from app.services.ai_provider import _FOCUS_BLOCKLIST

    prefix, prefix_hash = build_followup_prefix(report, anchor_k1=anchor_k1, asset_type=asset_type)
    messages: list[dict[str, str]] = list(prefix)

    for turn in (thread or {}).get("turns") or []:
        if not isinstance(turn, dict):
            continue
        hist_user = str(turn.get("rendered_user") or turn.get("question") or "")
        hist_ans = str(turn.get("answer") or "")
        if hist_user and hist_ans:
            messages.append({"role": "user", "content": hist_user})
            messages.append({"role": "assistant", "content": hist_ans})

    q_clean = question.strip()
    user_parts = [f"用户追问: {q_clean}"]
    if _FOCUS_BLOCKLIST.search(q_clean):
        user_parts.append(
            "(合规提醒: 该提问包含买卖/仓位/止损或预测类措辞。不得给出相应操作指令；"
            "请转换为客观的技术状态、关键价位、空间风险与条件情景予以回应。)"
        )
    if live_snapshot_text:
        user_parts.extend(["", live_snapshot_text])
    rendered_user = "\n".join(user_parts)
    messages.append({"role": "user", "content": rendered_user})

    return messages, rendered_user, prefix_hash, estimate_tokens(messages)


# ================================================================
# 4. 流式追问入口
# ================================================================

async def followup_stock_stream(
    repo,
    data_dir: Path,
    report_id: str,
    question: str,
) -> AsyncIterator[str]:
    """对指定个股分析报告发起自由追问(NDJSON 流)。"""
    q = (question or "").strip()
    if not q:
        yield json.dumps({"type": "error", "message": "追问内容不能为空"}, ensure_ascii=False)
        return
    if len(q) > MAX_QUESTION_LEN:
        yield json.dumps({"type": "error", "message": f"追问内容过长(上限 {MAX_QUESTION_LEN} 字)"}, ensure_ascii=False)
        return

    report = stock_reports.get_report(report_id)
    if not report:
        yield json.dumps({"type": "error", "message": "未找到对应的分析报告"}, ensure_ascii=False)
        return

    symbol = str(report.get("symbol") or "")
    asset_type = repo.resolve_asset_type(symbol) if symbol else "stock"
    end = cn_today()
    start = end - timedelta(days=180)
    df = repo.get_daily_asset(asset_type, symbol, start, end) if symbol else pl.DataFrame()

    thread = _store.get_thread(report_id)
    # 复用首轮锁定的 anchor_k1, 防止后续行情变化破坏 Prefix Cache
    anchor_k1 = (
        thread.get("anchor_k1")
        if (thread and isinstance(thread.get("anchor_k1"), dict))
        else _resolve_anchor_k1(df, report)
    )
    snapshot_meta, snapshot_text = build_live_snapshot(repo, data_dir, report, df=df)
    messages, rendered_user, prefix_hash, approx_tokens = build_followup_messages(
        report,
        thread,
        q,
        live_snapshot_text=snapshot_text,
        anchor_k1=anchor_k1,
        asset_type=asset_type,
    )

    prior_turns = list((thread or {}).get("turns") or [])
    turn_index = len(prior_turns) + 1
    prefix_cache_eligible = bool(
        turn_index >= 2 and thread and thread.get("prefix_hash") == prefix_hash
    )

    yield json.dumps({
        "type": "meta",
        "report_id": report_id,
        "symbol": symbol,
        "turn_index": turn_index,
        "prefix_hash": prefix_hash,
        "prefix_cache_eligible": prefix_cache_eligible,
        "approx_tokens": approx_tokens,
        "snapshot": snapshot_meta,
    }, ensure_ascii=False)

    answer_parts: list[str] = []
    try:
        from app.services.ai_provider import stream_ai_text

        async for delta in stream_ai_text(
            messages,
            temperature=0.4,
            max_tokens=None,
            prefer_final_answer=True,
        ):
            answer_parts.append(delta)
            yield json.dumps({"type": "delta", "content": delta}, ensure_ascii=False)
    except Exception as exc:
        logger.exception("AI stock followup failed for %s (%s): %s", symbol, report_id, exc)
        yield json.dumps({"type": "error", "message": f"追问失败: {exc}"}, ensure_ascii=False)
        return

    answer = "".join(answer_parts).strip()
    if not answer:
        yield json.dumps({"type": "error", "message": "AI 未返回正文(输出被截断), 请重试"}, ensure_ascii=False)
        return

    turn_record = {
        "id": "ft_" + uuid4().hex[:12],
        "question": q,
        "rendered_user": rendered_user,
        "answer": answer,
        "snapshot": snapshot_meta,
        "prefix_hash": prefix_hash,
        "prefix_cache_eligible": prefix_cache_eligible,
        "approx_tokens": approx_tokens,
        "created_at": cn_now().isoformat(timespec="seconds"),
    }
    _store.save_turn(
        report_id,
        symbol=symbol,
        anchor_k1=anchor_k1,
        prefix_hash=prefix_hash,
        turn=turn_record,
    )
    public_turn = {k: v for k, v in turn_record.items() if k != "rendered_user"}
    yield json.dumps({"type": "done", "turn": public_turn}, ensure_ascii=False)
