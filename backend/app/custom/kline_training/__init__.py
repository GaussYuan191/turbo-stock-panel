"""K-line strategy blind-box training extension routes."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from app.extensions.contracts import BACKEND_EXTENSION_API_VERSION
from app.extensions.registry import BackendExtensionRegistrar
from app.market_time import cn_today
from app.services import journal as journal_svc

from .scenarios import (
    MIN_BARS_REQUIRED,
    SIMULATED_MINUTE_SCENARIO_CONFIGS,
    SIMULATED_SCENARIO_CONFIGS,
    NoRealDataError,
    count_real_candidates,
    draw_real_blind_box,
    draw_real_minute_blind_box,
    draw_simulated_blind_box,
    draw_simulated_minute_blind_box,
    get_minute_status_counts,
)
from .store import (
    BlindBoxPayload,
    BlindBoxRequest,
    CreateRoundRequest,
    CreateSessionRequest,
    ExportJournalRequest,
    ExportJournalResponse,
    KlineTrainingStore,
    TrainingSessionRecord,
    TrainingStatusResponse,
)

EXTENSION_ID = "kline-training"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION
router = APIRouter(prefix="/api/custom/kline-training", tags=["kline-training"])


def setup(registrar: BackendExtensionRegistrar) -> None:
    registrar.include_router(router)


def _get_repo(request: Request):
    return getattr(request.app.state, "repo", None)


def _get_data_dir(request: Request) -> Path | None:
    data_dir = getattr(request.app.state, "data_dir", None)
    if data_dir is not None:
        return Path(data_dir)
    repo = _get_repo(request)
    store = getattr(repo, "store", None)
    store_dir = getattr(store, "data_dir", None)
    return Path(store_dir) if store_dir is not None else None


def _get_store(request: Request) -> KlineTrainingStore:
    data_dir = _get_data_dir(request)
    if data_dir is None:
        raise HTTPException(503, "数据目录尚未初始化")
    return KlineTrainingStore(data_dir)


@router.get("/status", response_model=TrainingStatusResponse)
def status(request: Request) -> TrainingStatusResponse:
    repo = _get_repo(request)
    data_dir = _get_data_dir(request)
    minute_counts = get_minute_status_counts(repo, data_dir)
    return TrainingStatusResponse(
        real_stock_count=count_real_candidates(repo, min_bars=MIN_BARS_REQUIRED),
        min_bars_required=MIN_BARS_REQUIRED,
        simulated_count=len(SIMULATED_SCENARIO_CONFIGS),
        minute_local_count=minute_counts["minute_local_count"],
        minute_30m_count=minute_counts["minute_30m_count"],
        minute_simulated_count=len(SIMULATED_MINUTE_SCENARIO_CONFIGS),
        minute_live_available=minute_counts["minute_live_available"],
        watchlist_count=minute_counts["watchlist_count"],
        holdings_count=minute_counts["holdings_count"],
    )


@router.get("/sessions", response_model=list[TrainingSessionRecord])
def list_sessions(request: Request) -> list[TrainingSessionRecord]:
    return _get_store(request).list_sessions()


@router.post("/sessions", response_model=TrainingSessionRecord)
def create_session(
    request: Request,
    payload: CreateSessionRequest,
) -> TrainingSessionRecord:
    return _get_store(request).create_session(payload)


@router.delete("/sessions/{session_id}")
def delete_session(request: Request, session_id: str) -> dict[str, bool]:
    deleted = _get_store(request).delete_session(session_id)
    if not deleted:
        raise HTTPException(404, "未找到对应的策略训练档案")
    return {"ok": True}


@router.post("/sessions/{session_id}/rounds", response_model=TrainingSessionRecord)
def append_round(
    request: Request,
    session_id: str,
    payload: CreateRoundRequest,
) -> TrainingSessionRecord:
    updated = _get_store(request).append_round(session_id, payload)
    if updated is None:
        raise HTTPException(404, "未找到对应的策略训练档案")
    return updated


@router.post("/blind-box", response_model=BlindBoxPayload)
def draw_blind_box(
    request: Request,
    payload: BlindBoxRequest,
) -> BlindBoxPayload:
    exclude = set(payload.exclude_keys)
    interval = payload.bar_interval
    symbol_pool = payload.symbol_pool
    scenario_filter = payload.scenario_filter

    if interval != "1d":
        if payload.data_source == "simulated":
            return draw_simulated_minute_blind_box(
                interval,
                exclude,
                scenario_idx=payload.scenario_idx,
                scenario_filter=scenario_filter,
            )
        repo = _get_repo(request)
        capset = getattr(request.app.state, "capabilities", None)
        try:
            return draw_real_minute_blind_box(
                repo,
                capset,
                interval,
                exclude,
                symbol_pool=symbol_pool,
                scenario_filter=scenario_filter,
            )
        except NoRealDataError as exc:
            raise HTTPException(422, str(exc)) from exc

    if payload.data_source == "simulated":
        return draw_simulated_blind_box(
            exclude,
            scenario_idx=payload.scenario_idx,
            scenario_filter=scenario_filter,
        )
    repo = _get_repo(request)
    try:
        return draw_real_blind_box(
            repo,
            exclude,
            symbol_pool=symbol_pool,
            scenario_filter=scenario_filter,
        )
    except NoRealDataError as exc:
        raise HTTPException(422, str(exc)) from exc


_TAG_MAP = {
    "情绪追高": "追高FOMO",
    "恐慌卖飞": "卖飞主升",
}


def _derive_behavior_tags(rounds: list) -> list[str]:
    tags: list[str] = []
    for r in rounds:
        for k in (r.tag_stats or {}):
            mapped = _TAG_MAP.get(k)
            if mapped and mapped not in tags:
                tags.append(mapped)
        if r.stop_loss_hits > 0 and "严守止损" not in tags:
            tags.append("严守止损")
        if r.avg_mae_pct is not None and r.avg_mae_pct < -7.0 and "扛单未止损" not in tags:
            tags.append("扛单未止损")
        if r.strat_ret > r.bench_ret and r.strat_ret > 0 and "知行合一" not in tags:
            tags.append("知行合一")
    return tags


@router.post("/sessions/{session_id}/export-journal", response_model=ExportJournalResponse)
def export_to_journal(
    request: Request,
    session_id: str,
    payload: ExportJournalRequest,
) -> ExportJournalResponse:
    session = _get_store(request).get_session(session_id)
    if session is None:
        raise HTTPException(404, "未找到对应的策略训练档案")

    if payload.round_num is not None:
        matched = [r for r in session.rounds if r.round_num == payload.round_num]
        if not matched:
            raise HTTPException(404, f"未找到第 {payload.round_num} 轮训练记录")
        target_rounds = matched
        tag_id = f"r{payload.round_num}"
        heading = f"### K线训练复盘 · {session.title}（第 {payload.round_num} 轮）"
    else:
        if not session.rounds:
            raise HTTPException(400, "该训练档案尚无已完成轮次可写入复盘日志")
        target_rounds = session.rounds
        tag_id = "summary"
        heading = f"### K线训练多轮汇总 · {session.title}（共 {len(target_rounds)} 轮）"

    target_date = (payload.trade_date or cn_today().isoformat()).strip()
    marker = f"<!-- kt-sync:{session.id}:{tag_id} -->"

    existing = journal_svc.get_entry(target_date)
    prev_sections = dict(existing["sections"]) if existing else {}
    prev_lessons = str(prev_sections.get("lessons") or "")
    if marker in prev_lessons:
        return ExportJournalResponse(
            ok=True,
            trade_date=target_date,
            already_synced=True,
            added_tags=[],
            trade_notes_added=0,
        )

    lines = [marker, heading]
    for r in target_rounds:
        alpha = r.strat_ret - r.bench_ret
        payoff = f"{r.payoff_ratio:.2f}" if r.payoff_ratio is not None else "--"
        mae = f"{r.avg_mae_pct:.1f}%" if r.avg_mae_pct is not None else "--"
        mfe = f"+{r.avg_mfe_pct:.1f}%" if r.avg_mfe_pct is not None else "--"
        lines.append(
            f"- 第 {r.round_num} 轮 **{r.reveal_title}** ({r.bar_interval}/{r.trading_mode}): "
            f"收益 `{r.strat_ret:+.2f}%` vs 持有 `{r.bench_ret:+.2f}%` (超额 `{alpha:+.2f}%`) · "
            f"胜率 `{r.win_rate}%` · 盈亏比 `{payoff}` · MAE/MFE `{mae}/{mfe}` · 费 `¥{r.total_fees:.0f}`"
        )
    if payload.insights:
        lines.append("- **行为体检**：" + "；".join(s.strip() for s in payload.insights[:5] if s.strip()))
    if payload.user_note.strip():
        lines.append(f"- **个人备注**：{payload.user_note.strip()}")
    block = "\n".join(lines)

    prev_sections["lessons"] = f"{prev_lessons.rstrip()}\n\n{block}".strip() if prev_lessons.strip() else block

    derived_tags = _derive_behavior_tags(target_rounds)
    prev_tags = list(existing.get("behavior_tags") or []) if existing else []
    added_tags = [t for t in derived_tags if t not in prev_tags]
    merged_tags = [*prev_tags, *added_tags]

    prev_notes = list(existing.get("trade_notes") or []) if existing else []
    new_notes = []
    for r in target_rounds[:3]:
        if not r.symbol:
            continue
        quality = "good" if r.strat_ret > r.bench_ret and r.strat_ret >= 0 else "bad" if r.strat_ret < 0 else "neutral"
        new_notes.append({
            "id": f"kt_{session.id}_{tag_id}_{r.round_num}",
            "symbol": r.symbol,
            "name": r.stock_name or r.symbol,
            "side": "observe",
            "quality": quality,
            "pnl_pct": round(r.strat_ret, 2),
            "note": f"[K线训练 {r.bar_interval}] {r.blind_box_label} · 超额 {r.strat_ret - r.bench_ret:+.2f}% · 交易 {r.trade_count} 笔",
        })

    merged_payload = {
        "title": (existing.get("title") if existing else "") or "",
        "market_cycle": (existing.get("market_cycle") if existing else "") or "混沌震荡",
        "market_difficulty": (existing.get("market_difficulty") if existing else "") or "结构机会",
        "mindset": (existing.get("mindset") if existing else "") or "冷静客观",
        "discipline_score": int(existing.get("discipline_score", 3)) if existing else 3,
        "behavior_tags": merged_tags,
        "sections": prev_sections,
        "tomorrow_plans": list(existing.get("tomorrow_plans") or []) if existing else [],
        "prev_plan_date": existing.get("prev_plan_date") if existing else None,
        "prev_plan_verdicts": list(existing.get("prev_plan_verdicts") or []) if existing else [],
        "trade_notes": [*prev_notes, *new_notes],
        "knowledge_links": list(existing.get("knowledge_links") or []) if existing else [],
        "market_snapshot": existing.get("market_snapshot") if existing else None,
    }
    try:
        journal_svc.upsert_entry(target_date, merged_payload)
    except ValueError as err:
        raise HTTPException(400, str(err)) from err

    return ExportJournalResponse(
        ok=True,
        trade_date=target_date,
        already_synced=False,
        added_tags=added_tags,
        trade_notes_added=len(new_notes),
    )
