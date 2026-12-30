"""今日作战室 (Cockpit) 轻量聚合 API (/api/cockpit)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.market_time import cn_today
from app.services import journal as journal_svc
from app.services.cockpit import build_cockpit_snapshot

router = APIRouter(prefix="/api/cockpit", tags=["cockpit"])


class QuickPlanRequest(BaseModel):
    symbol: str = ""
    target: str = ""
    condition_type: str = "text"
    trigger_value: float | None = None
    condition: str = ""
    action: str = ""
    stop_price: float | None = Field(default=None, gt=0)
    target_price: float | None = Field(default=None, gt=0)
    trade_date: str | None = None
    create_monitor: bool = False


def _format_plan_condition(condition_type: str, trigger_value: float | None) -> str:
    if trigger_value is None:
        return ""
    if condition_type == "price_above":
        return f"突破 ¥{trigger_value:g}"
    if condition_type == "price_below":
        return f"跌破 ¥{trigger_value:g}"
    if condition_type == "pct_above":
        return f"涨幅 ≥ {trigger_value:g}%"
    if condition_type == "pct_below":
        return f"跌幅 ≤ {trigger_value:g}%"
    return ""


@router.get("/snapshot")
def get_cockpit_snapshot(
    request: Request,
    session: str | None = Query(
        default=None,
        description="可选手动覆盖时段: pre_open | auction | intraday | tail | post_close",
    ),
):
    repo = getattr(request.app.state, "repo", None)
    quote_service = getattr(request.app.state, "quote_service", None)
    strategy_engine = getattr(request.app.state, "strategy_engine", None)
    data_dir = repo.store.data_dir
    return build_cockpit_snapshot(
        repo,
        quote_service,
        data_dir,
        session_override=session,
        strategy_engine=strategy_engine,
    )


@router.post("/quick-plan")
def create_quick_plan(req: QuickPlanRequest, request: Request):
    """在作战室直接追加一条 If-Then 预案, 可选同步创建盘中监控规则."""
    from app.api.monitor_rules import _sync_engine
    from app.services import preferences

    day = (req.trade_date or "").strip() or cn_today().isoformat()
    symbol = (req.symbol or "").strip().upper()
    ctype = (req.condition_type or "text").strip()
    if ctype not in journal_svc.PLAN_CONDITION_TYPES:
        raise HTTPException(400, f"不支持的触发条件类型: {ctype}")

    condition_text = (req.condition or "").strip()
    if not condition_text and ctype != "text" and req.trigger_value is not None:
        condition_text = _format_plan_condition(ctype, req.trigger_value)

    if ctype != "text" and req.trigger_value is None:
        raise HTTPException(400, "结构化触发条件必须填写阈值")

    payload = {
        "symbol": symbol,
        "target": (req.target or "").strip() or symbol,
        "condition_type": ctype,
        "trigger_value": req.trigger_value,
        "condition": condition_text,
        "action": (req.action or "").strip(),
        "stop_price": req.stop_price,
        "target_price": req.target_price,
    }

    try:
        plan, entry = journal_svc.append_tomorrow_plan(day, payload)
    except ValueError as err:
        raise HTTPException(400, str(err)) from err

    rule = None
    repo = getattr(request.app.state, "repo", None)
    guardrail_warnings: list[dict[str, str]] = []
    if repo is not None:
        try:
            from app.services import regime_builder, trader_profile

            data_dir = repo.store.data_dir
            regime_state = None
            try:
                hist = regime_builder.load_regime_history(data_dir)
                if hist:
                    regime_state = str((hist[-1] or {}).get("state") or (hist[-1] or {}).get("regime") or "")
            except Exception:  # noqa: BLE001
                regime_state = None
            guardrail_warnings = trader_profile.check_plan_against_profile(
                plan,
                trader_profile.load_global_profile(data_dir),
                regime=regime_state,
            )
        except Exception:  # noqa: BLE001
            guardrail_warnings = []
    if (
        req.create_monitor
        and plan.get("symbol")
        and plan.get("condition_type") != "text"
        and plan.get("trigger_value") is not None
        and repo is not None
    ):
        try:
            res = journal_svc.plan_to_monitor_rule(
                day,
                plan["id"],
                repo.store.data_dir,
                repo,
                default_channels=preferences.get_webhook_default_channels(),
            )
            rule = res.get("rule")
            entry = res.get("entry") or entry
            plan = next(
                (p for p in (entry.get("tomorrow_plans") or []) if p.get("id") == plan.get("id")),
                plan,
            )
            _sync_engine(request)
        except (KeyError, ValueError) as err:
            raise HTTPException(400, str(err)) from err

    return {
        "ok": True,
        "trade_date": day,
        "plan": plan,
        "rule": rule,
        "entry": entry,
        "guardrail_warnings": guardrail_warnings,
    }


@router.get("/trader-profile")
def get_trader_profile(request: Request) -> dict:
    """获取当前全局个人交易画像。"""
    from app.services import trader_profile

    data_dir = request.app.state.repo.store.data_dir
    return {
        "profile": trader_profile.load_global_profile(data_dir),
        "discipline_scorecard": trader_profile.compute_discipline_scorecard(data_dir, days=30),
    }


@router.put("/trader-profile")
def put_trader_profile(body: dict, request: Request) -> dict:
    """保存或更新全局个人交易画像。"""
    from app.services import trader_profile

    data_dir = request.app.state.repo.store.data_dir
    try:
        saved = trader_profile.save_global_profile(data_dir, body)
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    return {"ok": True, "profile": saved}


@router.delete("/trader-profile")
def delete_trader_profile(request: Request) -> dict:
    """清空全局个人交易画像。"""
    from app.services import trader_profile

    data_dir = request.app.state.repo.store.data_dir
    return {"ok": True, "deleted": trader_profile.clear_global_profile(data_dir)}


@router.get("/memory/search")
def search_memory(
    request: Request,
    q: str = Query(default=""),
    regime: str = Query(default=""),
    tag: str = Query(default=""),
    symbol: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    limit: int = Query(default=20, ge=1, le=50),
) -> dict:
    """跨模块检索交易记忆（已平仓交易、复盘日志、AI 诊断会话、策略守护状态）。"""
    from app.services import research_index

    data_dir = request.app.state.repo.store.data_dir
    return research_index.search_trading_memory(
        data_dir,
        query=q,
        regime=regime,
        tag=tag,
        symbol=symbol,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
    )


@router.post("/memory/rebuild")
def rebuild_memory_index(request: Request) -> dict:
    """从权威 JSON 文件幂等重建本地 SQLite 交易记忆索引。"""
    from app.services import research_index

    data_dir = request.app.state.repo.store.data_dir
    strategy_engine = getattr(request.app.state, "strategy_engine", None)
    return {"ok": True, **research_index.rebuild_index(data_dir, strategy_engine=strategy_engine)}


@router.get("/portfolio-risk")
def get_portfolio_risk(request: Request) -> dict:
    """返回组合级风险报告（行业集中度、Regime 仓位上限、日/周回撤熔断）。"""
    repo = getattr(request.app.state, "repo", None)
    quote_service = getattr(request.app.state, "quote_service", None)
    strategy_engine = getattr(request.app.state, "strategy_engine", None)
    data_dir = repo.store.data_dir
    snap = build_cockpit_snapshot(
        repo,
        quote_service,
        data_dir,
        strategy_engine=strategy_engine,
    )
    return {
        "trade_date": snap.get("trade_date"),
        "portfolio_risk": snap.get("portfolio_risk"),
    }
