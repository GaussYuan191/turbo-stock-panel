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

    return {"ok": True, "trade_date": day, "plan": plan, "rule": rule, "entry": entry}
