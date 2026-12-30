"""AI orchestration service for trade diagnosis, strategy generation, refinement, and saving."""
from __future__ import annotations

import contextlib
import json
import logging
import re
import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import Request

from app.api.strategy import (
    StrategyCodeSaveRequest,
    StrategyCodeValidateRequest,
    _extract_required_features,
    _missing_custom_signals,
    _prepare_strategy_code,
    _save_strategy_code,
    publish_ai_strategy,
)
from app.services import ai_provider, ai_router
from app.strategy import custom_signals
from app.strategy.ai_generator import GUIDE_PATH, AIStrategyGenerator

from . import store
from .parser import sanitize_for_llm
from .schemas import (
    AIAnalyzeRequest,
    AICritiqueABRequest,
    GenerateStrategyRequest,
    RefineStrategyRequest,
    SaveStrategyRequest,
)

logger = logging.getLogger(__name__)

_PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
_FENCE_RE = re.compile(r"```(?P<lang>[a-zA-Z0-9_-]*)\r?\n(?P<body>.*?)```", re.DOTALL)
_MAX_REPAIR_ATTEMPTS = 2


def task_ai_status(task: str) -> dict[str, Any]:
    """Match the provider/model actually selected by generate/stream; never return keys."""
    override = ai_router.resolve_profile_override(task)
    if override is None:
        return {"ai_configured": ai_provider.ai_configured(), "ai_provider": ai_provider.current_ai_provider(),
                "ai_model": ai_provider.current_ai_model()}
    provider = override["provider"]
    cli_models = {ai_provider.CODEX_CLI_PROVIDER: ai_provider.current_codex_model,
                  ai_provider.CLAUDE_CLI_PROVIDER: ai_provider.current_claude_model,
                  ai_provider.GEMINI_CLI_PROVIDER: ai_provider.current_gemini_model}
    return {"ai_configured": ai_provider.ai_configured(provider) if provider in cli_models else True,
            "ai_provider": provider,
            "ai_model": override["model"] or (cli_models[provider]() if provider in cli_models else "")}


def _read_prompt(name: str) -> str:
    path = _PROMPTS_DIR / name
    return path.read_text(encoding="utf-8")


def _build_strategy_guide_context(data_dir: Path) -> str:
    parts: list[str] = []
    if GUIDE_PATH.is_file():
        parts.append(GUIDE_PATH.read_text(encoding="utf-8"))
    try:
        sigs = custom_signals.load_all(data_dir)
    except Exception:  # noqa: BLE001
        sigs = []
    compiled = custom_signals.build_expressions(sigs)
    labels: dict[str, str] = {}
    for s in sigs:
        if s.get("enabled") is False:
            continue
        try:
            col = custom_signals.resolve_column(s)
        except Exception:  # noqa: BLE001
            continue
        if col in compiled:
            labels[col] = s.get("name") or s.get("id") or col
    signal_cols = sorted(col for col in compiled if col.startswith(("signal_", "csg_")))
    if signal_cols:
        lines = ["", "## 当前可用信号（仅可引用下列列名）"]
        for col in signal_cols:
            label = labels.get(col)
            lines.append(f"- `{col}`：{label}" if label else f"- `{col}`")
        parts.append("\n".join(lines))
    else:
        parts.append("\n## 当前可用信号\n（暂无可用信号；ENTRY_SIGNALS / EXIT_SIGNALS 请写 `[]`，在过滤函数中实现逻辑）")
    return "\n\n".join(parts)


def _extract_json_block(text: str) -> dict[str, Any]:
    blocks = list(_FENCE_RE.finditer(text or ""))
    for m in reversed(blocks):
        lang = (m.group("lang") or "").strip().lower()
        if lang in ("json", ""):
            raw = m.group("body").strip()
            if not raw.startswith("{"):
                continue
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue
    return {}


def _extract_python_code(text: str) -> str:
    blocks = list(_FENCE_RE.finditer(text or ""))
    for m in blocks:
        lang = (m.group("lang") or "").strip().lower()
        if lang in ("python", "py"):
            return m.group("body").strip()
    if blocks:
        return blocks[0].group("body").strip()
    return (text or "").strip()


def _strip_trailing_json_fence(text: str) -> str:
    """Keep human-readable markdown cleanly separated from the trailing JSON payload."""
    blocks = list(_FENCE_RE.finditer(text or ""))
    if not blocks:
        return (text or "").strip()
    last = blocks[-1]
    if (last.group("lang") or "").strip().lower() == "json":
        return (text[: last.start()] + text[last.end() :]).rstrip()
    return (text or "").strip()


def _validate_generated_code(code: str, strategy_id: str, data_dir: Path) -> tuple[bool, str | None, str, dict[str, Any]]:
    try:
        prepared = _prepare_strategy_code(
            StrategyCodeValidateRequest(code=code, strategy_id=strategy_id)
        )
        norm_code = prepared["code"]
        meta = prepared["meta"]
        gen_check = AIStrategyGenerator(data_dir=data_dir).validate_code(norm_code)
        if not gen_check["valid"]:
            return False, gen_check["error"], norm_code, meta
        missing = _missing_custom_signals(data_dir, _extract_required_features(norm_code, meta))
        if missing:
            return False, f"引用了未定义或未启用的信号: {', '.join(sorted(missing))}", norm_code, meta
        return True, None, norm_code, meta
    except Exception as exc:  # noqa: BLE001
        return False, str(exc), code, {}


def _extract_risk_summary(code: str) -> dict[str, Any]:
    """Extract top-level numeric risk constants safely via regex (no exec)."""
    out: dict[str, Any] = {}
    patterns = {
        "stop_loss": r"(?m)^STOP_LOSS\s*=\s*(-?\d+(?:\.\d+)?)",
        "take_profit": r"(?m)^TAKE_PROFIT\s*=\s*(-?\d+(?:\.\d+)?)",
        "trailing_stop": r"(?m)^TRAILING_STOP\s*=\s*(-?\d+(?:\.\d+)?)",
        "trailing_take_profit_activate": r"(?m)^TRAILING_TAKE_PROFIT_ACTIVATE\s*=\s*(-?\d+(?:\.\d+)?)",
        "trailing_take_profit_drawdown": r"(?m)^TRAILING_TAKE_PROFIT_DRAWDOWN\s*=\s*(-?\d+(?:\.\d+)?)",
        "max_hold_days": r"(?m)^MAX_HOLD_DAYS\s*=\s*(\d+)",
    }
    for key, pat in patterns.items():
        m = re.search(pat, code or "")
        if m:
            raw = m.group(1)
            out[key] = int(raw) if key == "max_hold_days" else float(raw)
    return out


async def analyze_stream(req: AIAnalyzeRequest) -> AsyncIterator[dict[str, Any]]:
    if not task_ai_status("trade_ai.diagnose")["ai_configured"]:
        yield {"type": "error", "message": "尚未配置 AI 服务，请前往「设置 → AI 配置」填写 API Key 或启用 Codex CLI。"}
        return

    system_prompt = _read_prompt("diagnose_system.md")
    sanitized_diag, sanitized_profile = sanitize_for_llm(
        req.diagnosis,
        req.profile.model_dump(),
        privacy_mode=req.privacy_mode,
    )
    user_content = (
        "以下是脱敏后的交割单客观统计诊断结果（diagnosis）：\n"
        f"```json\n{json.dumps(sanitized_diag, ensure_ascii=False, indent=2)}\n```\n\n"
        "以下是用户自述的交易习惯、买点、卖点与要求（profile）：\n"
        f"```json\n{json.dumps(sanitized_profile, ensure_ascii=False, indent=2)}\n```\n\n"
        "请严格按照系统提示输出 4 部分诊断报告，并在最后附上标准 json 代码块。"
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]

    yield {
        "type": "meta",
        "privacy_mode": req.privacy_mode,
        "model": task_ai_status("trade_ai.diagnose")["ai_model"],
    }

    chunks: list[str] = []
    try:
        async for delta in ai_provider.stream_ai_text(
            messages,
            temperature=0.3,
            max_tokens=None,
            prefer_final_answer=True,
            task="trade_ai.diagnose",
        ):
            chunks.append(delta)
            yield {"type": "delta", "content": delta}
    except Exception as exc:  # noqa: BLE001
        logger.warning("trade_ai_analysis analyze_stream error: %s", exc)
        yield {"type": "error", "message": f"AI 诊断调用失败：{exc}"}
        return

    full_text = "".join(chunks)
    structured = _extract_json_block(full_text)
    clean_md = _strip_trailing_json_fence(full_text)
    yield {
        "type": "structured",
        "markdown": clean_md,
        "consistency_rows": structured.get("consistency_rows") or [],
        "suggestions": structured.get("suggestions") or [],
    }
    yield {"type": "done"}


async def _run_code_generation_with_repair(
    messages: list[dict[str, str]],
    strategy_id: str,
    data_dir: Path,
) -> AsyncIterator[dict[str, Any]]:
    current_messages = list(messages)
    last_code = ""
    last_error: str | None = None
    last_meta: dict[str, Any] = {}
    last_notes: dict[str, Any] = {}

    for attempt in range(_MAX_REPAIR_ATTEMPTS + 1):
        if attempt == 0:
            yield {"type": "status", "message": "正在生成策略代码…", "attempt": attempt}
        else:
            yield {
                "type": "status",
                "message": f"策略校验未通过，正在进行第 {attempt}/{_MAX_REPAIR_ATTEMPTS} 次自动修复…",
                "attempt": attempt,
            }

        try:
            raw_text = await ai_provider.generate_ai_text(
                current_messages,
                temperature=0.2,
                max_tokens=None,
                task="trade_ai.strategy_gen",
            )
        except Exception as exc:  # noqa: BLE001
            yield {"type": "error", "message": f"AI 策略生成失败：{exc}"}
            return

        code = _extract_python_code(raw_text)
        extra_meta = _extract_json_block(raw_text)
        last_code = code
        last_notes = extra_meta

        valid, err, norm_code, meta = _validate_generated_code(code, strategy_id, data_dir)
        last_error = err
        last_meta = meta
        yield {
            "type": "validation",
            "attempt": attempt,
            "valid": valid,
            "error": err,
        }

        if valid:
            yield {
                "type": "result",
                "strategy_id": strategy_id,
                "code": norm_code,
                "meta": meta,
                "valid": True,
                "error": None,
                "name": extra_meta.get("name") or meta.get("name") or strategy_id,
                "description": extra_meta.get("description") or meta.get("description") or "",
                "summary": extra_meta.get("summary") or "",
                "quantified_rules": extra_meta.get("quantified_rules") or [],
                "manual_notes": extra_meta.get("manual_notes") or [],
                "risk_summary": _extract_risk_summary(norm_code),
            }
            yield {"type": "done"}
            return

        # Feed exact validation error back for repair
        current_messages = [
            *current_messages,
            {"role": "assistant", "content": raw_text},
            {
                "role": "user",
                "content": (
                    f"上一次生成的策略代码未通过系统校验，报错如下：\n{err}\n\n"
                    "请严格修复该问题，保持 META.id 不变，并重新输出完整的 python 代码块与 json 说明块。"
                ),
            },
        ]

    yield {
        "type": "result",
        "strategy_id": strategy_id,
        "code": last_code,
        "meta": last_meta,
        "valid": False,
        "error": last_error,
        "name": last_notes.get("name") or last_meta.get("name") or strategy_id,
        "description": last_notes.get("description") or last_meta.get("description") or "",
        "summary": last_notes.get("summary") or "",
        "quantified_rules": last_notes.get("quantified_rules") or [],
        "manual_notes": last_notes.get("manual_notes") or [],
        "risk_summary": _extract_risk_summary(last_code),
    }
    yield {"type": "done"}


async def generate_strategy_stream(req: GenerateStrategyRequest, data_dir: Path) -> AsyncIterator[dict[str, Any]]:
    if not task_ai_status("trade_ai.strategy_gen")["ai_configured"]:
        yield {"type": "error", "message": "尚未配置 AI 服务，请前往「设置 → AI 配置」完成设置。"}
        return

    strategy_id = (req.strategy_id or "").strip()
    if not strategy_id or not strategy_id.startswith("ai_"):
        suffix = "opt" if req.mode == "optimized" else "base"
        strategy_id = f"ai_ta_{suffix}_{secrets.token_hex(3)}"

    guide = _build_strategy_guide_context(data_dir)
    system_prompt = _read_prompt("strategy_gen_system.md") + "\n\n---\n\n" + guide
    sanitized_diag, sanitized_profile = sanitize_for_llm(
        req.diagnosis,
        req.profile.model_dump(),
        privacy_mode=req.privacy_mode,
    )
    accepted = [s.model_dump() for s in req.accepted_suggestions] if req.mode == "optimized" else []
    mode_label = "AI 优化版（必须吸收已勾选优化建议）" if req.mode == "optimized" else "习惯还原版（忠实还原用户原有习惯）"

    user_content = (
        f"生成模式：`{req.mode}` — {mode_label}\n"
        f"指定 strategy_id：`{strategy_id}`\n\n"
        f"用户交易画像（profile）：\n```json\n{json.dumps(sanitized_profile, ensure_ascii=False, indent=2)}\n```\n\n"
        f"客观诊断报告摘要（diagnosis）：\n```json\n{json.dumps(sanitized_diag, ensure_ascii=False, indent=2)}\n```\n\n"
        f"用户勾选采纳的优化建议（accepted_suggestions）：\n```json\n{json.dumps(accepted, ensure_ascii=False, indent=2)}\n```\n\n"
    )
    # A full earlier report also contains rejected recommendations. Only send accepted items.

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]

    yield {"type": "meta", "strategy_id": strategy_id, "mode": req.mode}
    async for evt in _run_code_generation_with_repair(messages, strategy_id, data_dir):
        yield evt


async def refine_strategy_stream(req: RefineStrategyRequest, data_dir: Path) -> AsyncIterator[dict[str, Any]]:
    if not task_ai_status("trade_ai.strategy_gen")["ai_configured"]:
        yield {"type": "error", "message": "尚未配置 AI 服务，请前往「设置 → AI 配置」完成设置。"}
        return

    guide = _build_strategy_guide_context(data_dir)
    system_prompt = _read_prompt("strategy_refine_system.md") + "\n\n---\n\n" + guide
    messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    for h in req.history[-6:]:
        role = h.get("role")
        content = h.get("content")
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})

    messages.append({
        "role": "user",
        "content": (
            f"当前策略 ID：`{req.strategy_id}`\n"
            f"当前策略源码：\n```python\n{req.code}\n```\n\n"
            f"微调要求：{req.instruction}\n\n"
            "请输出修改后的完整 python 代码块与 json 摘要块。"
        ),
    })

    yield {"type": "meta", "strategy_id": req.strategy_id, "mode": req.mode}
    async for evt in _run_code_generation_with_repair(messages, req.strategy_id, data_dir):
        yield evt


def save_generated_strategy(req: SaveStrategyRequest, request: Request) -> dict[str, Any]:
    """Save AI-generated strategy through the canonical strategy save pipeline."""
    data_dir = request.app.state.repo.store.data_dir
    save_req = StrategyCodeSaveRequest(
        code=req.code,
        strategy_id=req.strategy_id,
        target_source="ai",
        mode=req.mode,
        name=req.name,
        description=req.description,
    )
    saved = _save_strategy_code(save_req, request)
    sid = saved["strategy_id"]
    research_only = bool(saved["research_only"])

    # Critical: save_strategy_code_core marks newly created AI strategies as research_only=True.
    # Flip to published immediately when user requested direct availability in Screener/Backtest.
    if not req.research_only and research_only:
        publish_ai_strategy(sid, request)
        research_only = False

    pair_ids = sid
    if req.pair_strategy_id and req.pair_strategy_id != sid:
        pair_ids = f"{sid},{req.pair_strategy_id}"

    links = {
        "screener": f"/screener?strategy={sid}",
        "backtest": f"/backtest?strategy={sid}",
        "backtest_history": f"/backtest-history?strategy={pair_ids}",
    }

    if req.session_id:
        with contextlib.suppress(ValueError):
            store.append_saved_strategy_to_session(
                data_dir,
                req.session_id,
                {
                    "strategy_id": sid,
                    "name": req.name or (saved.get("meta") or {}).get("name") or sid,
                    "gen_mode": req.gen_mode,
                    "research_only": research_only,
                    "links": links,
                    "saved_at": datetime.now(UTC).isoformat(),
                },
            )

    return {
        "ok": True,
        "strategy_id": sid,
        "path": saved.get("path"),
        "research_only": research_only,
        "meta": saved.get("meta") or {},
        "links": links,
    }


async def critique_ab_stream(req: AICritiqueABRequest) -> AsyncIterator[dict[str, Any]]:
    """Stream AI critique comparing faithful vs optimized A/B regime backtest results."""
    if not task_ai_status("trade_ai.ab_critique")["ai_configured"]:
        yield {"type": "error", "message": "尚未配置 AI 服务，请前往「设置 → AI 配置」完成设置。"}
        return

    system_prompt = _read_prompt("ab_critique_system.md")
    # Critique needs aggregate ratios, not capital, account labels, free text or per-fill records.
    # An explicit allowlist also prevents client-supplied IDs/extra fields entering a prompt.
    def numbers(data: Any, fields: tuple[str, ...]) -> dict[str, Any]:
        return {key: data[key] for key in fields if isinstance(data, dict)
                and key in data and (data[key] is None or type(data[key]) in (int, float))}

    metrics = ("total_return", "annual_return", "max_drawdown", "sharpe", "sortino", "calmar",
               "win_rate", "profit_factor", "n_trades")
    split_metrics = ("is_trades", "is_win_rate_pct", "is_avg_pnl_pct", "oos_trades", "oos_win_rate_pct",
                     "oos_avg_pnl_pct", "win_rate_retention_ratio")
    safe_result: dict[str, Any] = {
        "deltas": numbers(req.ab_result.get("deltas"), metrics),
        "pair_orthogonality": numbers(
            req.ab_result.get("pair_orthogonality"),
            ("pearson_corr", "active_corr", "beta", "r_squared", "alpha_annual", "alpha_tstat", "residual_sharpe", "symbol_jaccard"),
        ),
    }
    for version in ("faithful", "optimized"):
        data = req.ab_result.get(version)
        if not isinstance(data, dict):
            continue
        regimes = data.get("by_regime")
        safe_result[version] = {
            "stats": numbers(data.get("stats"), metrics),
            "oos_split": numbers(data.get("oos_split"), split_metrics),
            "dsr": numbers(data.get("dsr"), ("dsr_probability", "expected_max_sharpe", "n_trials")),
            **numbers(data, ("top3_profit_share_pct",)),
            "by_regime": {r: numbers(regimes.get(r), ("n_trades", "win_rate_pct", "avg_pnl_pct", "total_pnl_pct"))
                          for r in ("strong", "neutral", "weak")} if isinstance(regimes, dict) else {},
        }
    profile_block = ""
    if req.profile is not None:
        profile = req.profile.model_dump(include={"holding_style", "optimization_goal", "entry_fill",
            "exit_fill", "max_positions", "max_exposure_pct", "stop_loss_pct", "take_profit_pct", "max_hold_days"})
        profile_block = f"\n\n交易规则摘要（不含账户和绝对资金）：\n{json.dumps(profile, ensure_ascii=False)}"
    user_content = (
        "以下是「习惯还原版 (faithful)」与「AI 优化版 (optimized)」在同区间/同撮合口径下的对比回测结果"
        "（含按强势/震荡/弱势三段市场环境切分，以及样本内/外与前 3 笔盈利集中度指标）：\n"
        f"```json\n{json.dumps(safe_result, ensure_ascii=False, indent=2)}\n```"
        f"{profile_block}"
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]

    yield {"type": "status", "message": "AI 正在评审 A/B 分环境回测与过拟合风险..."}
    chunks: list[str] = []
    try:
        async for delta in ai_provider.stream_ai_text(
            messages,
            temperature=0.3,
            max_tokens=None,
            task="trade_ai.ab_critique",
        ):
            chunks.append(delta)
            yield {"type": "delta", "content": delta}
    except Exception as exc:  # noqa: BLE001
        yield {"type": "error", "message": f"AI 复核失败: {exc}"}
        return

    full_text = "".join(chunks)
    parsed = _extract_json_block(full_text)
    yield {
        "type": "parsed",
        "markdown": _strip_trailing_json_fence(full_text),
        "verdict": parsed.get("verdict") or "needs_refine",
        "adopt_recommendation": parsed.get("adopt_recommendation") or "",
        "refine_instruction": parsed.get("refine_instruction") or "",
    }
    yield {"type": "done"}
