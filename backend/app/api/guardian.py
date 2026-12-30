"""策略守护 (发布后持续复验) HTTP API。"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.backtest.guards import validate_primary_objective
from app.services import preferences
from app.services.guardian_combinations import create_guardian_composite
from app.services.guardian_schedule import build_guardian_fingerprint, guardian_request
from app.services.guardian_store import (
    GuardianStore,
    GuardianStoreError,
    GuardianStoreValidationError,
    read_combinations,
)
from app.services.mining_jobs import (
    ACTIVE_RUN_STATUSES,
    SUCCESS_RUN_STATUSES,
    MiningRunStoreError,
)
from app.services.mining_manager import MiningJobManager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/backtest/guardian", tags=["backtest"])


class GuardianConfigPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    guardian_schedule_enabled: bool | None = None
    guardian_watch_pct: float | None = Field(None, gt=0.0, lt=1.0, allow_inf_nan=False)
    guardian_retire_pct: float | None = Field(None, gt=0.0, le=1.0, allow_inf_nan=False)
    guardian_k_max: int | None = Field(None, ge=2, le=4)
    lab_mined_slot_limit: int | None = Field(None, ge=0, le=50)


class GuardianAdoptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    objective: str = "sharpe"


class GuardianPromoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objective: str = "sharpe"
    initial_cash: float = Field(200_000.0, ge=10_000.0, le=1_000_000_000.0)
    account_name: str | None = None
    size_mode: Literal["pct_equity", "fixed_amount"] = "pct_equity"
    size_value: float = Field(20.0, gt=0.0)
    max_positions: int = Field(5, ge=0, le=50)
    cooldown_days: int = Field(5, ge=0, le=60)
    order_type: Literal["next_open", "market", "close"] = "next_open"
    source: Literal["wfo", "optimizer", "manual"] = "manual"


def _manager(request: Request) -> MiningJobManager:
    manager = getattr(request.app.state, "guardian_manager", None)
    if manager is None:
        raise HTTPException(status_code=503, detail="guardian manager is unavailable")
    return manager


def _store(request: Request) -> GuardianStore:
    return GuardianStore(request.app.state.repo.store.data_dir)


def _data_dir(request: Request):
    return request.app.state.repo.store.data_dir


def _project_last_check(check: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(check, Mapping):
        return None
    return {
        "checked_at": check.get("checked_at"),
        "verdict": check.get("verdict"),
        "skipped": bool(check.get("skipped")),
        "reason": check.get("reason"),
        "error": check.get("error"),
        "degradation_pct": check.get("degradation_pct"),
        "objective": check.get("objective"),
        "window_start": check.get("window_start"),
        "window_end": check.get("window_end"),
        "k": check.get("k"),
        "reasons": check.get("reasons") or [],
    }


def _project_profile(profile: Mapping[str, Any], name: str | None) -> dict[str, Any]:
    baseline = profile.get("baseline") or {}
    metrics = baseline.get("metrics") or {}
    checks = profile.get("checks") or []
    from app.backtest.guardian import consecutive_watch

    streak = consecutive_watch(list(checks))
    return {
        "strategy_id": profile.get("strategy_id"),
        "name": name,
        "status": profile.get("status"),
        "status_reason": profile.get("status_reason"),
        "status_since": profile.get("status_since"),
        "baseline": {
            "kind": baseline.get("kind"),
            "data_as_of": baseline.get("data_as_of"),
            "objective": baseline.get("objective"),
            "score": metrics.get("score"),
            "n_trades": metrics.get("n_trades"),
            "max_drawdown": metrics.get("max_drawdown"),
        },
        "checks_count": len(checks),
        "consecutive_watch": streak,
        "alert": streak >= 2,
        "last_check": _project_last_check(checks[-1] if checks else None),
        "updated_at": profile.get("updated_at"),
    }


@router.get("/overview")
def get_overview(request: Request) -> dict[str, Any]:
    store = _store(request)
    engine = getattr(request.app.state, "strategy_engine", None)
    try:
        profiles = store.list_profiles()
    except GuardianStoreError as exc:
        raise HTTPException(status_code=500, detail="failed to read guardian profiles") from exc
    items = []
    for profile in profiles:
        strategy_id = str(profile.get("strategy_id"))
        name = None
        if engine is not None:
            try:
                name = str(engine.get(strategy_id).meta.get("name") or "") or None
            except ValueError:
                name = None
        items.append(_project_profile(profile, name))
    active = _active_run(_manager(request))
    return {
        "items": items,
        "config": preferences.get_guardian_schedule(),
        "active_run": active,
        "combinations": read_combinations(_data_dir(request)),
    }


@router.post("/{strategy_id}/adopt")
def adopt_strategy(
    strategy_id: str,
    payload: GuardianAdoptRequest,
    request: Request,
) -> dict[str, Any]:
    try:
        validate_primary_objective(payload.objective)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    engine = getattr(request.app.state, "strategy_engine", None)
    if engine is None:
        raise HTTPException(status_code=503, detail="strategy engine is unavailable")
    try:
        strategy = engine.get(strategy_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=f"strategy not found: {strategy_id}") from exc
    asset_type = str((strategy.meta.get("asset_types") or ["stock"])[0])
    latest = request.app.state.repo.latest_enriched_date(asset_type)
    if latest is None:
        raise HTTPException(
            status_code=400, detail=f"{asset_type} enriched 数据不可用, 无法建立守护基线"
        )
    manager = _manager(request)
    _reject_active_run(manager)
    store = _store(request)
    try:
        # metrics 留空: trailing_reference 基线由守护运行时首跑标定 (尾随窗口),
        # 语义上不是 OOS, 判定只比较此后新数据上的退化。
        store.create_baseline(
            strategy_id,
            kind="trailing_reference",
            data_as_of=latest.isoformat(),
            objective=payload.objective,
            metrics={},
        )
    except GuardianStoreValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GuardianStoreError as exc:
        raise HTTPException(status_code=500, detail="failed to write guardian profile") from exc
    run = _enqueue_run(manager, request, strategy_ids=[strategy_id])
    return {"ok": True, "strategy_id": strategy_id, "run_id": run.get("run_id")}


@router.post("/{strategy_id}/drop")
def drop_strategy(strategy_id: str, request: Request) -> dict[str, Any]:
    store = _store(request)
    try:
        removed = store.drop(strategy_id)
    except GuardianStoreValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not removed:
        raise HTTPException(status_code=404, detail=f"guardian profile not found: {strategy_id}")
    return {"ok": True, "strategy_id": strategy_id}


@router.post("/{strategy_id}/rerun")
def rerun_strategy(strategy_id: str, request: Request) -> dict[str, Any]:
    store = _store(request)
    if store.get(strategy_id) is None:
        raise HTTPException(status_code=404, detail=f"guardian profile not found: {strategy_id}")
    manager = _manager(request)
    _reject_active_run(manager)
    run = _enqueue_run(manager, request, strategy_ids=[strategy_id])
    return {"ok": True, "strategy_id": strategy_id, "run_id": run.get("run_id")}


@router.post("/{strategy_id}/promote")
def promote_strategy(
    strategy_id: str,
    payload: GuardianPromoteRequest,
    request: Request,
) -> dict[str, Any]:
    """T10 策略晋级流水线: 一键创建模拟盘观察账户并同步入护 StrategyGuardian (幂等)."""
    from app.strategy import paper, paper_auto, paper_watch

    try:
        validate_primary_objective(payload.objective)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    engine = getattr(request.app.state, "strategy_engine", None)
    if engine is None:
        raise HTTPException(status_code=503, detail="strategy engine is unavailable")
    try:
        strategy = engine.get(strategy_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=f"strategy not found: {strategy_id}") from exc

    strategy_name = str(strategy.meta.get("name") or strategy_id)
    asset_type = str((strategy.meta.get("asset_types") or ["stock"])[0])
    data_dir = _data_dir(request)

    # 1. Idempotent Paper observation account + auto_rule
    paper_account_id: str | None = None
    paper_account_name: str | None = None
    paper_rule_id: str | None = None
    paper_reused = False
    for acc in paper.list_accounts(data_dir):
        if acc.get("status") != "active":
            continue
        acc_id = str(acc.get("id") or acc.get("account") or acc.get("account_id") or "")
        if not acc_id:
            continue
        for rule in paper_auto.load_auto_rules(data_dir, acc_id):
            if rule.get("match_kind") == "strategy" and rule.get("match_id") == strategy_id:
                paper_account_id = acc_id
                paper_account_name = str(acc.get("name") or acc_id)
                paper_rule_id = str(rule.get("id") or "")
                paper_reused = True
                break
        if paper_reused:
            break

    if not paper_reused:
        src_label = {"wfo": "WFO", "optimizer": "稳健", "manual": "观察"}.get(payload.source, "观察")
        account_name = (payload.account_name or f"{src_label}·{strategy_name}").strip()
        paper_account_id = f"promo_{uuid.uuid4().hex[:10]}"
        paper_account_name = account_name
        try:
            paper.create_account(
                data_dir,
                payload.initial_cash,
                account_id=paper.validate_account_id(paper_account_id),
                name=account_name,
            )
            saved_rule = paper_auto.create_auto_rule(
                data_dir,
                {
                    "name": f"晋级·{strategy_name}",
                    "match_kind": "strategy",
                    "match_id": strategy_id,
                    "side": "auto",
                    "size_mode": payload.size_mode,
                    "size_value": payload.size_value,
                    "order_type": payload.order_type,
                    "cooldown_days": payload.cooldown_days,
                    "max_positions": payload.max_positions,
                    "enabled": True,
                },
                account_id=paper_account_id,
            )
            paper_rule_id = str(saved_rule.get("id") or "")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        paper_watch.sync_from_state(request.app.state, data_dir)

    # 2. Guardian enrollment (idempotent, soft-handles active run or missing enriched date)
    store = _store(request)
    existing_profile = store.get(strategy_id)
    guardian_already_enrolled = existing_profile is not None
    guardian_enrolled = guardian_already_enrolled
    guardian_run_id: str | None = None
    notes: list[str] = []

    if paper_reused:
        notes.append(f"已复用模拟盘观察账户「{paper_account_name}」")
    else:
        notes.append(f"已创建模拟盘观察账户「{paper_account_name}」")

    if not guardian_already_enrolled:
        latest = request.app.state.repo.latest_enriched_date(asset_type)
        if latest is None:
            notes.append(f"{asset_type} enriched 数据暂不可用，跳过守护基线创建")
        else:
            try:
                store.create_baseline(
                    strategy_id,
                    kind="trailing_reference",
                    data_as_of=latest.isoformat(),
                    objective=payload.objective,
                    metrics={},
                )
                guardian_enrolled = True
                notes.append("已加入策略守护")
            except (GuardianStoreValidationError, GuardianStoreError) as exc:
                notes.append(f"加入策略守护失败：{exc}")
    else:
        notes.append("策略已在守护列表中")

    manager = getattr(request.app.state, "guardian_manager", None)
    if guardian_enrolled and manager is not None:
        if _active_run(manager) is None:
            try:
                run = _enqueue_run(manager, request, strategy_ids=[strategy_id])
                guardian_run_id = str(run.get("run_id") or "") or None
            except Exception as exc:  # noqa: BLE001
                notes.append(f"守护首检未立即启动：{exc}")
        else:
            notes.append("当前已有守护任务在运行，已保留入护配置等待下次复验")

    return {
        "ok": True,
        "strategy_id": strategy_id,
        "strategy_name": strategy_name,
        "paper_account_id": paper_account_id,
        "paper_account_name": paper_account_name,
        "paper_rule_id": paper_rule_id,
        "paper_reused": paper_reused,
        "guardian_enrolled": guardian_enrolled,
        "guardian_already_enrolled": guardian_already_enrolled,
        "guardian_run_id": guardian_run_id,
        "note": "；".join(notes),
    }


@router.post("/run")
def run_all(request: Request) -> dict[str, Any]:
    manager = _manager(request)
    _reject_active_run(manager)
    run = _enqueue_run(manager, request, strategy_ids=None)
    return {"ok": True, "run_id": run.get("run_id")}


@router.get("/runs")
def list_runs(request: Request, limit: int = 20) -> dict[str, Any]:
    if not 1 <= limit <= 100:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 100")
    manager = _manager(request)
    try:
        manifests = manager.store.list_runs(limit=limit)
    except (MiningRunStoreError, ValueError) as exc:
        raise HTTPException(status_code=500, detail="failed to read guardian runs") from exc
    return {"items": [_project_run(manager, item) for item in manifests]}


@router.get("/runs/{run_id}")
def get_run(run_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    manifest = manager.store.get(run_id)
    if manifest is None:
        raise HTTPException(status_code=404, detail=f"guardian run not found: {run_id}")
    projected = _project_run(manager, manifest)
    if manifest.get("status") in SUCCESS_RUN_STATUSES:
        projected["summary"] = manager.store.read_summary(run_id)
    return projected


@router.post("/combinations/scan")
def scan_combinations(request: Request) -> dict[str, Any]:
    """触发组合相关性扫描 (守护运行时 mode=combinations, 后台执行)。"""
    manager = _manager(request)
    _reject_active_run(manager)
    config = preferences.get_guardian_schedule()
    req = guardian_request(config)
    req["mode"] = "combinations"
    run = manager.start(
        req,
        {
            **build_guardian_fingerprint(request.app.state.repo),
            "source": "manual",
            "mode": "combinations",
        },
        force=True,
        source="manual",
    )
    return {"ok": True, "run_id": run.get("run_id")}


class GuardianComboCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    a: str
    b: str

    @field_validator("a", "b")
    @classmethod
    def _nonempty(cls, value: str) -> str:
        if not value or len(value) > 120:
            raise ValueError("strategy id must contain 1 to 120 characters")
        return value


@router.post("/combinations/create")
def create_combination(
    payload: GuardianComboCreateRequest, request: Request
) -> dict[str, Any]:
    try:
        result = create_guardian_composite(
            request.app.state.repo.store.data_dir,
            request.app.state.strategy_engine,
            left=payload.a,
            right=payload.b,
            latest_enriched=request.app.state.repo.latest_enriched_date("stock"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if result.get("created"):
        from app.strategy import paper_watch

        paper_watch.sync_from_state(request.app.state, request.app.state.repo.store.data_dir)
    return result


@router.get("/config")
def get_config() -> dict[str, Any]:
    return preferences.get_guardian_schedule()


@router.patch("/config")
def update_config(payload: GuardianConfigPatch) -> dict[str, Any]:
    current = preferences.get_guardian_schedule()
    updates = payload.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="at least one guardian config field is required")
    merged = {**current, **updates}
    try:
        return preferences.set_guardian_schedule(
            merged["guardian_schedule_enabled"],
            merged["guardian_watch_pct"],
            merged["guardian_retire_pct"],
            merged["guardian_k_max"],
            merged["lab_mined_slot_limit"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _active_run(manager: MiningJobManager) -> dict[str, Any] | None:
    manifests = manager.store.list_runs(limit=1, statuses=ACTIVE_RUN_STATUSES)
    if not manifests:
        return None
    return _project_run(manager, manifests[0])


def _reject_active_run(manager: MiningJobManager) -> None:
    if manager.store.list_runs(limit=1, statuses=ACTIVE_RUN_STATUSES):
        raise HTTPException(status_code=409, detail="已有守护复验任务在运行")


def _enqueue_run(
    manager: MiningJobManager,
    request: Request,
    *,
    strategy_ids: list[str] | None,
) -> dict[str, Any]:
    config = preferences.get_guardian_schedule()
    req = guardian_request(config)
    req["strategy_ids"] = strategy_ids
    fingerprint = {
        **build_guardian_fingerprint(request.app.state.repo),
        "source": "manual",
        "strategy_ids": strategy_ids,
    }
    return manager.start(req, fingerprint, force=True, source="manual")


def _project_run(manager: MiningJobManager, manifest: Mapping[str, Any]) -> dict[str, Any]:
    run_id = str(manifest["run_id"])
    summary = manager.store.read_summary(run_id)
    return {
        "run_id": run_id,
        "status": manifest.get("status"),
        "request": manifest.get("request") or {},
        "created_at": manifest.get("created_at"),
        "updated_at": manifest.get("updated_at"),
        "started_at": manifest.get("started_at"),
        "finished_at": manifest.get("finished_at"),
        "error": manifest.get("error"),
        "progress": (
            summary.get("progress")
            if isinstance(summary.get("progress"), Mapping)
            else None
        ),
    }


@router.post("/{strategy_id}/ai-attribute")
async def ai_attribute_strategy_decay(strategy_id: str, request: Request) -> dict[str, Any]:
    """结合市场环境变化与守护复验记录，归因策略衰减原因（风格逆风 vs 逻辑失效）。"""
    import json

    from app.services import ai_provider, regime_builder, trader_profile

    store = _store(request)
    try:
        profile = store.get(strategy_id)
    except GuardianStoreError as exc:
        raise HTTPException(status_code=500, detail="failed to read guardian profile") from exc
    if profile is None:
        raise HTTPException(status_code=404, detail=f"未找到策略守护记录: {strategy_id}")

    data_dir = _data_dir(request)
    regime_dist: dict[str, int] = {}
    latest_regime = None
    try:
        history = regime_builder.load_regime_history(data_dir)
        recent = list(history[-60:]) if history else []
        for row in recent:
            state = str((row or {}).get("state") or (row or {}).get("regime") or "unknown").lower()
            regime_dist[state] = regime_dist.get(state, 0) + 1
        if recent:
            latest_regime = str((recent[-1] or {}).get("state") or (recent[-1] or {}).get("regime") or "") or None
    except Exception:  # noqa: BLE001
        pass

    checks = list(profile.get("checks") or [])
    last_check = _project_last_check(checks[-1] if checks else None)
    weak_days = sum(v for k, v in regime_dist.items() if k in {"weak", "lean_weak", "bear", "defensive", "panic"})
    total_days = sum(regime_dist.values())
    status = str(profile.get("status") or "active")

    if not checks:
        verdict = "insufficient_data"
        summary = "尚无守护复验记录，建议先运行一次复验后再做衰减归因。"
    elif total_days >= 10 and weak_days / total_days >= 0.5 and status == "watch":
        verdict = "style_headwind"
        summary = (
            f"近 {total_days} 个交易日中偏弱环境占 {weak_days} 天（最新：{latest_regime or '未知'}），"
            "当前 watch 预警更倾向于市场风格逆风，建议先降仓观察。"
        )
    elif status in {"retired", "watch"}:
        verdict = "logic_decay"
        summary = (
            f"策略当前处于 {status} 状态，且并非以持续偏弱环境为主导（偏弱 {weak_days}/{total_days or 0} 天），"
            "需重点核查入场逻辑失效或参数过拟合。"
        )
    else:
        verdict = "healthy"
        summary = "策略当前运行状态正常，未触发衰减预警。"

    ai_analysis = None
    ai_used = False
    ai_error = None
    if ai_provider.ai_configured():
        try:
            trader_block = trader_profile.format_profile_prompt_block(trader_profile.load_global_profile(data_dir))
            prompt = (
                "你是量化策略守护评审专家，请根据以下客观记录判断策略回撤/衰减更属于「风格暂时逆风」还是「逻辑失效」，"
                "并给出 3 条可执行建议（简体中文 Markdown，不编造缺失数据）。\n\n"
                f"策略 ID: {strategy_id}\n守护状态: {status}\n基础分类: {verdict}\n"
                f"最近复验: {json.dumps(last_check, ensure_ascii=False)}\n"
                f"近 60 日市场环境分布: {json.dumps(regime_dist, ensure_ascii=False)}\n"
                f"最新市场环境: {latest_regime or '缺失'}\n"
                f"{trader_block}"
            )
            ai_analysis = await ai_provider.generate_ai_text(
                [
                    {"role": "system", "content": "输出客观、严谨、简明的中文策略衰减归因报告。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,
                max_tokens=1500,
                task="guardian.attribute",
            )
            ai_used = True
        except Exception as exc:  # noqa: BLE001
            ai_error = str(exc)

    return {
        "strategy_id": strategy_id,
        "status": status,
        "verdict": verdict,
        "summary": summary,
        "latest_regime": latest_regime,
        "regime_distribution_60d": regime_dist,
        "last_check": last_check,
        "ai_used": ai_used,
        "ai_analysis": ai_analysis,
        "ai_error": ai_error,
    }
