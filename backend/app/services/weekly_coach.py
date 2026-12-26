"""Weekly personal trading coach report builder (T10).

Works end-to-end without any AI key by producing a structured statistical
Markdown report covering closed trades, behavior PnL attribution, upcoming
cached risk events, and Strategy Guardian warnings. Optionally enhances the
report via ``generate_ai_text_with_tools`` when AI is configured.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.market_time import cn_today
from app.services import cockpit as cockpit_svc
from app.services import journal as journal_svc
from app.services.guardian_store import GuardianStore, GuardianStoreError
from app.strategy import lots as lots_domain

logger = logging.getLogger(__name__)


def _round2(val: float | None) -> float | None:
    return round(float(val), 2) if val is not None else None


def _summarize_period_trades(
    trades: list[dict[str, Any]],
    *,
    start_date: date,
    end_date: date,
) -> dict[str, Any]:
    start_str = start_date.isoformat()
    end_str = end_date.isoformat()
    period = [
        t for t in trades
        if start_str <= str(t.get("sell_date") or "")[:10] <= end_str
    ]
    if not period:
        return {
            "count": 0,
            "win_count": 0,
            "loss_count": 0,
            "win_rate_pct": None,
            "total_pnl": 0.0,
            "total_fees": 0.0,
            "avg_r_multiple": None,
            "best_trade": None,
            "worst_trade": None,
            "trades": [],
        }

    pnls = [float(t.get("realized_pnl") or 0.0) for t in period]
    fees = [float(t.get("fees") or 0.0) for t in period]
    r_vals = [
        float(t["r_multiple"])
        for t in period
        if isinstance(t.get("r_multiple"), (int, float))
    ]
    wins = sum(1 for p in pnls if p > 0)
    losses = sum(1 for p in pnls if p < 0)

    def _brief(t: dict[str, Any]) -> dict[str, Any]:
        return {
            "symbol": t.get("symbol"),
            "sell_date": str(t.get("sell_date") or "")[:10],
            "realized_pnl": round(float(t.get("realized_pnl") or 0.0), 2),
            "realized_pnl_pct": round(float(t.get("realized_pnl_pct") or 0.0), 2),
            "r_multiple": t.get("r_multiple"),
            "behavior_tags": list(t.get("behavior_tags") or []),
            "note": t.get("note") or "",
        }

    best = max(period, key=lambda t: float(t.get("realized_pnl") or 0.0))
    worst = min(period, key=lambda t: float(t.get("realized_pnl") or 0.0))

    return {
        "count": len(period),
        "win_count": wins,
        "loss_count": losses,
        "win_rate_pct": round((wins / len(period)) * 100.0, 1),
        "total_pnl": round(sum(pnls), 2),
        "total_fees": round(sum(fees), 2),
        "avg_r_multiple": round(sum(r_vals) / len(r_vals), 2) if r_vals else None,
        "best_trade": _brief(best),
        "worst_trade": _brief(worst),
        "trades": [_brief(t) for t in period[:30]],
    }


def _load_guardian_summary(
    data_dir: Path,
    strategy_engine: Any = None,
) -> dict[str, Any]:
    try:
        profiles = GuardianStore(data_dir).list_profiles()
    except GuardianStoreError:
        return {"total": 0, "active": 0, "watch": 0, "retired": 0, "warnings": []}

    active = 0
    watch = 0
    retired = 0
    warnings: list[dict[str, Any]] = []
    for p in profiles:
        sid = str(p.get("strategy_id") or "")
        st = str(p.get("status") or "active")
        if st == "watch":
            watch += 1
        elif st == "retired":
            retired += 1
        else:
            active += 1
        if st in ("watch", "retired"):
            name = sid
            if strategy_engine is not None:
                try:
                    name = str(strategy_engine.get(sid).meta.get("name") or sid)
                except ValueError:
                    name = sid
            checks = p.get("checks") or []
            last_check = checks[-1] if checks and isinstance(checks[-1], dict) else {}
            warnings.append({
                "strategy_id": sid,
                "name": name,
                "status": st,
                "status_reason": p.get("status_reason"),
                "degradation_pct": last_check.get("degradation_pct"),
                "suggested_action": "建议停用/退役" if st == "retired" else "建议降权观察",
            })

    return {
        "total": len(profiles),
        "active": active,
        "watch": watch,
        "retired": retired,
        "warnings": warnings,
    }


def _build_action_items(
    trade_summary: dict[str, Any],
    top_mistakes: list[dict[str, Any]],
    upcoming_events: list[dict[str, Any]],
    guardian_summary: dict[str, Any],
    avg_discipline: float | None,
) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    if guardian_summary["retired"] > 0:
        names = "、".join(
            w["name"] for w in guardian_summary["warnings"] if w["status"] == "retired"
        )[:60]
        items.append({
            "severity": "danger",
            "title": f"策略守护：{guardian_summary['retired']} 个策略已退役",
            "detail": f"涉及 {names}，建议立即暂停相关模拟盘自动跟单与选股权重。",
        })
    elif guardian_summary["watch"] > 0:
        names = "、".join(
            w["name"] for w in guardian_summary["warnings"] if w["status"] == "watch"
        )[:60]
        items.append({
            "severity": "warning",
            "title": f"策略守护：{guardian_summary['watch']} 个策略进入观察期",
            "detail": f"涉及 {names}，建议降低单笔仓位权重并关注下一次复验结果。",
        })

    if top_mistakes:
        worst_m = top_mistakes[0]
        items.append({
            "severity": "danger",
            "title": f"头号行为漏损：「{worst_m['tag']}」累计 ¥{worst_m['total_pnl']:,.0f}",
            "detail": f"近周期关联 {worst_m['trade_count']} 笔平仓（{worst_m['win_count']}胜/{worst_m['loss_count']}负），下周针对该模式设定硬性冷却或事前体检拦截。",
        })

    if upcoming_events:
        items.append({
            "severity": "warning",
            "title": f"下周持仓/宏观风险事件：{len(upcoming_events)} 项",
            "detail": "盘前通过「今日作战室 → 盘前定调」逐条核查财报、解禁与分红除权窗口。",
        })

    if trade_summary["count"] == 0:
        items.append({
            "severity": "info",
            "title": "本周期暂无已平仓交割记录",
            "detail": "可通过「持仓提醒 → 导入同花顺交割单」或平仓归档补充实盘闭环数据。",
        })
    elif trade_summary["win_rate_pct"] is not None and trade_summary["win_rate_pct"] < 40.0:
        items.append({
            "severity": "warning",
            "title": f"本周期胜率偏低 ({trade_summary['win_rate_pct']}%)",
            "detail": "建议回查入场前「仓位体检」是否全部通过，暂停逆风市场阶段追高。",
        })

    if avg_discipline is not None and 0 < avg_discipline < 3.5:
        items.append({
            "severity": "warning",
            "title": f"平均纪律评分偏低 ({avg_discipline}/5.0)",
            "detail": "下周优先把「复盘明日预案」结构化转为盘中监控规则，减少盘中临时决策。",
        })

    if not items:
        items.append({
            "severity": "info",
            "title": "本周风险与纪律整体可控",
            "detail": "继续维持 1R 事前定仓与盘后对账习惯，对盈利模式保持一致性执行。",
        })
    return items


def _render_deterministic_markdown(
    *,
    period_start: str,
    period_end: str,
    days: int,
    trade_summary: dict[str, Any],
    discipline_summary: dict[str, Any],
    top_mistakes: list[dict[str, Any]],
    top_positives: list[dict[str, Any]],
    upcoming_events: list[dict[str, Any]],
    guardian_summary: dict[str, Any],
    action_items: list[dict[str, str]],
) -> str:
    lines: list[str] = [
        f"# 周度个人交易体检报告（{period_start} ~ {period_end}，近 {days} 天）",
        "",
        "## 1. 实盘战绩概览",
    ]
    if trade_summary["count"] == 0:
        lines.append("- 本统计周期内暂无已平仓交割记录。")
    else:
        r_str = (
            f"{trade_summary['avg_r_multiple']:+.2f}R"
            if trade_summary["avg_r_multiple"] is not None
            else "—"
        )
        lines.extend([
            f"- **已平仓笔数**：{trade_summary['count']} 笔（{trade_summary['win_count']} 胜 / {trade_summary['loss_count']} 负，胜率 **{trade_summary['win_rate_pct']}%**）",
            f"- **累计净盈亏**：**¥{trade_summary['total_pnl']:,.2f}**（税费合计 ¥{trade_summary['total_fees']:,.2f}）",
            f"- **平均 R 倍数**：{r_str}",
        ])
        if trade_summary.get("best_trade"):
            bt = trade_summary["best_trade"]
            lines.append(f"- **最佳一笔**：`{bt['symbol']}` ({bt['sell_date']}) +¥{bt['realized_pnl']:,.2f}")
        if trade_summary.get("worst_trade"):
            wt = trade_summary["worst_trade"]
            lines.append(f"- **最差一笔**：`{wt['symbol']}` ({wt['sell_date']}) ¥{wt['realized_pnl']:,.2f}")

    lines.extend(["", "## 2. 行为与错题漏损排行"])
    avg_disc = discipline_summary.get("avg_discipline_score")
    hit_rate = discipline_summary.get("plan_hit_rate_pct")
    lines.append(
        f"- **平均纪律分**：{avg_disc if avg_disc is not None else '—'}/5.0 ｜ "
        f"**预案兑现率**：{f'{hit_rate}%' if hit_rate is not None else '—'} ｜ "
        f"**复盘篇数**：{discipline_summary.get('window_entries', 0)}"
    )
    if top_mistakes:
        lines.append("")
        lines.append("| 错题标签 | 笔数 | 胜/负 | 累计损益 (¥) | 均笔损益 (¥) |")
        lines.append("| --- | ---: | ---: | ---: | ---: |")
        for m in top_mistakes[:6]:
            lines.append(
                f"| {m['tag']} | {m['trade_count']} | {m['win_count']}/{m['loss_count']} | "
                f"{m['total_pnl']:,.2f} | {m['avg_pnl']:,.2f} |"
            )
    else:
        lines.append("- 暂无带负收益的行为标签记录。")

    if top_positives:
        pos_str = "、".join(
            f"{p['tag']}(+¥{p['total_pnl']:,.0f}, {p['trade_count']}笔)"
            for p in top_positives[:4]
        )
        lines.append(f"- **正向贡献标签**：{pos_str}")

    lines.extend(["", "## 3. 下周持仓与宏观事件雷区（未来 7 日缓存）"])
    if not upcoming_events:
        lines.append("- 未来 7 日缓存中未检测到持仓相关风险事件。")
    else:
        for ev in upcoming_events[:12]:
            d = ev.get("date") or ""
            sym = ev.get("symbol") or ev.get("category") or "市场"
            title = ev.get("title") or ev.get("event_type") or ""
            lines.append(f"- `{d}` **{sym}** — {title}")

    lines.extend(["", "## 4. 策略守护健康度"])
    lines.append(
        f"- 在护策略总数：**{guardian_summary['total']}** "
        f"（正常 {guardian_summary['active']} / 观察 {guardian_summary['watch']} / 退役 {guardian_summary['retired']}）"
    )
    for w in guardian_summary["warnings"][:8]:
        deg = w.get("degradation_pct")
        deg_str = f"退化 {deg * 100:.1f}%" if isinstance(deg, (int, float)) else "待复验"
        lines.append(
            f"- **{w['name']}** (`{w['strategy_id']}`)：{w['status']} · {deg_str} · {w['suggested_action']}"
        )

    lines.extend(["", "## 5. 下周行动清单"])
    for item in action_items:
        badge = {"danger": "[高优]", "warning": "[关注]", "info": "[常规]"}.get(item["severity"], "[提示]")
        lines.append(f"- {badge} **{item['title']}**：{item['detail']}")

    return "\n".join(lines)


def build_weekly_coach_report(
    data_dir: Path,
    *,
    strategy_engine: Any = None,
    days: int = 7,
    today: date | None = None,
) -> dict[str, Any]:
    """Build deterministic weekly trading coach snapshot and Markdown report."""
    cur_date = today if today is not None else cn_today()
    period_start = cur_date - timedelta(days=max(days, 1) - 1)

    all_closed = lots_domain.load_closed_trades(data_dir)
    trade_summary = _summarize_period_trades(
        all_closed,
        start_date=period_start,
        end_date=cur_date,
    )

    stats = journal_svc.build_journal_stats(days=max(days, 5))
    attribution = list(stats.get("behavior_pnl_attribution") or [])
    top_mistakes = sorted(
        [a for a in attribution if float(a.get("total_pnl") or 0.0) < 0 and not a.get("is_good")],
        key=lambda a: float(a.get("total_pnl") or 0.0),
    )[:8]
    top_positives = sorted(
        [a for a in attribution if float(a.get("total_pnl") or 0.0) > 0],
        key=lambda a: float(a.get("total_pnl") or 0.0),
        reverse=True,
    )[:6]

    open_lots = lots_domain.load_all(data_dir)
    open_symbols = sorted({str(lot.get("symbol") or "").strip() for lot in open_lots if lot.get("symbol")})
    names = {sym: sym for sym in open_symbols}
    upcoming_res = cockpit_svc.load_cached_calendar_events(
        data_dir,
        open_symbols,
        names,
        cur_date,
        days=7,
        include_macro=True,
        include_ledger=True,
    )
    upcoming_events = list(upcoming_res.get("items") or []) if isinstance(upcoming_res, dict) else []

    guardian_summary = _load_guardian_summary(data_dir, strategy_engine=strategy_engine)
    discipline_summary = {
        "window_entries": stats.get("window_entries", 0),
        "avg_discipline_score": stats.get("avg_discipline_score"),
        "plan_hit_rate_pct": (stats.get("plan_verdict_summary") or {}).get("hit_rate_pct"),
        "mistake_counts": stats.get("mistake_counts") or [],
        "good_tag_counts": stats.get("good_tag_counts") or [],
    }
    action_items = _build_action_items(
        trade_summary,
        top_mistakes,
        upcoming_events,
        guardian_summary,
        discipline_summary["avg_discipline_score"],
    )
    deterministic_markdown = _render_deterministic_markdown(
        period_start=period_start.isoformat(),
        period_end=cur_date.isoformat(),
        days=days,
        trade_summary=trade_summary,
        discipline_summary=discipline_summary,
        top_mistakes=top_mistakes,
        top_positives=top_positives,
        upcoming_events=upcoming_events,
        guardian_summary=guardian_summary,
        action_items=action_items,
    )

    return {
        "period_start": period_start.isoformat(),
        "period_end": cur_date.isoformat(),
        "days": days,
        "generated_at": cur_date.isoformat(),
        "closed_trades_summary": {k: v for k, v in trade_summary.items() if k != "trades"},
        "discipline_summary": discipline_summary,
        "top_costly_mistakes": top_mistakes,
        "top_positive_tags": top_positives,
        "upcoming_events": upcoming_events[:20],
        "upcoming_events_count": len(upcoming_events),
        "open_symbols_count": len(open_symbols),
        "guardian_summary": guardian_summary,
        "action_items": action_items,
        "deterministic_markdown": deterministic_markdown,
        "markdown": deterministic_markdown,
        "ai_enhanced": False,
        "ai_status": "disabled",
        "ai_note": None,
        "_trades_detail": trade_summary["trades"],
        "_open_symbols": open_symbols,
    }


async def generate_weekly_coach_report(
    data_dir: Path,
    *,
    strategy_engine: Any = None,
    days: int = 7,
    use_ai: bool = True,
    today: date | None = None,
) -> dict[str, Any]:
    """Generate weekly trading coach report with optional AI tool-assisted synthesis."""
    report = build_weekly_coach_report(
        data_dir,
        strategy_engine=strategy_engine,
        days=days,
        today=today,
    )
    trades_detail = report.pop("_trades_detail", [])
    open_symbols = report.pop("_open_symbols", [])

    if not use_ai:
        report["ai_status"] = "disabled"
        report["ai_note"] = "已关闭 AI 增强，当前为纯统计结构化周报。"
        return report

    from app.services import ai_provider

    if not ai_provider.ai_configured():
        report["ai_status"] = "unconfigured"
        report["ai_note"] = "未配置 AI 模型，已自动生成纯统计结构化体检周报。"
        return report

    system_prompt = (
        "你是一位冷静、直击要害的资深交易教练。"
        "请基于交易员真实的周度已平仓统计、错题标签金额化排行、下周事件雷区和策略守护状态，"
        "输出一份可执行的《周度个人交易体检报告》（Markdown，700-1000字）。"
        "严禁空泛说教，严禁给出具体个股买卖推荐。"
    )
    user_prompt = (
        "以下是本周统计摘要（Markdown 基线版）：\n\n"
        + report["deterministic_markdown"]
        + "\n\n如需核对单笔交割明细或持仓事件，可调用提供的只读工具，然后给出精炼且数据严密的教练复盘与下周3条硬性纪律。"
    )
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_weekly_closed_trades_detail",
                "description": "获取本周期内已平仓交易的单笔明细（最多30笔）",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_open_positions_and_events",
                "description": "获取当前未平仓标的列表及未来7日缓存风险事件明细",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        },
    ]

    async def _exec_tool(name: str, _args: dict[str, Any]) -> dict[str, Any]:
        if name == "get_weekly_closed_trades_detail":
            return {"ok": True, "result": {"trades": trades_detail}}
        if name == "get_open_positions_and_events":
            return {
                "ok": True,
                "result": {
                    "open_symbols": open_symbols,
                    "upcoming_events": report["upcoming_events"],
                },
            }
        return {"ok": False, "error": f"unknown tool: {name}"}

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    try:
        try:
            msgs = await ai_provider.generate_ai_text_with_tools(
                messages,
                tools,
                execute_tool=_exec_tool,
                temperature=0.35,
                max_tokens=None,
                max_rounds=3,
            )
            final_text = ""
            for m in reversed(msgs):
                if m.get("role") == "assistant" and (m.get("content") or "").strip():
                    final_text = str(m["content"]).strip()
                    break
        except ai_provider.AIToolProtocolError:
            final_text = (await ai_provider.generate_ai_text(
                messages,
                temperature=0.35,
                max_tokens=None,
            )).strip()

        if final_text:
            report["markdown"] = final_text
            report["ai_enhanced"] = True
            report["ai_status"] = "enhanced"
            report["ai_note"] = "已结合 AI 教练深度分析生成。"
        else:
            report["ai_status"] = "fallback"
            report["ai_note"] = "AI 未返回有效正文，已自动回退至纯统计结构化周报。"
    except Exception as exc:  # noqa: BLE001
        logger.warning("weekly coach AI enhancement failed, falling back: %s", exc)
        report["ai_status"] = "fallback"
        report["ai_note"] = f"AI 调用失败，已自动回退至纯统计结构化周报：{exc}"

    return report
