"""AI 策略迭代器 — 生成 v1 → 跑回测 → 诊断 → 修改, 有界闭环。

只自动化「生成—诊断—修改」, 回测只读、轮次有上限, 最终仍由人拍板
(docs/strategy-iteration.md 第 0/1 节纪律)。产物落盘到 data/strategies/ai/,
不自动上线。复用 ai_generator.AIStrategyGenerator 做生成与校验, 复用
services.tool_catalog 做工具目录 + 回测桥。
"""
from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from pprint import pformat
from typing import Any

from app.market_time import cn_today
from app.services import tool_catalog
from app.services.ai_provider import generate_ai_text_with_tools
from app.strategy import iteration_memory
from app.strategy.ai_generator import _SYSTEM_PREFIX, AIStrategyGenerator, find_meta_assignment

# 每轮 (生成/诊断/修改一次) 内部的工具调用预算: 至少 2 次 LLM 调用
# (1 次发起 run_backtest, 1 次读结果产出改进版), 留少量检索/换参余量。
_CYCLE_TOOL_BUDGET = 4

_ITERATION_SUFFIX = """

--- 工具使用与迭代纪律 ---

你拥有以下工具 (通过 OpenAI function calling 调用):
- list_factors(asset_type?, stable_only?): 检索因子目录 (约 100 个因子)
- list_strategies(): 检索已加载策略目录 (含 research 研究模板)
- list_data_capabilities(): 检索数据源能力
- run_backtest(strategy_id, params?, start?, end?, asset_type?): 回测已保存策略, 返回精简指标 (总收益/年化/最大回撤/夏普/胜率/盈亏比/交易次数等)

迭代纪律 (不可违反):
1. 每轮先用 run_backtest 回测当前草稿, 拿训练期基准指标, 再诊断问题。
2. 一次只改一个主题 (先修一个短板), 改动依据必须来自训练期指标或目录检索结果, 不凭想象调参。
3. 严控自由度: 核心可调参数 ≤ 4 个，避免为修复个别历史回撤点硬编码特例规则。
4. run_backtest 是只读操作且已被锁定在训练区间内, 不修改策略文件; 你只能输出改进后的完整策略代码。
5. 输出改进版代码块前, 请用以下三行精简标记说明 (每行一句):
   [HYPOTHESIS] 一句话假设
   [CHANGE] 本轮唯一改动点
   [EXPECTED] 预期变动的指标
   若已无明显改进空间, 原样输出当前代码。
6. 最终只输出完整策略 Python 文件 (用 ```python 代码块包裹)。
"""

_REGRESS_TOLERANCE = 0.05
_MARKER_RE = {
    "hypothesis": re.compile(r"^\s*\[HYPOTHESIS\]\s*(.+)$", re.MULTILINE | re.IGNORECASE),
    "change": re.compile(r"^\s*\[CHANGE\]\s*(.+)$", re.MULTILINE | re.IGNORECASE),
    "expected": re.compile(r"^\s*\[EXPECTED\]\s*(.+)$", re.MULTILINE | re.IGNORECASE),
}


@dataclass
class IterationRoundRecord:
    round: int
    hypothesis: str = ""
    target_change: str = ""
    stats: dict[str, Any] | None = None
    backtest_error: str | None = None
    delta_vs_best: dict[str, float | int | None] | None = None
    decision: str = "baseline"  # "baseline" | "accept" | "reject" | "error"
    rolled_back: bool = False
    negative_knowledge: str = ""
    code_hash: str = ""
    change_summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _code_hash(code: str) -> str:
    return hashlib.sha256((code or "").strip().encode("utf-8")).hexdigest()[:12]


def _score_train_stats(stats: dict[str, Any] | None) -> float | None:
    """仅用训练期指标计算复合判定分 (缺 n_trades 键时不误判为 0 笔)."""
    if not isinstance(stats, dict) or not stats:
        return None
    if "n_trades" in stats:
        raw_trades = _to_float(stats.get("n_trades"))
        if raw_trades is not None:
            if raw_trades <= 0:
                return -1_000_000.0
            sharpe = _to_float(stats.get("sharpe"))
            base = sharpe if sharpe is not None else (_to_float(stats.get("total_return")) or 0.0)
            dd = _to_float(stats.get("max_drawdown"))
            penalty = 0.5 * max(0.0, abs(dd) - 0.25) if dd is not None else 0.0
            trade_penalty = (1.5 + (5.0 - raw_trades) * 0.25) if raw_trades < 5 else 0.0
            return base - penalty - trade_penalty

    sharpe = _to_float(stats.get("sharpe"))
    base = sharpe if sharpe is not None else _to_float(stats.get("total_return"))
    if base is None:
        return None
    dd = _to_float(stats.get("max_drawdown"))
    penalty = 0.5 * max(0.0, abs(dd) - 0.25) if dd is not None else 0.0
    return base - penalty


def _compute_delta(
    stats: dict[str, Any] | None,
    best_stats: dict[str, Any] | None,
) -> dict[str, float | int | None] | None:
    if not isinstance(stats, dict) or not isinstance(best_stats, dict):
        return None
    delta: dict[str, float | int | None] = {}
    for key in ("sharpe", "max_drawdown", "total_return", "win_rate"):
        cur = _to_float(stats.get(key))
        ref = _to_float(best_stats.get(key))
        delta[key] = round(cur - ref, 4) if (cur is not None and ref is not None) else None
    cur_t = _to_float(stats.get("n_trades"))
    ref_t = _to_float(best_stats.get("n_trades"))
    delta["n_trades"] = int(cur_t - ref_t) if (cur_t is not None and ref_t is not None) else None
    return delta


def _parse_structured_markers(text: str) -> tuple[str, str, str, str]:
    """解析代码块前的 [HYPOTHESIS]/[CHANGE]/[EXPECTED]; 失败自动降级到 _extract_summary."""
    pre = (text or "").split("```", 1)[0].strip()
    hyp_m = _MARKER_RE["hypothesis"].search(pre)
    chg_m = _MARKER_RE["change"].search(pre)
    exp_m = _MARKER_RE["expected"].search(pre)

    hypothesis = hyp_m.group(1).strip()[:160] if hyp_m else ""
    target_change = chg_m.group(1).strip()[:160] if chg_m else ""
    expected = exp_m.group(1).strip()[:160] if exp_m else ""

    if target_change or hypothesis:
        summary = (target_change or hypothesis)[:120]
    else:
        summary = _extract_summary(text)
    return hypothesis, target_change, expected, summary


def _resolve_isolation_windows(
    *,
    train_start: str | None,
    train_end: str | None,
    val_start: str | None,
    val_end: str | None,
    purge_days: int,
    data_dir: Path | None = None,
) -> tuple[str, str, str, str, int]:
    """解析并校验训练期与锁定盲测期边界（中间强制保留 purge_days 自然日隔离）。"""
    purge = max(0, int(purge_days))
    today = cn_today()
    if train_end is None and val_start is None:
        v_end = date.fromisoformat(val_end) if val_end else today
        v_start = v_end - timedelta(days=90)
        t_end = v_start - timedelta(days=purge + 1)
        t_start = date.fromisoformat(train_start) if train_start else (t_end - timedelta(days=245))
    else:
        v_end = date.fromisoformat(val_end) if val_end else today
        if val_start is not None:
            v_start = date.fromisoformat(val_start)
        else:
            v_start = date.fromisoformat(train_end) + timedelta(days=purge + 1)  # type: ignore[arg-type]
        if train_end is not None:
            t_end = date.fromisoformat(train_end)
        else:
            t_end = v_start - timedelta(days=purge + 1)
        t_start = date.fromisoformat(train_start) if train_start else (t_end - timedelta(days=245))

    # 若项目级 Holdout Vault 已启用，确保训练截止日绝不越过盲测仓边界
    if data_dir is not None:
        try:
            from app.backtest.holdout_vault import get_vault_status

            vault = get_vault_status(data_dir, reference_date=today)
            cutoff_str = vault.get("cutoff_date")
            if vault.get("enabled") and cutoff_str:
                cutoff_d = date.fromisoformat(str(cutoff_str)[:10])
                if t_end > cutoff_d:
                    t_end = cutoff_d
                    if v_start <= t_end + timedelta(days=purge):
                        v_start = t_end + timedelta(days=purge + 1)
                    if v_end < v_start:
                        v_end = v_start
                    if t_start >= t_end:
                        t_start = t_end - timedelta(days=245)
        except Exception:  # noqa: BLE001
            pass

    if not (t_start < t_end < v_start <= v_end):
        raise ValueError(
            f"训练/盲测窗口非法: train={t_start}~{t_end}, val={v_start}~{v_end} "
            "(必须满足 train_start < train_end < val_start <= val_end)"
        )
    return t_start.isoformat(), t_end.isoformat(), v_start.isoformat(), v_end.isoformat(), purge


def _clamp_backtest_args(
    args: dict[str, Any],
    *,
    train_start: str,
    train_end: str,
) -> dict[str, Any]:
    """硬钳制 LLM 工具调用的回测窗口，严禁越过 train_end 窥探盲测期。"""
    clamped = dict(args)
    raw_end = clamped.get("end")
    if not raw_end or str(raw_end)[:10] > train_end:
        clamped["end"] = train_end
    raw_start = clamped.get("start")
    if not raw_start:
        clamped["start"] = train_start
    elif str(raw_start)[:10] >= clamped["end"]:
        clamped["start"] = train_start
    return clamped


def _build_holdout_verdict(
    *,
    train_window: tuple[str, str],
    val_window: tuple[str, str],
    purge_days: int,
    train_stats: dict[str, Any] | None,
    holdout_payload: dict[str, Any] | None,
) -> dict[str, Any]:
    base = {
        "train_window": {"start": train_window[0], "end": train_window[1]},
        "val_window": {"start": val_window[0], "end": val_window[1]},
        "purge_days": purge_days,
        "fill": "open_t+1",
        "train_stats": train_stats,
    }
    if not holdout_payload or not holdout_payload.get("ok"):
        return {
            **base,
            "holdout_stats": None,
            "sharpe_degradation": None,
            "return_degradation": None,
            "verdict": "error",
            "reasons": [
                (holdout_payload or {}).get("error") or "盲测回测执行失败"
            ],
        }
    holdout_stats = (holdout_payload.get("result") or {}).get("stats") or {}
    t_sr = _to_float((train_stats or {}).get("sharpe"))
    h_sr = _to_float(holdout_stats.get("sharpe"))
    t_ret = _to_float((train_stats or {}).get("total_return"))
    h_ret = _to_float(holdout_stats.get("total_return"))
    sr_deg = round(t_sr - h_sr, 4) if (t_sr is not None and h_sr is not None) else None
    ret_deg = round(t_ret - h_ret, 4) if (t_ret is not None and h_ret is not None) else None

    reasons: list[str] = []
    if h_sr is not None and t_sr is not None and t_sr > 0.3 and h_sr < 0:
        reasons.append(f"盲测夏普转负 ({h_sr:.2f} vs 训练 {t_sr:.2f})")
    elif sr_deg is not None and t_sr is not None and t_sr > 0.5 and sr_deg / t_sr > 0.6:
        reasons.append(f"盲测夏普较训练退化超过 60% ({h_sr:.2f} vs {t_sr:.2f})")
    if h_ret is not None and h_ret < -0.05 and (t_ret is not None and t_ret > 0.05):
        reasons.append(f"训练正收益 ({t_ret:.1%}) 但盲测亏损 ({h_ret:.1%})")
    n_trades = holdout_stats.get("n_trades")
    if isinstance(n_trades, (int, float)) and n_trades < 3:
        reasons.append(f"盲测成交过少 ({int(n_trades)} 笔)，统计显著性不足")

    if any("转负" in r or "盲测亏损" in r for r in reasons):
        verdict = "overfit"
    elif reasons:
        verdict = "warning"
    else:
        verdict = "passed"

    return {
        **base,
        "holdout_stats": holdout_stats,
        "sharpe_degradation": sr_deg,
        "return_degradation": ret_deg,
        "verdict": verdict,
        "reasons": reasons,
    }


def _to_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


class AIStrategyIterator:
    """用工具循环把 AI 策略生成升级为「生成→回测→诊断→修改」闭环。"""

    def __init__(self, *, max_rounds: int = 4) -> None:
        self._max_rounds = max_rounds

    async def iterate(
        self,
        prompt: str,
        *,
        engine,
        data_dir: str,
        execution_backend: str | None = None,
        repo=None,
        train_start: str | None = None,
        train_end: str | None = None,
        val_start: str | None = None,
        val_end: str | None = None,
        purge_days: int = 30,
        enforce_isolation: bool = True,
        use_memory: bool = True,
        rollback_on_regress: bool = True,
        asset_type: str = "stock",
    ) -> dict[str, Any]:
        """执行有界迭代 (默认开启训练/盲测隔离、记忆检索与退化自动回滚)."""
        t_start: str | None = None
        t_end: str | None = None
        v_start: str | None = None
        v_end: str | None = None
        eff_purge = max(0, int(purge_days))
        data_path = Path(data_dir)
        eff_backend = execution_backend or "polars_expr"
        if enforce_isolation:
            t_start, t_end, v_start, v_end, eff_purge = _resolve_isolation_windows(
                train_start=train_start,
                train_end=train_end,
                val_start=val_start,
                val_end=val_end,
                purge_days=eff_purge,
                data_dir=data_path,
            )

        generator = AIStrategyGenerator(execution_backend=execution_backend, data_dir=data_path)
        tools = tool_catalog.build_tool_schemas()

        # 1. 生成 v1 (复用现有单次生成 + 结构修复)
        result = await generator.generate(prompt)
        if generator.needs_structural_repair(result):
            result = await generator.repair_code(result["code"], result["error"])
        if not result.get("valid"):
            raise ValueError(f"初始策略生成失败: {result.get('error')}")

        draft_id = self._alloc_draft_id(engine)
        code, meta = result["code"], result["meta"]
        self._save_draft(engine, data_dir, draft_id, code, meta)
        current_code, current_meta = code, {**meta, "id": draft_id}

        # 2. 检索历史进化记忆 (仅注入脱敏/无盲测数值的定性教训)
        memory_context = (
            iteration_memory.retrieve_lessons(
                data_path,
                prompt=prompt,
                code=current_code,
                asset_type=asset_type,
                execution_backend=eff_backend,
            )
            if use_memory
            else {"hits": [], "negative": [], "positive": [], "prompt_block": ""}
        )
        memory_hits: list[dict[str, Any]] = memory_context["hits"]
        memory_block: str = memory_context["prompt_block"]

        best_code, best_meta = current_code, dict(current_meta)
        best_stats: dict[str, Any] | None = None
        best_score: float | None = None
        best_round = 1
        rolled_back_rounds: list[int] = []
        recorded_lessons: list[dict[str, Any]] = []
        pending_change: dict[str, str] | None = None
        round_feedback_note = ""

        rounds: list[dict[str, Any]] = []
        final_backtested = False
        train_win = (t_start, t_end) if (enforce_isolation and t_start and t_end) else None

        for round_no in range(1, self._max_rounds + 1):
            prefetched_payload: dict | None = None
            eval_decision = "baseline"
            eval_rolled_back = False
            eval_negative = ""
            eval_delta: dict[str, float | int | None] | None = None

            # 第 k>=2 轮开始前先在训练期评估上一轮提交的候选代码; 若退化则立即回滚至 best_code
            if round_no > 1 and pending_change is not None:
                eval_payload = await self._run_backtest(
                    data_dir,
                    draft_id,
                    engine=engine,
                    repo=repo,
                    start=t_start if enforce_isolation else None,
                    end=t_end if enforce_isolation else None,
                )
                eval_ev = _backtest_evidence(eval_payload)
                cand_stats = eval_ev["stats"]
                cand_score = _score_train_stats(cand_stats)
                eval_delta = _compute_delta(cand_stats, best_stats)
                is_zero_trades = (
                    isinstance(cand_stats, dict)
                    and "n_trades" in cand_stats
                    and (_to_float(cand_stats.get("n_trades")) or 0) <= 0
                )
                regressed = (
                    bool(eval_ev["backtest_error"])
                    or is_zero_trades
                    or (
                        best_score is not None
                        and cand_score is not None
                        and cand_score < best_score - _REGRESS_TOLERANCE
                    )
                )
                if rollback_on_regress and regressed:
                    eval_decision = "reject"
                    eval_rolled_back = True
                    rolled_back_rounds.append(round_no)
                    if eval_ev["backtest_error"]:
                        reason = f"回测报错: {eval_ev['backtest_error']}"
                        outcome = "invalid"
                    elif is_zero_trades:
                        reason = "交易次数为 0, 条件过严"
                        outcome = "zero_trades"
                    else:
                        d_sr = (eval_delta or {}).get("sharpe")
                        reason = (
                            f"训练期综合分退化 (Δ夏普={d_sr:+.2f})"
                            if d_sr is not None
                            else "训练期综合表现退化"
                        )
                        outcome = "regressed"
                    eval_negative = (
                        f"改动「{pending_change.get('change') or pending_change.get('summary')}」"
                        f"导致{reason}，已自动回滚至第 #{best_round} 轮最优版本"
                    )
                    round_feedback_note = f"上一轮尝试失败并已回滚: {eval_negative}。请基于当前最优代码换一种改法。"
                    recorded_lessons.append({
                        "outcome": outcome,
                        "hypothesis": pending_change.get("hypothesis", ""),
                        "change_summary": pending_change.get("change") or pending_change.get("summary", ""),
                        "train_delta": eval_delta or {},
                        "lesson": eval_negative,
                        "factor_refs": iteration_memory.extract_factor_refs(current_code),
                    })
                    current_code, current_meta = best_code, dict(best_meta)
                    self._save_draft(engine, data_dir, draft_id, current_code, current_meta)
                else:
                    eval_decision = "accept"
                    round_feedback_note = ""
                    if best_score is None or (cand_score is not None and cand_score >= best_score):
                        improved_flag = best_score is not None and cand_score is not None and cand_score > best_score + 0.01
                        best_code, best_meta = current_code, dict(current_meta)
                        best_stats = cand_stats
                        best_score = cand_score
                        best_round = round_no
                        if improved_flag:
                            d_sr = (eval_delta or {}).get("sharpe")
                            sr_note = f" (Δ夏普={d_sr:+.2f})" if d_sr is not None else ""
                            recorded_lessons.append({
                                "outcome": "improved",
                                "hypothesis": pending_change.get("hypothesis", ""),
                                "change_summary": pending_change.get("change") or pending_change.get("summary", ""),
                                "train_delta": eval_delta or {},
                                "lesson": f"改动「{pending_change.get('change') or pending_change.get('summary')}」提升训练表现{sr_note}",
                                "factor_refs": iteration_memory.extract_factor_refs(current_code),
                            })
                    prefetched_payload = eval_payload

            backtests: list[dict] = []
            full = await generate_ai_text_with_tools(
                self._iteration_messages(
                    generator,
                    current_code,
                    prompt,
                    draft_id,
                    train_window=train_win,
                    memory_block=memory_block,
                    feedback_note=round_feedback_note,
                ),
                tools,
                execute_tool=self._make_execute_tool(
                    engine,
                    data_dir,
                    draft_id,
                    backtests,
                    repo=repo,
                    train_window=train_win,
                    prefetched_payload=prefetched_payload,
                ),
                max_rounds=_CYCLE_TOOL_BUDGET,
                temperature=0.3,
                max_tokens=None,
            )
            payload = backtests[-1] if backtests else (
                prefetched_payload
                if prefetched_payload is not None
                else await self._run_backtest(
                    data_dir,
                    draft_id,
                    engine=engine,
                    repo=repo,
                    start=t_start if enforce_isolation else None,
                    end=t_end if enforce_isolation else None,
                )
            )
            evidence = _backtest_evidence(payload)
            if round_no == 1 and best_stats is None and evidence["stats"] is not None:
                best_stats = evidence["stats"]
                best_score = _score_train_stats(evidence["stats"])
                best_round = 1
                eval_delta = _compute_delta(evidence["stats"], best_stats)

            final_text = _last_assistant_content(full)
            hypothesis, target_change, _expected, parsed_summary = _parse_structured_markers(final_text)
            improved = generator.validate_code(final_text)

            if not improved.get("valid"):
                err_msg = f"改进版校验失败: {improved.get('error')}"
                if rollback_on_regress and round_no not in rolled_back_rounds:
                    rolled_back_rounds.append(round_no)
                rec = IterationRoundRecord(
                    round=round_no,
                    hypothesis=hypothesis,
                    target_change=target_change,
                    stats=evidence["stats"],
                    backtest_error=evidence["backtest_error"],
                    delta_vs_best=eval_delta,
                    decision="error",
                    rolled_back=bool(rollback_on_regress),
                    negative_knowledge=err_msg,
                    code_hash=_code_hash(current_code),
                    change_summary=err_msg,
                )
                rounds.append(rec.to_dict())
                recorded_lessons.append({
                    "outcome": "invalid",
                    "hypothesis": hypothesis,
                    "change_summary": target_change or parsed_summary,
                    "train_delta": eval_delta or {},
                    "lesson": err_msg[:180],
                    "factor_refs": iteration_memory.extract_factor_refs(current_code),
                })
                # 确保磁盘保持为最优合法代码
                current_code, current_meta = best_code, dict(best_meta)
                final_backtested = True
                break

            new_code, new_meta = improved["code"], improved["meta"]
            if new_code.strip() == current_code.strip():
                summary = "代码未变化，迭代停止" if evidence["backtest_error"] else "无改动, 视为收敛"
                rec = IterationRoundRecord(
                    round=round_no,
                    hypothesis=hypothesis,
                    target_change=target_change,
                    stats=evidence["stats"],
                    backtest_error=evidence["backtest_error"],
                    delta_vs_best=eval_delta,
                    decision=eval_decision,
                    rolled_back=eval_rolled_back,
                    negative_knowledge=eval_negative,
                    code_hash=_code_hash(current_code),
                    change_summary=summary,
                )
                rounds.append(rec.to_dict())
                final_backtested = True
                break

            self._save_draft(engine, data_dir, draft_id, new_code, new_meta)
            current_code, current_meta = new_code, {**new_meta, "id": draft_id}
            pending_change = {
                "hypothesis": hypothesis,
                "change": target_change,
                "summary": parsed_summary,
            }
            rec = IterationRoundRecord(
                round=round_no,
                hypothesis=hypothesis,
                target_change=target_change,
                stats=evidence["stats"],
                backtest_error=evidence["backtest_error"],
                delta_vs_best=eval_delta,
                decision=eval_decision,
                rolled_back=eval_rolled_back,
                negative_knowledge=eval_negative,
                code_hash=_code_hash(new_code),
                change_summary=parsed_summary,
            )
            rounds.append(rec.to_dict())
            final_backtested = False

        # 循环耗尽且末轮是改进版时, 对末轮候选补跑训练期回测并决定采纳或回滚
        if not final_backtested:
            final_payload = await self._run_backtest(
                data_dir,
                draft_id,
                engine=engine,
                repo=repo,
                start=t_start if enforce_isolation else None,
                end=t_end if enforce_isolation else None,
            )
            final_ev = _backtest_evidence(final_payload)
            final_round_no = len(rounds) + 1
            cand_stats = final_ev["stats"]
            cand_score = _score_train_stats(cand_stats)
            final_delta = _compute_delta(cand_stats, best_stats)
            is_zero_trades = (
                isinstance(cand_stats, dict)
                and "n_trades" in cand_stats
                and (_to_float(cand_stats.get("n_trades")) or 0) <= 0
            )
            regressed = (
                bool(final_ev["backtest_error"])
                or is_zero_trades
                or (
                    best_score is not None
                    and cand_score is not None
                    and cand_score < best_score - _REGRESS_TOLERANCE
                )
            )
            final_decision = "accept"
            final_rolled_back = False
            final_negative = ""
            if rollback_on_regress and regressed:
                final_decision = "reject"
                final_rolled_back = True
                rolled_back_rounds.append(final_round_no)
                if final_ev["backtest_error"]:
                    reason = f"回测报错: {final_ev['backtest_error']}"
                    outcome = "invalid"
                elif is_zero_trades:
                    reason = "交易次数为 0, 条件过严"
                    outcome = "zero_trades"
                else:
                    d_sr = (final_delta or {}).get("sharpe")
                    reason = (
                        f"训练期综合分退化 (Δ夏普={d_sr:+.2f})"
                        if d_sr is not None
                        else "训练期综合表现退化"
                    )
                    outcome = "regressed"
                chg_label = (pending_change or {}).get("change") or (pending_change or {}).get("summary") or "末轮修改"
                final_negative = f"改动「{chg_label}」导致{reason}，已自动回滚至第 #{best_round} 轮最优版本"
                recorded_lessons.append({
                    "outcome": outcome,
                    "hypothesis": (pending_change or {}).get("hypothesis", ""),
                    "change_summary": chg_label,
                    "train_delta": final_delta or {},
                    "lesson": final_negative,
                    "factor_refs": iteration_memory.extract_factor_refs(current_code),
                })
                # 回滚并重落盘最优版
                current_code, current_meta = best_code, dict(best_meta)
                self._save_draft(engine, data_dir, draft_id, current_code, current_meta)
            elif best_score is None or (cand_score is not None and cand_score >= best_score):
                improved_flag = best_score is not None and cand_score is not None and cand_score > best_score + 0.01
                best_code, best_meta = current_code, dict(current_meta)
                best_stats = cand_stats
                best_score = cand_score
                best_round = final_round_no
                if improved_flag and pending_change:
                    chg_label = pending_change.get("change") or pending_change.get("summary") or "末轮修改"
                    d_sr = (final_delta or {}).get("sharpe")
                    sr_note = f" (Δ夏普={d_sr:+.2f})" if d_sr is not None else ""
                    recorded_lessons.append({
                        "outcome": "improved",
                        "hypothesis": pending_change.get("hypothesis", ""),
                        "change_summary": chg_label,
                        "train_delta": final_delta or {},
                        "lesson": f"改动「{chg_label}」提升训练表现{sr_note}",
                        "factor_refs": iteration_memory.extract_factor_refs(current_code),
                    })

            rounds.append(
                IterationRoundRecord(
                    round=final_round_no,
                    hypothesis=(pending_change or {}).get("hypothesis", ""),
                    target_change=(pending_change or {}).get("change", ""),
                    stats=final_ev["stats"],
                    backtest_error=final_ev["backtest_error"],
                    delta_vs_best=final_delta,
                    decision=final_decision,
                    rolled_back=final_rolled_back,
                    negative_knowledge=final_negative,
                    code_hash=_code_hash(current_code),
                    change_summary="最终版训练期回测" if enforce_isolation else "最终版回测",
                ).to_dict()
            )

        holdout_validation: dict[str, Any] | None = None
        last_train_stats = best_stats or next(
            (r.get("stats") for r in reversed(rounds) if isinstance(r.get("stats"), dict)),
            None,
        )
        if enforce_isolation and t_start and t_end and v_start and v_end:
            holdout_payload = await self._run_backtest(
                data_dir,
                draft_id,
                engine=engine,
                repo=repo,
                start=v_start,
                end=v_end,
                entry_fill="open_t+1",
                exit_fill="open_t+1",
            )
            holdout_validation = _build_holdout_verdict(
                train_window=(t_start, t_end),
                val_window=(v_start, v_end),
                purge_days=eff_purge,
                train_stats=last_train_stats,
                holdout_payload=holdout_payload,
            )

        # 写入进化记忆 (holdout_verdict 仅定性标记, 严禁写入盲测日期或数值)
        holdout_verdict_label = (holdout_validation or {}).get("verdict")
        if holdout_verdict_label == "overfit":
            recorded_lessons.append({
                "outcome": "overfit_flag",
                "hypothesis": "",
                "change_summary": "样本外验证触发过拟合警示",
                "train_delta": {},
                "holdout_verdict": "overfit",
                "lesson": "历史警示：叠加过多过滤条件或过度收紧阈值曾触发过拟合，请控制自由度。",
                "factor_refs": iteration_memory.extract_factor_refs(current_code),
            })

        persisted_lessons: list[dict[str, Any]] = []
        prompt_tags = sorted(iteration_memory.extract_tokens(prompt))[:20]
        for lesson_item in recorded_lessons:
            try:
                saved_entry = iteration_memory.append_entry(
                    data_path,
                    {
                        "strategy_id": draft_id,
                        "asset_type": asset_type,
                        "execution_backend": eff_backend,
                        "prompt_tags": prompt_tags,
                        "factor_refs": lesson_item.get("factor_refs") or [],
                        "hypothesis": lesson_item.get("hypothesis", ""),
                        "change_summary": lesson_item.get("change_summary", ""),
                        "outcome": lesson_item.get("outcome", "regressed"),
                        "train_delta": lesson_item.get("train_delta") or {},
                        "holdout_verdict": lesson_item.get("holdout_verdict") or holdout_verdict_label,
                        "lesson": lesson_item.get("lesson", ""),
                    },
                )
                persisted_lessons.append(saved_entry)
            except Exception:  # noqa: BLE001 — 记忆写入失败不阻断迭代返回
                pass

        dsr_summary: dict[str, Any] | None = None
        try:
            from app.backtest.diagnostics import compute_daily_return_moments
            from app.backtest.research_ledger import record_experiment, summarize_strategy_ledger

            h_result = (holdout_payload or {}).get("result") or {}
            h_stats = (holdout_validation or {}).get("holdout_stats") or {}
            target_stats = h_stats if h_stats else (last_train_stats or {})
            eq_curve = h_result.get("equity_curve") or []
            n_obs_m, skew, kurt = compute_daily_return_moments(eq_curve)
            n_obs = n_obs_m or (len(eq_curve) if eq_curve else target_stats.get("trading_days"))
            record_experiment(
                data_path,
                strategy_id=draft_id,
                source="ai_iterate",
                n_trials_added=max(1, len(rounds)),
                sharpe=target_stats.get("sharpe"),
                total_return=target_stats.get("total_return"),
                max_drawdown=target_stats.get("max_drawdown"),
                n_trades=target_stats.get("n_trades"),
                n_obs=n_obs,
                entry_fill="open_t+1" if holdout_validation else None,
                exit_fill="open_t+1" if holdout_validation else None,
                start=v_start if holdout_validation else t_start,
                end=v_end if holdout_validation else t_end,
            )
            ledger = summarize_strategy_ledger(
                data_path,
                draft_id,
                current_sharpe=target_stats.get("sharpe"),
                n_obs=n_obs,
                skewness=skew,
                kurtosis=kurt,
            )
            dsr_summary = ledger.get("dsr")
            if isinstance(dsr_summary, dict) and isinstance(holdout_validation, dict):
                dsr_prob = dsr_summary.get("dsr_probability")
                n_trials = int(dsr_summary.get("n_trials") or 0)
                if n_trials >= 2 and isinstance(dsr_prob, (int, float)) and dsr_prob < 0.70:
                    holdout_validation.setdefault("reasons", []).append(
                        f"经 {n_trials} 轮迭代校正后 DSR 显著性偏低 ({dsr_prob:.2f})，存在多重检验过拟合风险"
                    )
                    if holdout_validation.get("verdict") == "passed":
                        holdout_validation["verdict"] = "warning"
        except Exception:  # noqa: BLE001
            pass

        return {
            "draft_strategy_id": draft_id,
            "rounds": rounds,
            "final_code": current_code,
            "final_meta": current_meta,
            "holdout_validation": holdout_validation,
            "dsr": dsr_summary,
            "best_round": best_round,
            "rolled_back_rounds": rolled_back_rounds,
            "memory_hits": memory_hits,
            "recorded_lessons": persisted_lessons,
        }

    async def _run_backtest(
        self,
        data_dir: str,
        draft_id: str,
        *,
        engine=None,
        repo=None,
        start: str | None = None,
        end: str | None = None,
        entry_fill: str | None = None,
        exit_fill: str | None = None,
    ) -> dict:
        """补测当前草稿，并保留失败原因供迭代证据展示。"""
        args: dict[str, Any] = {"strategy_id": draft_id}
        if start:
            args["start"] = start
        if end:
            args["end"] = end
        if entry_fill:
            args["entry_fill"] = entry_fill
        if exit_fill:
            args["exit_fill"] = exit_fill
        try:
            return await tool_catalog.execute_tool(
                tool_catalog.RUN_BACKTEST, args,
                engine=engine, repo=repo, data_dir=data_dir,
            )
        except Exception as exc:  # noqa: BLE001 — 草稿仍可返回给用户查看和修正
            return {"ok": False, "error": str(exc) or "回测执行失败"}

    def _alloc_draft_id(self, engine) -> str:
        while True:
            draft_id = f"ai_{uuid.uuid4().hex[:8]}"
            if not engine.has(draft_id):
                return draft_id

    @staticmethod
    def _save_draft(engine, data_dir: str, draft_id: str, code: str, meta: dict) -> None:
        """写草稿文件 + 热重载; META.id 强制对齐 draft_id (engine 以 meta["id"] 为键)。

        草稿强制 research_only=True (复用 #255 的发布闸): 不进公开列表、不可运行,
        只有人点 publish 才上线, 守住「回测验证与上线由人拍板」的纪律。
        """
        out_dir = Path(data_dir) / "strategies" / "ai"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{draft_id}.py"
        meta = {**meta, "research_only": True}
        path.write_text(_rewrite_meta_id(code, draft_id, meta), encoding="utf-8")
        engine.reload()

    def _iteration_messages(
        self,
        generator: AIStrategyGenerator,
        current_code: str,
        prompt: str,
        draft_id: str,
        *,
        train_window: tuple[str, str] | None = None,
        memory_block: str = "",
        feedback_note: str = "",
    ) -> list[dict]:
        system = _SYSTEM_PREFIX + generator._get_guide() + _ITERATION_SUFFIX
        window_note = (
            f"本次训练回测窗口被严格锁定在 {train_window[0]} ~ {train_window[1]}（盲测期已物理隔离，不可窥探）。\n\n"
            if train_window
            else ""
        )
        memory_section = f"{memory_block}\n\n" if memory_block else ""
        feedback_section = f"{feedback_note}\n\n" if feedback_note else ""
        user = (
            f"策略草稿已保存为 {draft_id}。{window_note}你可以调用 run_backtest 回测它 "
            f"(strategy_id={draft_id}), 或用 list_factors / list_strategies / "
            f"list_data_capabilities 检索目录。\n\n"
            f"{memory_section}{feedback_section}"
            f"原始需求:\n{prompt}\n\n"
            f"当前策略代码:\n```python\n{current_code}\n```\n\n"
            f"请回测当前草稿, 依据训练期指标诊断, 输出改进后的完整策略代码; "
            f"若已无明显改进空间, 原样输出当前代码。"
        )
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    def _make_execute_tool(
        self,
        engine,
        data_dir: str,
        draft_id: str,
        backtests: list[dict],
        *,
        repo=None,
        train_window: tuple[str, str] | None = None,
        prefetched_payload: dict | None = None,
    ):
        async def _execute(name: str, args: dict) -> dict:
            eff_args = args
            if train_window and name == tool_catalog.RUN_BACKTEST:
                eff_args = _clamp_backtest_args(
                    args, train_start=train_window[0], train_end=train_window[1],
                )
            if (
                prefetched_payload is not None
                and name == tool_catalog.RUN_BACKTEST
                and eff_args.get("strategy_id") == draft_id
                and not eff_args.get("params")
            ):
                backtests.append(prefetched_payload)
                return prefetched_payload
            payload = await tool_catalog.execute_tool(name, eff_args, engine=engine, repo=repo, data_dir=data_dir)
            if name == tool_catalog.RUN_BACKTEST and eff_args.get("strategy_id") == draft_id:
                backtests.append(payload)
            return payload

        return _execute


def _rewrite_meta_id(code: str, strategy_id: str, meta: dict) -> str:
    """把 META 赋值整段重写为 id=strategy_id 的规范形式 (变量名归一为 META)。

    草稿落盘要求 META.id 与文件名一致 (engine 以 meta["id"] 为键, run_backtest 按
    strategy_id 查找)。整段重写避免正则改 id 的边界情况, pformat 输出仍是合法 Python 字面量。
    """
    found = find_meta_assignment(code)
    if found is None:
        raise ValueError("找不到 META 字典")
    target, value = found
    new_meta = dict(meta)
    new_meta["id"] = strategy_id

    lines = code.splitlines(keepends=True)
    start_line = target.lineno - 1
    start_col = target.col_offset
    end_line = (value.end_lineno or value.lineno) - 1
    end_col = value.end_col_offset or value.col_offset

    replacement = f"META = {pformat(new_meta, width=100, sort_dicts=False)}"
    first = lines[start_line]
    last = lines[end_line]
    lines[start_line] = first[:start_col] + replacement + last[end_col:]
    if start_line != end_line:
        del lines[start_line + 1 : end_line + 1]
    return "".join(lines)


def _last_assistant_content(messages: list[dict]) -> str:
    for m in reversed(messages):
        if m.get("role") == "assistant" and not m.get("tool_calls"):
            return m.get("content") or ""
    return ""


def _backtest_evidence(payload: dict) -> dict:
    if not payload.get("ok"):
        return {"stats": None, "backtest_error": payload.get("error") or "回测执行失败"}
    stats = payload.get("result", {}).get("stats")
    if not isinstance(stats, dict) or not stats:
        return {"stats": None, "backtest_error": "回测未返回可用指标"}
    return {"stats": stats, "backtest_error": None}


def _extract_summary(text: str) -> str:
    """取第一个 ``` 之前的文字作为变更说明, 精简为一行。"""
    pre = text.split("```", 1)[0].strip()
    lines = [ln.strip() for ln in pre.splitlines() if ln.strip()]
    if not lines:
        return "已应用改进版"
    return " ".join(lines)[:120]
