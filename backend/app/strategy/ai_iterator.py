"""AI 策略迭代器 — 生成 v1 → 跑回测 → 诊断 → 修改, 有界闭环。

只自动化「生成—诊断—修改」, 回测只读、轮次有上限, 最终仍由人拍板
(docs/strategy-iteration.md 第 0/1 节纪律)。产物落盘到 data/strategies/ai/,
不自动上线。复用 ai_generator.AIStrategyGenerator 做生成与校验, 复用
services.tool_catalog 做工具目录 + 回测桥。
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta
from pathlib import Path
from pprint import pformat
from typing import Any

from app.market_time import cn_today
from app.services import tool_catalog
from app.services.ai_provider import generate_ai_text_with_tools
from app.strategy.ai_generator import AIStrategyGenerator, _SYSTEM_PREFIX, find_meta_assignment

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
5. 输出改进版前用一行说明改了什么、预期哪些指标变化; 若已无明显改进空间, 原样输出当前代码。
6. 最终只输出完整策略 Python 文件 (用 ```python 代码块包裹)。
"""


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
    ) -> dict[str, Any]:
        """执行有界迭代 (默认开启训练/盲测隔离), 返回:
        {
            "draft_strategy_id": str,
            "rounds": [{"round": int, "stats": dict | None, "backtest_error": str | None, "change_summary": str}, ...],
            "final_code": str,
            "final_meta": dict,
            "holdout_validation": dict | None,
        }
        """
        t_start: str | None = None
        t_end: str | None = None
        v_start: str | None = None
        v_end: str | None = None
        eff_purge = max(0, int(purge_days))
        if enforce_isolation:
            t_start, t_end, v_start, v_end, eff_purge = _resolve_isolation_windows(
                train_start=train_start,
                train_end=train_end,
                val_start=val_start,
                val_end=val_end,
                purge_days=eff_purge,
                data_dir=Path(data_dir),
            )

        generator = AIStrategyGenerator(execution_backend=execution_backend, data_dir=Path(data_dir))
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

        rounds: list[dict[str, Any]] = []
        final_backtested = False  # final 版(当前 current_code)是否已有回测证据
        for round_no in range(1, self._max_rounds + 1):
            backtests: list[dict] = []
            full = await generate_ai_text_with_tools(
                self._iteration_messages(
                    generator,
                    current_code,
                    prompt,
                    draft_id,
                    train_window=(t_start, t_end) if (enforce_isolation and t_start and t_end) else None,
                ),
                tools,
                execute_tool=self._make_execute_tool(
                    engine,
                    data_dir,
                    draft_id,
                    backtests,
                    repo=repo,
                    train_window=(t_start, t_end) if (enforce_isolation and t_start and t_end) else None,
                ),
                max_rounds=_CYCLE_TOOL_BUDGET,
                temperature=0.3,
                max_tokens=None,
            )
            # stats 是本轮「改动前」的 current_code 回测基准。
            # 只接收执行器实际返回的当前草稿结果，模型漏调或回测了其他策略时补测。
            payload = backtests[-1] if backtests else await self._run_backtest(
                data_dir,
                draft_id,
                engine=engine,
                repo=repo,
                start=t_start if enforce_isolation else None,
                end=t_end if enforce_isolation else None,
            )
            evidence = _backtest_evidence(payload)
            final_text = _last_assistant_content(full)
            improved = generator.validate_code(final_text)
            if not improved.get("valid"):
                rounds.append({
                    "round": round_no,
                    **evidence,
                    "change_summary": f"改进版校验失败: {improved.get('error')}",
                })
                final_backtested = True  # final 仍是 current_code, 已被本轮回测
                break

            new_code, new_meta = improved["code"], improved["meta"]
            if new_code.strip() == current_code.strip():
                rounds.append({
                    "round": round_no,
                    **evidence,
                    "change_summary": "代码未变化，迭代停止" if evidence["backtest_error"] else "无改动, 视为收敛",
                })
                final_backtested = True  # 当前代码已有本轮回测结果，失败原因随证据返回。
                break

            self._save_draft(engine, data_dir, draft_id, new_code, new_meta)
            current_code, current_meta = new_code, {**new_meta, "id": draft_id}
            rounds.append({
                "round": round_no,
                **evidence,
                "change_summary": _extract_summary(final_text),
            })
            final_backtested = False  # 本轮改进了 current_code, 新的 final 尚未回测

        # 循环耗尽且末轮是改进版时, final 版从未被回测, 补一次作为末行证据
        if not final_backtested:
            final_payload = await self._run_backtest(
                data_dir,
                draft_id,
                engine=engine,
                repo=repo,
                start=t_start if enforce_isolation else None,
                end=t_end if enforce_isolation else None,
            )
            rounds.append({
                "round": len(rounds) + 1,
                **_backtest_evidence(final_payload),
                "change_summary": "最终版训练期回测" if enforce_isolation else "最终版回测",
            })

        holdout_validation: dict[str, Any] | None = None
        last_train_stats = next(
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

        try:
            from app.backtest.research_ledger import record_experiment

            h_stats = (holdout_validation or {}).get("holdout_stats") or {}
            record_experiment(
                Path(data_dir),
                strategy_id=draft_id,
                source="ai_iterate",
                n_trials_added=max(1, len(rounds)),
                sharpe=h_stats.get("sharpe") if h_stats else (last_train_stats or {}).get("sharpe"),
                total_return=h_stats.get("total_return") if h_stats else (last_train_stats or {}).get("total_return"),
                max_drawdown=h_stats.get("max_drawdown") if h_stats else (last_train_stats or {}).get("max_drawdown"),
                n_trades=h_stats.get("n_trades") if h_stats else (last_train_stats or {}).get("n_trades"),
                entry_fill="open_t+1" if holdout_validation else None,
                exit_fill="open_t+1" if holdout_validation else None,
                start=v_start if holdout_validation else t_start,
                end=v_end if holdout_validation else t_end,
            )
        except Exception:  # noqa: BLE001
            pass

        return {
            "draft_strategy_id": draft_id,
            "rounds": rounds,
            "final_code": current_code,
            "final_meta": current_meta,
            "holdout_validation": holdout_validation,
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
    ) -> list[dict]:
        system = _SYSTEM_PREFIX + generator._get_guide() + _ITERATION_SUFFIX
        window_note = (
            f"本次训练回测窗口被严格锁定在 {train_window[0]} ~ {train_window[1]}（盲测期已物理隔离，不可窥探）。\n\n"
            if train_window
            else ""
        )
        user = (
            f"策略草稿已保存为 {draft_id}。{window_note}你可以调用 run_backtest 回测它 "
            f"(strategy_id={draft_id}), 或用 list_factors / list_strategies / "
            f"list_data_capabilities 检索目录。\n\n"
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
    ):
        async def _execute(name: str, args: dict) -> dict:
            eff_args = args
            if train_window and name == tool_catalog.RUN_BACKTEST:
                eff_args = _clamp_backtest_args(
                    args, train_start=train_window[0], train_end=train_window[1],
                )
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
