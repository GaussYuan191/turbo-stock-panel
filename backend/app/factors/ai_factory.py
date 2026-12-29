"""自由因子工厂 (RD-Agent Co-STEER 编译自修复 + Holdout Vault 钳制试算 + 去重 + DSR 记账).

仅自动化「想法/研报 → DSL/T2 Python 公式 → 编译自修复 → 盲测隔离试算与相关性去重」,
最终保存由人工确认, 且强制 status="draft" (绝不自动激活)。
所有提示词内联为模块常量, 不新增非 .py 静态资源文件, 兼容 Web 与 TSP.exe 冻结态。
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from app.backtest import holdout_vault, research_ledger
from app.backtest.factor import FactorBacktestService, FactorBatchConfig
from app.factors import dsl, store
from app.factors.dsl import FACTOR_COLUMN, compile_formula
from app.factors.py_expr import compile_python_expression
from app.factors.registry import all_factors, get_factor
from app.factors.report_extractor import (
    ExtractedFactorCandidate,
    extract_factors_from_pdf,
    extract_factors_from_text,
    normalize_factor_id,
    parse_json_payload,
)
from app.market_time import cn_today
from app.services.ai_provider import generate_ai_text

logger = logging.getLogger(__name__)

MAX_REPAIR_ROUNDS = 3
MAX_CORR_REF_FACTORS = 48
NULL_RATIO_MAX = 0.40
IC_ABS_MIN = 0.015
NW_T_ABS_MIN = 1.5
CORR_MAX = 0.85

_VALID_DIRECTIONS = frozenset({"high", "low", "none"})
_VALID_LANGS = frozenset({"dsl", "python"})


def _build_compiler_context(asset_type: str = "stock", *, max_factors: int = 80) -> str:
    """动态读取当前 DSL 算子、基准列与注册因子目录注入 LLM System Prompt。"""
    op_lines = []
    for name, (expr_argc, const_args) in dsl.OPERATORS.items():
        args = [f"x{i + 1}" for i in range(expr_argc)] + list(const_args)
        op_lines.append(f"{name}({', '.join(args)})")
    ops_text = ", ".join(op_lines)
    base_cols = ", ".join(sorted(dsl.BASE_COLUMNS))

    specs = all_factors(asset_type=asset_type)[:max_factors]
    factor_lines = [f"- {s.id}: {s.label} ({s.group})" for s in specs]
    factors_text = "\n".join(factor_lines)
    return (
        f"可用基准列 (BASE_COLUMNS): {base_cols}\n"
        f"T1 DSL 算子 ({len(dsl.OPERATORS)} 个): {ops_text}\n"
        f"当前可用注册因子 (节选 {len(factor_lines)} 个):\n{factors_text}\n"
    )


def _topic_system_prompt(asset_type: str = "stock") -> str:
    ctx = _build_compiler_context(asset_type)
    return f"""你是量化因子工程助手。请根据用户的研究主题, 生成可直接在 TSP 引擎编译运行的候选因子。
{ctx}
硬性规则:
1. 优先使用 T1 DSL (lang="dsl"), 仅当 T1 DSL 无法表达时才使用 T2 Python (lang="python")。
2. T1 DSL 严禁未来函数 (禁止负 shift/ts_delay/ts_delta 的 n<0, E005); 严禁在 ts_* 时序算子内嵌套截面算子 rank/zscore/winsorize (E009)。正确写法是把截面算子放在最外层, 例如 rank(-ts_sum(change_pct, 5))。
3. T2 Python 只能使用 ctx.col("列名") 与 pl.* 表达式, 禁止 import/def/lambda/循环/推导式/map_elements/map_batches/apply/IO 调用, 末尾必须是返回单个 pl.Expr 的表达式。
4. 仅引用上面列出的基准列或注册因子 ID, 不要编造不存在的列名。
5. suggested_id 以 uf_ 开头, 仅包含小写字母/数字/下划线, 总长度 ≤ 43。

只返回合法 JSON 对象, 不要额外说明:
{{
  "factors": [
    {{
      "name": "因子中文名(≤32字)",
      "suggested_id": "uf_example",
      "economic_rationale": "金融逻辑(1-2句)",
      "math_formula": "公式语义说明",
      "direction_hint": "high",
      "lang": "dsl",
      "formula": "rank(-ts_sum(change_pct, 5))"
    }}
  ]
}}"""


def _synthesize_system_prompt(asset_type: str = "stock") -> str:
    ctx = _build_compiler_context(asset_type)
    return f"""你是量化因子编译助手。请把研报中抽取的因子数学定义翻译为 TSP 可编译的表达式代码。
{ctx}
硬性规则:
1. 优先使用 T1 DSL (lang="dsl"); 只有 DSL 无法表达时才使用 T2 Python (lang="python")。
2. T1 DSL 禁止负 shift (E005), 禁止在 ts_* 时序算子内嵌套 rank/zscore/winsorize (E009)。
3. T2 Python 只能使用 ctx.col("列名") 和 pl.* 表达式, 禁止 import/def/lambda/循环/推导式/回调。
4. 只返回合法 JSON 对象:
{{"lang": "dsl", "formula": "...", "note": "翻译说明"}}"""


def _repair_system_prompt(asset_type: str = "stock") -> str:
    ctx = _build_compiler_context(asset_type)
    return f"""你是量化因子编译修复助手。上一版因子代码未通过静态编译校验, 请严格根据错误码最小化修复。
{ctx}
常见错误修复提示:
- E001 (未知列): 改用 BASE_COLUMNS 或已注册因子 ID。
- E005 (负 shift / 未来函数): 将 n 改为正整数 (只向后看历史)。
- E009 (ts_* 内嵌截面算子): 将 rank/zscore/winsorize 移到最外层, 或拆成合法 T1 表达式。
- E201-E214 (T2 Python 错误): 只允许赋值与表达式, 仅用 ctx.col(...) 与 pl.*, 禁止 import/def/lambda/循环。

只返回合法 JSON 对象:
{{"lang": "dsl", "formula": "...", "fix_summary": "一句修复说明"}}"""


def _compile_candidate(lang: str, formula: str):
    norm_lang = (lang or "dsl").strip().lower()
    if norm_lang == "python":
        return compile_python_expression(formula)
    return compile_formula(formula)


def _trial_panel_clamped(
    engine,
    data_dir: Path,
    compiled,
    asset_type: str,
    days: int,
    *,
    reference_date: date | None = None,
    end_override: date | None = None,
) -> tuple[pl.DataFrame, date, bool, str | None]:
    """受 Holdout Vault 钳制的因子试算面板加载 (双保险确保 date <= effective_end)。

    不直接写入审计日志 (审计由批入口 clamp_end_for_holdout 记录一次), 避免试算
    循环内高频写 vault 状态文件。
    """
    today = reference_date or cn_today()
    effective_end = today
    vault_clamped = False
    cutoff_str: str | None = None

    try:
        vault = holdout_vault.get_vault_status(Path(data_dir), reference_date=today)
        if vault.get("enabled") and vault.get("cutoff_date"):
            cutoff_str = str(vault["cutoff_date"])[:10]
            cutoff_date = date.fromisoformat(cutoff_str)
            if effective_end > cutoff_date:
                effective_end = cutoff_date
                vault_clamped = True
    except Exception as exc:  # noqa: BLE001 — 状态读取异常按安全日志记录
        logger.warning("读取 Holdout Vault 状态失败: %s", exc)

    if end_override is not None and end_override < effective_end:
        effective_end = end_override

    names = sorted(set(compiled.dependencies).union(compiled.referenced_factors))
    config = FactorBatchConfig(
        factor_names=names,
        symbols=None,
        start=effective_end,
        end=effective_end,
        asset_type=asset_type,
    )
    panel = FactorBacktestService(engine)._load_factor_panel(
        config, names, warmup_bars=compiled.warmup_bars + days,
    )
    if not panel.is_empty() and "date" in panel.columns:
        panel = panel.filter(pl.col("date") <= effective_end)
    return panel, effective_end, vault_clamped, cutoff_str


def evaluate_compiled_factor(
    compiled,
    panel: pl.DataFrame,
    days: int,
) -> tuple[dict[str, Any], pl.DataFrame | None]:
    """基于已钳制面板计算截面 Rank IC、IR、Newey-West t、胜率与空值率。"""
    if panel.is_empty():
        return {"ok": False, "error": "当前数据目录在钳制窗口内无可用历史数据"}, None
    if compiled.frame_transform is None:
        return {"ok": False, "error": "编译产物缺少帧变换"}, None

    try:
        prepared = compiled.frame_transform(panel)
    except Exception as exc:  # noqa: BLE001 — 表达式运行期异常安全收口为试算失败
        return {"ok": False, "error": f"因子计算失败: {exc}"}, None

    if prepared is None:
        missing = sorted((compiled.dependencies | compiled.referenced_factors) - set(panel.columns))
        return {"ok": False, "error": f"依赖列不可用: {', '.join(missing) or '未知'}"}, None

    total_rows = panel.height
    factor_frame = (
        prepared.select(["symbol", "date", "close", pl.col(FACTOR_COLUMN)])
        .with_columns(
            (pl.col("close").shift(-1).over("symbol") / pl.col("close") - 1.0).alias("_next_return")
        )
        .filter(pl.col(FACTOR_COLUMN).is_not_null() & pl.col(FACTOR_COLUMN).is_finite())
        .unique(subset=["symbol", "date"], keep="last")
        .sort(["symbol", "date"])
    )
    non_null_rows = factor_frame.height
    null_ratio = round(1.0 - non_null_rows / max(total_rows, 1), 4)
    if non_null_rows == 0:
        return {
            "ok": True,
            "n_dates": 0,
            "null_ratio": 1.0,
            "ic_mean": None,
            "ic_std": None,
            "ir": None,
            "ic_win_rate": None,
            "t_newey_west": None,
            "message": "试算区间内公式输出全为空 (检查预热窗口与数据范围)",
        }, None

    ic_frame = (
        factor_frame.filter(pl.col("_next_return").is_not_null() & pl.col("_next_return").is_finite())
        .group_by("date")
        .agg(
            pl.corr(
                pl.col(FACTOR_COLUMN).rank(method="average"),
                pl.col("_next_return").rank(method="average"),
            ).alias("ic"),
            pl.len().alias("n_symbols"),
        )
        .filter(pl.col("ic").is_not_null() & pl.col("ic").is_finite())
        .sort("date")
        .tail(days)
    )
    if ic_frame.is_empty():
        return {
            "ok": True,
            "n_dates": 0,
            "null_ratio": null_ratio,
            "ic_mean": None,
            "ic_std": None,
            "ir": None,
            "ic_win_rate": None,
            "t_newey_west": None,
            "message": "无有效 IC 截面 (需每期 ≥2 只标的)",
        }, factor_frame.select(["symbol", "date", FACTOR_COLUMN])

    stats = ic_frame.select(
        pl.col("ic").mean().alias("mean"),
        pl.col("ic").std(ddof=0).alias("std"),
        (pl.col("ic") > 0).mean().alias("win"),
    ).row(0, named=True)
    ic_std = stats["std"]
    t_newey_west = None
    if ic_frame.height >= 5:
        from app.backtest.stats_v2 import newey_west_t

        values = ic_frame["ic"].to_numpy()
        nw = newey_west_t(values, lag=1)
        if nw is not None:
            t_newey_west = round(float(nw[0]), 3)

    return {
        "ok": True,
        "n_dates": ic_frame.height,
        "null_ratio": null_ratio,
        "ic_mean": round(float(stats["mean"]), 4),
        "ic_std": None if ic_std is None else round(float(ic_std), 4),
        "ir": None if not ic_std or ic_std == 0 else round(float(stats["mean"]) / float(ic_std), 3),
        "ic_win_rate": round(float(stats["win"]), 4),
        "t_newey_west": t_newey_west,
    }, factor_frame.select(["symbol", "date", FACTOR_COLUMN])


def build_reference_rank_panel(
    engine,
    data_dir: Path,
    *,
    asset_type: str,
    days: int,
    effective_end: date,
    max_refs: int = MAX_CORR_REF_FACTORS,
) -> tuple[pl.DataFrame | None, list[str]]:
    """一次性加载代表因子并预计算日截面 Rank, 用于候选去重相关性检查。"""
    specs = [
        s for s in all_factors(asset_type=asset_type)
        if s.kind in ("base", "virtual") and s.stability == "stable" and not s.pit
    ][:max_refs]
    if not specs:
        return None, []

    ref_ids = [s.id for s in specs]
    config = FactorBatchConfig(
        factor_names=ref_ids,
        symbols=None,
        start=effective_end,
        end=effective_end,
        asset_type=asset_type,
    )
    try:
        panel = FactorBacktestService(engine)._load_factor_panel(
            config, ref_ids, warmup_bars=max(days, 20),
        )
    except Exception as exc:  # noqa: BLE001 — 参考相关性不可用时降级跳过, 不阻断试算
        logger.warning("加载去重参考因子面板失败, 跳过相关性检查: %s", exc)
        return None, []

    if panel.is_empty() or "date" not in panel.columns:
        return None, []
    panel = panel.filter(pl.col("date") <= effective_end)
    if panel.is_empty():
        return None, []

    recent_dates = panel["date"].unique().sort().tail(days)
    if recent_dates.is_empty():
        return None, []
    panel = panel.filter(pl.col("date") >= recent_dates.min())

    valid_cols = [
        col for col in ref_ids
        if col in panel.columns and panel[col].dtype.is_numeric() and panel[col].is_not_null().sum() >= 2
    ]
    if not valid_cols:
        return None, []

    rank_exprs = [
        pl.col(col).rank(method="average").over("date").alias(col)
        for col in valid_cols
    ]
    ranked = panel.select(["symbol", "date", *rank_exprs]).unique(subset=["symbol", "date"], keep="last")
    return ranked, valid_cols


def compute_max_corr_with_existing(
    candidate_frame: pl.DataFrame | None,
    ref_rank_panel: pl.DataFrame | None,
    ref_cols: Sequence[str],
    *,
    days: int,
) -> tuple[float | None, str | None]:
    """计算候选因子与参考因子库的日截面 Rank 相关性最大值及最相似因子 ID。"""
    if candidate_frame is None or ref_rank_panel is None or not ref_cols:
        return None, None
    if candidate_frame.is_empty() or ref_rank_panel.is_empty():
        return None, None

    cand_ranked = (
        candidate_frame
        .with_columns(pl.col(FACTOR_COLUMN).rank(method="average").over("date").alias("_cand_rank"))
        .select(["symbol", "date", "_cand_rank"])
    )
    joined = cand_ranked.join(ref_rank_panel, on=["symbol", "date"], how="inner")
    if joined.is_empty():
        return None, None

    corr_exprs = [
        pl.corr(pl.col("_cand_rank"), pl.col(col)).alias(col)
        for col in ref_cols
        if col in joined.columns
    ]
    if not corr_exprs:
        return None, None

    daily_corrs = joined.group_by("date").agg(corr_exprs).sort("date").tail(days)
    if daily_corrs.is_empty():
        return None, None

    max_abs_corr: float | None = None
    most_similar: str | None = None
    for col in ref_cols:
        if col not in daily_corrs.columns:
            continue
        series = daily_corrs[col].drop_nulls()
        series = series.filter(series.is_finite())
        if series.is_empty():
            continue
        mean_corr = float(series.mean())
        abs_corr = abs(mean_corr)
        if max_abs_corr is None or abs_corr > max_abs_corr:
            max_abs_corr = abs_corr
            most_similar = col

    if max_abs_corr is None:
        return None, None
    return round(max_abs_corr, 4), most_similar


def _classify_screen(
    metrics: dict[str, Any] | None,
    max_corr: float | None,
    most_similar: str | None,
    *,
    feasible: bool,
    compiled_ok: bool,
) -> tuple[bool, str, list[str]]:
    if not feasible:
        return False, "infeasible", ["缺少本地所需数据字段"]
    if not compiled_ok:
        return False, "compile_failed", ["静态编译未通过"]
    if not metrics or not metrics.get("ok"):
        return False, "trial_failed", [(metrics or {}).get("error") or "试算失败"]

    reasons: list[str] = []
    null_ratio = metrics.get("null_ratio")
    ic_mean = metrics.get("ic_mean")
    nw_t = metrics.get("t_newey_west")
    n_dates = int(metrics.get("n_dates") or 0)

    if n_dates == 0:
        return False, "trial_failed", [metrics.get("message") or "无有效 IC 截面"]
    if null_ratio is not None and null_ratio > NULL_RATIO_MAX:
        reasons.append(f"空值率过高 ({null_ratio:.1%} > {NULL_RATIO_MAX:.0%})")
        return False, "high_null", reasons
    if max_corr is not None and max_corr >= CORR_MAX:
        sim = f" ({most_similar})" if most_similar else ""
        reasons.append(f"与已有因子相关性过高 ({max_corr:.2f}{sim} ≥ {CORR_MAX:.2f})")
        return False, "high_corr", reasons

    strong_ic = ic_mean is not None and abs(ic_mean) >= IC_ABS_MIN
    strong_t = nw_t is not None and abs(nw_t) >= NW_T_ABS_MIN
    if not (strong_ic or strong_t):
        ic_txt = f"{ic_mean:.4f}" if ic_mean is not None else "—"
        t_txt = f"{nw_t:.2f}" if nw_t is not None else "—"
        reasons.append(f"信号较弱 (|IC|={ic_txt} < {IC_ABS_MIN}, |t|={t_txt} < {NW_T_ABS_MIN})")
        return False, "weak_signal", reasons

    return True, "passed", ["通过初筛"]


async def _synthesize_initial_code(
    candidate: ExtractedFactorCandidate,
    *,
    asset_type: str,
) -> tuple[str, str]:
    messages = [
        {"role": "system", "content": _synthesize_system_prompt(asset_type)},
        {
            "role": "user",
            "content": (
                f"因子名称: {candidate.name}\n"
                f"金融逻辑: {candidate.economic_rationale}\n"
                f"数学定义: {candidate.math_formula}\n"
                f"方向提示: {candidate.direction_hint}\n"
                f"字段列表: {', '.join(candidate.required_fields)}\n"
                "请翻译为可编译的 T1 DSL (首选) 或 T2 Python 表达式。"
            ),
        },
    ]
    raw = await generate_ai_text(messages, temperature=0.1, max_tokens=800)
    parsed = parse_json_payload(raw)
    if not isinstance(parsed, dict):
        raise ValueError("翻译输出格式非法")
    lang = str(parsed.get("lang") or "dsl").strip().lower()
    if lang not in _VALID_LANGS:
        lang = "dsl"
    formula = str(parsed.get("formula") or "").strip()
    if not formula:
        raise ValueError("翻译输出缺少 formula")
    return lang, formula


async def _repair_code(
    lang: str,
    formula: str,
    errors: list[dict[str, Any]],
    candidate_name: str,
    rationale: str,
    *,
    asset_type: str,
) -> tuple[str, str, str]:
    err_lines = "\n".join(f"- [{e.get('code')}] {e.get('message')}" for e in errors)
    messages = [
        {"role": "system", "content": _repair_system_prompt(asset_type)},
        {
            "role": "user",
            "content": (
                f"因子: {candidate_name}\n"
                f"金融逻辑: {rationale}\n"
                f"当前语言: {lang}\n"
                f"当前公式:\n{formula}\n\n"
                f"编译错误:\n{err_lines}\n\n"
                "请最小化修复并返回 JSON。"
            ),
        },
    ]
    raw = await generate_ai_text(messages, temperature=0.1, max_tokens=800)
    parsed = parse_json_payload(raw)
    if not isinstance(parsed, dict):
        raise ValueError("修复输出格式非法")
    new_lang = str(parsed.get("lang") or lang).strip().lower()
    if new_lang not in _VALID_LANGS:
        new_lang = lang
    new_formula = str(parsed.get("formula") or "").strip()
    if not new_formula:
        raise ValueError("修复输出缺少 formula")
    summary = str(parsed.get("fix_summary") or "已尝试修复编译错误").strip()[:160]
    return new_lang, new_formula, summary


async def synthesize_and_evaluate_candidate(
    candidate: ExtractedFactorCandidate,
    *,
    engine,
    data_dir: Path,
    asset_type: str = "stock",
    days: int = 40,
    max_repair_rounds: int = MAX_REPAIR_ROUNDS,
    initial_lang: str | None = None,
    initial_formula: str | None = None,
    effective_end: date | None = None,
    ref_rank_panel: pl.DataFrame | None = None,
    ref_cols: Sequence[str] = (),
) -> tuple[dict[str, Any], bool]:
    """单因子 Co-STEER 闭环: (合成) → 编译校验 → 定点修复 → 钳制试算 → 相关性去重。

    返回: (candidate_payload, was_trialed)
    """
    base: dict[str, Any] = {
        "suggested_id": candidate.suggested_id,
        "name": candidate.name,
        "economic_rationale": candidate.economic_rationale,
        "math_formula": candidate.math_formula,
        "direction_hint": candidate.direction_hint,
        "required_fields": candidate.required_fields,
        "feasible": candidate.feasible,
        "missing_fields": candidate.missing_fields,
        "source_excerpt": candidate.source_excerpt,
        "lang": initial_lang or "dsl",
        "formula": initial_formula or "",
        "compiled_ok": False,
        "errors": [],
        "repair_trace": [],
        "metrics": None,
        "max_corr_with_existing": None,
        "most_similar_factor": None,
        "passed_screen": False,
        "screen_status": "infeasible",
        "screen_reasons": [],
    }
    if not candidate.feasible:
        base["screen_reasons"] = [f"缺少本地数据源字段: {', '.join(candidate.missing_fields)}"]
        return base, False

    lang = (initial_lang or "dsl").strip().lower()
    if lang not in _VALID_LANGS:
        lang = "dsl"
    formula = (initial_formula or "").strip()
    repair_trace: list[dict[str, Any]] = []

    if not formula:
        try:
            lang, formula = await _synthesize_initial_code(candidate, asset_type=asset_type)
        except Exception as exc:  # noqa: BLE001 — 单候选合成失败不中断整批
            base["errors"] = [{"code": "SYNTH", "message": f"公式生成失败: {exc}"}]
            base["screen_status"] = "compile_failed"
            base["screen_reasons"] = [f"公式生成失败: {exc}"]
            return base, False

    compiled = _compile_candidate(lang, formula)
    for repair_round in range(1, max(0, int(max_repair_rounds)) + 1):
        if compiled.ok:
            break
        err_dicts = [e.to_dict() for e in compiled.errors]
        repair_trace.append({
            "round": repair_round,
            "lang": lang,
            "formula": formula,
            "errors": err_dicts,
            "fix_summary": "",
        })
        try:
            new_lang, new_formula, fix_summary = await _repair_code(
                lang, formula, err_dicts, candidate.name, candidate.economic_rationale,
                asset_type=asset_type,
            )
        except Exception as exc:  # noqa: BLE001 — 修复调用失败中止本因子修复
            repair_trace[-1]["fix_summary"] = f"修复调用失败: {exc}"
            break
        repair_trace[-1]["fix_summary"] = fix_summary
        lang, formula = new_lang, new_formula
        compiled = _compile_candidate(lang, formula)

    base["lang"] = lang
    base["formula"] = formula
    base["compiled_ok"] = bool(compiled.ok)
    base["errors"] = [] if compiled.ok else [e.to_dict() for e in compiled.errors]
    base["repair_trace"] = repair_trace

    if not compiled.ok:
        base["screen_status"] = "compile_failed"
        base["screen_reasons"] = [
            f"[{base['errors'][0]['code']}] {base['errors'][0]['message']}"
            if base["errors"] else "静态编译未通过"
        ]
        return base, False

    panel, _eff_end, _clamped, _cutoff = _trial_panel_clamped(
        engine, data_dir, compiled, asset_type, days, end_override=effective_end,
    )
    metrics, factor_frame = evaluate_compiled_factor(compiled, panel, days)
    max_corr, most_similar = compute_max_corr_with_existing(
        factor_frame, ref_rank_panel, ref_cols, days=days,
    )
    passed, status, reasons = _classify_screen(
        metrics, max_corr, most_similar, feasible=True, compiled_ok=True,
    )
    base["metrics"] = metrics
    base["max_corr_with_existing"] = max_corr
    base["most_similar_factor"] = most_similar
    base["passed_screen"] = passed
    base["screen_status"] = status
    base["screen_reasons"] = reasons
    return base, True


def _record_factory_trials(
    data_dir: Path,
    *,
    source_name: str,
    results: list[dict[str, Any]],
    n_trialed: int,
    effective_end: date,
) -> None:
    if n_trialed <= 0:
        return
    best_ir: float | None = None
    for item in results:
        ir = (item.get("metrics") or {}).get("ir")
        if isinstance(ir, (int, float)) and (best_ir is None or abs(ir) > abs(best_ir)):
            best_ir = float(ir)
    try:
        research_ledger.record_experiment(
            Path(data_dir),
            strategy_id="factor_factory",
            source="factor_factory",
            n_trials_added=n_trialed,
            sharpe=best_ir,
            end=effective_end.isoformat(),
            config={
                "source_name": source_name,
                "n_candidates": len(results),
                "n_trialed": n_trialed,
            },
        )
    except Exception as exc:  # noqa: BLE001 — 账本写入失败不阻断返回
        logger.warning("因子工厂写入 DSR 账本失败: %s", exc)


async def generate_factors_by_topic(
    topic: str,
    *,
    engine,
    data_dir: Path,
    count: int = 3,
    asset_type: str = "stock",
    days: int = 40,
    max_repair_rounds: int = MAX_REPAIR_ROUNDS,
    reference_date: date | None = None,
) -> dict[str, Any]:
    """按研究主题生成 N 个候选因子, 执行编译自修复、Holdout 钳制试算与相关性去重。"""
    cleaned_topic = (topic or "").strip()
    if not cleaned_topic:
        raise ValueError("研究主题不能为空")
    eff_count = max(1, min(int(count), 8))
    today = reference_date or cn_today()

    vault_info = holdout_vault.clamp_end_for_holdout(
        Path(data_dir), today, source="factor_factory", reference_date=today,
    )
    effective_end: date = vault_info["effective_end"]

    messages = [
        {"role": "system", "content": _topic_system_prompt(asset_type)},
        {
            "role": "user",
            "content": (
                f"研究主题: {cleaned_topic}\n"
                f"资产类型: {asset_type}\n"
                f"请生成 {eff_count} 个角度互补、有清晰金融逻辑的候选因子。"
            ),
        },
    ]
    raw = await generate_ai_text(messages, temperature=0.3, max_tokens=2800)
    parsed = parse_json_payload(raw)
    raw_factors = parsed.get("factors") if isinstance(parsed, dict) else parsed
    if not isinstance(raw_factors, list) or not raw_factors:
        raise ValueError("AI 未返回任何候选因子")

    ref_panel, ref_cols = build_reference_rank_panel(
        engine, Path(data_dir), asset_type=asset_type, days=days, effective_end=effective_end,
    )

    results: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    n_trialed = 0

    for idx, item in enumerate(raw_factors[:eff_count], start=1):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or f"候选因子{idx}").strip()[:32]
        base_id = normalize_factor_id(str(item.get("suggested_id") or name), name)
        suggested_id = base_id
        suffix = 2
        while suggested_id in used_ids:
            suggested_id = f"{base_id[:40]}_{suffix}"
            suffix += 1
        used_ids.add(suggested_id)

        direction = str(item.get("direction_hint") or "none").strip().lower()
        if direction not in _VALID_DIRECTIONS:
            direction = "none"
        cand = ExtractedFactorCandidate(
            name=name,
            suggested_id=suggested_id,
            economic_rationale=str(item.get("economic_rationale") or "").strip()[:500],
            math_formula=str(item.get("math_formula") or "").strip()[:500],
            direction_hint=direction,
            required_fields=[],
            feasible=True,
            missing_fields=[],
        )
        evaluated, was_trialed = await synthesize_and_evaluate_candidate(
            cand,
            engine=engine,
            data_dir=Path(data_dir),
            asset_type=asset_type,
            days=days,
            max_repair_rounds=max_repair_rounds,
            initial_lang=str(item.get("lang") or "dsl"),
            initial_formula=str(item.get("formula") or ""),
            effective_end=effective_end,
            ref_rank_panel=ref_panel,
            ref_cols=ref_cols,
        )
        if was_trialed:
            n_trialed += 1
        results.append(evaluated)

    _record_factory_trials(
        Path(data_dir),
        source_name=f"topic:{cleaned_topic[:40]}",
        results=results,
        n_trialed=n_trialed,
        effective_end=effective_end,
    )
    return {
        "ok": True,
        "mode": "topic",
        "source_name": cleaned_topic,
        "asset_type": asset_type,
        "days": days,
        "effective_end": effective_end.isoformat(),
        "vault_clamped": bool(vault_info.get("clamped")),
        "cutoff_date": vault_info.get("cutoff_date"),
        "vault_warning": vault_info.get("warning"),
        "n_trialed": n_trialed,
        "n_passed": sum(1 for r in results if r.get("passed_screen")),
        "candidates": results,
    }


async def generate_factors_from_report(
    *,
    text: str | None = None,
    pdf_bytes: bytes | None = None,
    source_name: str = "",
    engine,
    data_dir: Path,
    asset_type: str = "stock",
    days: int = 40,
    max_factors: int = 6,
    max_repair_rounds: int = MAX_REPAIR_ROUNDS,
    reference_date: date | None = None,
) -> dict[str, Any]:
    """从研报 PDF 或文本抽取因子并执行编译自修复、Holdout 钳制试算与去重。"""
    if pdf_bytes is not None:
        extraction = await extract_factors_from_pdf(
            pdf_bytes,
            filename=source_name or "report.pdf",
            asset_type=asset_type,
            max_factors=max_factors,
        )
    elif text is not None and text.strip():
        extraction = await extract_factors_from_text(
            text,
            source_name=source_name or "粘贴文本",
            asset_type=asset_type,
            max_factors=max_factors,
        )
    else:
        raise ValueError("请提供研报文本或 PDF 文件")

    today = reference_date or cn_today()
    vault_info = holdout_vault.clamp_end_for_holdout(
        Path(data_dir), today, source="factor_factory", reference_date=today,
    )
    effective_end: date = vault_info["effective_end"]

    ref_panel: pl.DataFrame | None = None
    ref_cols: list[str] = []
    if any(c.feasible for c in extraction.candidates):
        ref_panel, ref_cols = build_reference_rank_panel(
            engine, Path(data_dir), asset_type=asset_type, days=days, effective_end=effective_end,
        )

    results: list[dict[str, Any]] = []
    n_trialed = 0
    for cand in extraction.candidates:
        evaluated, was_trialed = await synthesize_and_evaluate_candidate(
            cand,
            engine=engine,
            data_dir=Path(data_dir),
            asset_type=asset_type,
            days=days,
            max_repair_rounds=max_repair_rounds,
            effective_end=effective_end,
            ref_rank_panel=ref_panel,
            ref_cols=ref_cols,
        )
        if was_trialed:
            n_trialed += 1
        results.append(evaluated)

    _record_factory_trials(
        Path(data_dir),
        source_name=f"report:{extraction.source_name[:40]}",
        results=results,
        n_trialed=n_trialed,
        effective_end=effective_end,
    )
    return {
        "ok": True,
        "mode": "report",
        "source_type": extraction.source_type,
        "source_name": extraction.source_name,
        "page_count": extraction.page_count,
        "chunks_total": extraction.chunks_total,
        "chunks_relevant": extraction.chunks_relevant,
        "skipped_reason": extraction.skipped_reason,
        "asset_type": asset_type,
        "days": days,
        "effective_end": effective_end.isoformat(),
        "vault_clamped": bool(vault_info.get("clamped")),
        "cutoff_date": vault_info.get("cutoff_date"),
        "vault_warning": vault_info.get("warning"),
        "n_trialed": n_trialed,
        "n_passed": sum(1 for r in results if r.get("passed_screen")),
        "candidates": results,
    }


def _allocate_unique_factor_id(requested: str, existing_ids: set[str]) -> str:
    base = normalize_factor_id(requested)
    if base not in existing_ids and get_factor(base) is None:
        return base
    for idx in range(2, 1000):
        suffix = f"_{idx}"
        cand = f"{base[: 43 - len(suffix)].rstrip('_')}{suffix}"
        if cand not in existing_ids and get_factor(cand) is None:
            return cand
    raise ValueError(f"无法为 {requested} 分配不冲突的因子 ID")


def save_factory_drafts(
    items: Sequence[dict[str, Any]],
    *,
    engine,
    data_dir: Path,
    asset_type: str = "stock",
    reference_date: date | None = None,
) -> dict[str, Any]:
    """服务端二次校验 (fail-closed) 并批量保存为 uf_* draft 因子 (绝不覆盖既有因子)。"""
    if not items:
        raise ValueError("未选择任何待保存因子")

    existing_ids = {str(d.get("id")) for d in store.load_all(Path(data_dir))}
    saved: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []

    for idx, raw in enumerate(items):
        label = str(raw.get("label") or raw.get("name") or "").strip()[:32]
        requested_id = str(raw.get("id") or raw.get("suggested_id") or label).strip()
        lang = str(raw.get("lang") or "dsl").strip().lower()
        formula = str(raw.get("formula") or "").strip()
        group = str(raw.get("group") or "AI工厂").strip()[:16] or "AI工厂"
        direction = str(raw.get("direction") or raw.get("direction_hint") or "none").strip().lower()
        if direction not in _VALID_DIRECTIONS:
            direction = "none"
        description = str(raw.get("description") or raw.get("economic_rationale") or "").strip()[:500]
        provenance = raw.get("provenance") if isinstance(raw.get("provenance"), dict) else {}

        if not label:
            failed.append({"index": idx, "id": requested_id, "error": "因子名称不能为空"})
            continue
        if lang not in _VALID_LANGS:
            failed.append({"index": idx, "id": requested_id, "error": f"不支持的公式语言: {lang}"})
            continue
        if not formula:
            failed.append({"index": idx, "id": requested_id, "error": "公式不能为空"})
            continue

        try:
            factor_id = _allocate_unique_factor_id(requested_id, existing_ids)
        except ValueError as exc:
            failed.append({"index": idx, "id": requested_id, "error": str(exc)})
            continue

        compiled = _compile_candidate(lang, formula)
        if not compiled.ok:
            first = compiled.errors[0]
            failed.append({
                "index": idx,
                "id": factor_id,
                "error": f"编译失败 [{first.code}]: {first.message}",
            })
            continue

        panel, _eff_end, _clamped, _cutoff = _trial_panel_clamped(
            engine, Path(data_dir), compiled, asset_type, 40, reference_date=reference_date,
        )
        if panel.is_empty():
            failed.append({
                "index": idx,
                "id": factor_id,
                "error": "当前无可用历史数据, 无法完成保存前试算 (fail-closed)",
            })
            continue
        try:
            prepared = compiled.frame_transform(panel) if compiled.frame_transform else None
        except Exception as exc:  # noqa: BLE001
            failed.append({"index": idx, "id": factor_id, "error": f"试算失败: {exc}"})
            continue
        if prepared is None:
            failed.append({"index": idx, "id": factor_id, "error": "面板缺少公式依赖列"})
            continue
        recent = prepared["date"].unique().sort().tail(40)
        if not recent.is_empty():
            prepared = prepared.filter(pl.col("date") >= recent.min())
        if prepared[FACTOR_COLUMN].is_not_null().sum() == 0:
            failed.append({
                "index": idx,
                "id": factor_id,
                "error": "公式在钳制期最近 40 个交易日输出全为空, 拒绝保存",
            })
            continue

        now = store._now()
        definition = {
            "id": factor_id,
            "kind": "custom",
            "lang": lang,
            "version": 1,
            "label": label,
            "group": group,
            "formula": formula,
            "description": description,
            "direction": direction,
            "status": "draft",  # 强制 draft, 忽略入参任何激活请求
            "archived": False,
            "provenance": provenance,
            "created_at": now,
            "updated_at": now,
        }
        try:
            store.register_definition(definition)
        except ValueError as exc:
            failed.append({"index": idx, "id": factor_id, "error": str(exc)})
            continue
        store.save_one(Path(data_dir), definition)
        existing_ids.add(factor_id)
        saved.append({
            "id": factor_id,
            "label": label,
            "lang": lang,
            "status": "draft",
            "version": 1,
        })

    return {"ok": len(saved) > 0, "saved": saved, "failed": failed}
