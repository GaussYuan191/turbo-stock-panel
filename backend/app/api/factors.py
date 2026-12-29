"""因子注册表 API — 因子库 (P1) + 公式校验/试算 (P2) + 自定义/复合因子 CRUD (P3)。"""
from __future__ import annotations

import contextlib
import json
import logging
from collections.abc import Iterator
from typing import Any

import polars as pl
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.factors import ai_factory, store
from app.factors.ai_factory import _trial_panel_clamped
from app.factors.dsl import FACTOR_COLUMN, compile_formula
from app.factors.py_expr import compile_python_expression
from app.factors.registry import (
    all_factors,
    factor_dependencies,
    factor_warmup_bars,
    get_factor,
    unregister_factor,
)
from app.factors.report_extractor import MAX_PDF_BYTES
from app.market_time import cn_today

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/factors", tags=["factors"])

# 显式导出供外部调用与测试复用
__all__ = ["_trial_panel_clamped", "router"]


@router.get("")
def list_factors(request: Request, asset_type: str | None = Query(default=None, pattern="^(stock|etf)$")) -> dict:
    """注册表因子列表; asset_type 过滤适用资产 (财务因子仅股票)。

    附带生命周期 status (draft/active/watch/retired, 仅盘上定义的自定义/复合
    因子有): registry 的 stability 是 status 的二元投影 (active→stable, 其余
    →experimental), 管理界面需要完整状态, 在此按 id 合并下发。
    """
    specs = all_factors(asset_type=asset_type)
    status_by_id: dict[str, str] = {}
    archived_by_id: dict[str, bool] = {}
    # 数据目录不可用时退化为不带 status — 内置因子列表不因此不可用
    with contextlib.suppress(HTTPException):
        disk = {
            str(definition.get("id")): definition
            for definition in store.load_all(_data_dir(request))
        }
        status_by_id = {fid: str(d.get("status", "draft")) for fid, d in disk.items()}
        archived_by_id = {fid: d.get("archived") is True for fid, d in disk.items()}
    return {
        "factors": [
            {
                "id": spec.id,
                "label": spec.label,
                "group": spec.group,
                "kind": spec.kind,
                "lang": spec.lang,
                "version": spec.version,
                "formula": spec.formula_text,
                "direction": spec.direction,
                "unit": spec.unit,
                "warmup_bars": factor_warmup_bars([spec.id]),
                "pit": spec.pit,
                "asset_types": sorted(spec.asset_types),
                "stability": spec.stability,
                "status": status_by_id.get(spec.id),
                "archived": archived_by_id.get(spec.id, False),
                "scale_free": spec.scale_free,
                "dependencies": sorted(factor_dependencies([spec.id])) if spec.inputs else [],
            }
            for spec in specs
        ]
    }


class FormulaValidateRequest(BaseModel):
    formula: str = Field(..., min_length=1, max_length=2000)
    lang: str = Field(default="dsl", pattern="^(dsl|python)$")


def _compiled_payload(compiled) -> dict:
    return {
        "ok": compiled.ok,
        "errors": [error.to_dict() for error in compiled.errors],
        "dependencies": sorted(compiled.dependencies),
        "referenced_factors": sorted(compiled.referenced_factors),
        "warmup_bars": compiled.warmup_bars,
        "cross_sectional": compiled.cross_sectional,
    }


@router.post("/validate")
def validate_formula(req: FormulaValidateRequest) -> dict:
    """公式校验: 语法/语义/窗口纪律/依赖推导, 编译期 fail-closed。

    lang=dsl → 受限公式; lang=python → T2 表达式级 Python (P3)。"""
    if req.lang == "python":
        return _compiled_payload(compile_python_expression(req.formula))
    return _compiled_payload(compile_formula(req.formula))


class FormulaTrialRequest(FormulaValidateRequest):
    asset_type: str = Field(default="stock", pattern="^(stock|etf)$")
    days: int = Field(default=40, ge=20, le=120)


def _trial_panel(request: Request, compiled, asset_type: str, days: int) -> pl.DataFrame:
    from app.api.backtest import _get_engine
    from app.backtest.factor import FactorBacktestService, FactorBatchConfig

    today = cn_today()
    names = sorted(set(compiled.dependencies).union(compiled.referenced_factors))
    config = FactorBatchConfig(
        factor_names=names, symbols=None, start=today, end=today, asset_type=asset_type,
    )
    return FactorBacktestService(_get_engine(request))._load_factor_panel(
        config, names, warmup_bars=compiled.warmup_bars + days,
    )


@router.post("/trial")
def trial_formula(req: FormulaTrialRequest, request: Request) -> dict:
    """公式试算: 最近 N 个交易日截面 Rank IC 快照 (复用回测面板与虚拟因子物化路径)。"""
    compiled = (
        compile_python_expression(req.formula) if req.lang == "python" else compile_formula(req.formula)
    )
    if not compiled.ok:
        raise HTTPException(status_code=400, detail={"errors": [error.to_dict() for error in compiled.errors]})

    panel = _trial_panel(request, compiled, req.asset_type, req.days)
    if panel.is_empty():
        raise HTTPException(status_code=400, detail="当前数据目录无可用历史数据, 无法试算")

    if compiled.frame_transform is None:
        raise HTTPException(status_code=500, detail="编译产物缺少帧变换")
    prepared = compiled.frame_transform(panel)
    if prepared is None:
        raise HTTPException(
            status_code=400,
            detail={"errors": [{
                "code": "E013", "message": "依赖列不可用: 面板缺少公式所需列",
                "position": {"offset": 0, "line": 1},
                "detail": {"missing": sorted((compiled.dependencies | compiled.referenced_factors) - set(panel.columns))},
            }]},
        )

    total_rows = panel.height
    frame = (
        prepared
        .with_columns(
            (pl.col("close").shift(-1).over("symbol") / pl.col("close") - 1.0).alias("_next_return")
        )
        .filter(pl.col(FACTOR_COLUMN).is_not_null())
        .unique(subset=["symbol", "date"], keep="last")
        .sort(["symbol", "date"])
    )
    non_null_rows = frame.height
    if non_null_rows == 0:
        return {
            "ok": True, "n_dates": 0, "null_ratio": 1.0,
            "ic_mean": None, "ic_std": None, "ir": None, "ic_win_rate": None,
            "ic_series": [], "message": "试算区间内公式输出全为空 (检查预热窗口与数据范围)",
        }

    ic_frame = (
        frame.filter(pl.col("_next_return").is_not_null())
        .group_by("date")
        .agg(
            pl.corr(pl.col(FACTOR_COLUMN).rank(method="average"), pl.col("_next_return").rank(method="average")).alias("ic"),
            pl.len().alias("n_symbols"),
        )
        # 截面值全相同时 pl.corr 返回 NaN (非 null), 与 FactorBacktestService 同口径剔除
        .filter(pl.col("ic").is_not_null() & pl.col("ic").is_finite())
        .sort("date")
        .tail(req.days)
    )
    ic_series = [
        {"date": str(row["date"]), "ic": round(row["ic"], 4), "n_symbols": row["n_symbols"]}
        for row in ic_frame.to_dicts()
    ]
    if ic_frame.is_empty():
        return {
            "ok": True, "n_dates": 0, "null_ratio": round(1.0 - non_null_rows / max(total_rows, 1), 4),
            "ic_mean": None, "ic_std": None, "ir": None, "ic_win_rate": None,
            "ic_series": [], "message": "无有效 IC 截面 (需每期 ≥2 只标的)",
        }
    stats = ic_frame.select(
        pl.col("ic").mean().alias("mean"),
        pl.col("ic").std(ddof=0).alias("std"),
        (pl.col("ic") > 0).mean().alias("win"),
    ).row(0, named=True)
    ic_std = stats["std"]
    # Newey-West t (lag=1): 与检验页同源口径, 样本过少时不给 (fail-closed)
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
        "null_ratio": round(1.0 - non_null_rows / max(total_rows, 1), 4),
        "ic_mean": round(stats["mean"], 4),
        "ic_std": None if ic_std is None else round(ic_std, 4),
        "ir": None if not ic_std or ic_std == 0 else round(stats["mean"] / ic_std, 3),
        "ic_win_rate": round(stats["win"], 4),
        "t_newey_west": t_newey_west,
        "ic_series": ic_series,
    }


# ── 自定义/复合因子 CRUD (P3) ──────────────────────────────


class CustomFactorCreateRequest(BaseModel):
    id: str | None = Field(default=None, max_length=48)
    label: str = Field(..., min_length=1, max_length=32)
    group: str = Field(default="自定义", max_length=16)
    formula: str = Field(..., min_length=1, max_length=2000)
    description: str = Field(default="", max_length=500)
    direction: str = Field(default="none", pattern="^(high|low|none)$")


class CompositeFactorCreateRequest(BaseModel):
    id: str | None = Field(default=None, max_length=48)
    label: str = Field(..., min_length=1, max_length=32)
    group: str = Field(default="组合", max_length=16)
    members: dict[str, float] = Field(..., min_length=2, max_length=8)
    description: str = Field(default="", max_length=500)
    direction: str = Field(default="none", pattern="^(high|low|none)$")


def _data_dir(request: Request):
    from pathlib import Path

    data_dir = getattr(getattr(request.app.state, "repo", None), "store", None)
    root = getattr(data_dir, "data_dir", None) if data_dir is not None else None
    if root is None:
        raise HTTPException(status_code=500, detail="数据目录不可用")
    return Path(root)


def _slugify_id(label: str, prefix: str) -> str:
    base = "".join(ch if ch.isascii() and (ch.isalnum() or ch == "_") else "_" for ch in label.lower())
    candidate = f"{prefix}_{base}".strip("_")[:44]
    import re

    candidate = re.sub(r"_+", "_", candidate)
    return candidate or f"{prefix}_f"


def _resolve_id(requested: str | None, label: str, prefix: str) -> str:
    return requested.strip() if requested and requested.strip() else _slugify_id(label, prefix)


def _next_version(data_dir, factor_id: str) -> int:
    for definition in store.load_all(data_dir):
        if str(definition.get("id")) == factor_id:
            return int(definition.get("version", 1)) + 1
    return 1


def _trial_nonempty(request: Request, formula: str, asset_type: str = "stock") -> None:
    """保存前置校验: 公式在最近 40 个交易日有非空输出 (设计 §3.5, fail-closed)。"""
    compiled = compile_formula(formula)
    if not compiled.ok:
        raise HTTPException(status_code=400, detail={"errors": [e.to_dict() for e in compiled.errors]})
    panel = _trial_panel(request, compiled, asset_type, 40)
    if panel.is_empty():
        raise HTTPException(status_code=400, detail="当前无历史数据, 无法完成保存前试算 (fail-closed)")
    prepared = compiled.frame_transform(panel) if compiled.frame_transform else None
    if prepared is not None:
        recent = prepared["date"].unique().sort().tail(40)
        prepared = prepared.filter(pl.col("date") >= recent.min())
    if prepared is None or prepared[FACTOR_COLUMN].is_not_null().sum() == 0:
        raise HTTPException(status_code=400, detail="公式在最近 40 个交易日输出全为空, 拒绝保存")


@router.post("/custom")
def create_custom_factor(req: CustomFactorCreateRequest, request: Request) -> dict:
    """保存自定义公式因子: 编译通过 + 服务端试算非空 (fail-closed)。"""
    data_dir = _data_dir(request)
    factor_id = _resolve_id(req.id, req.label, "uf")
    definition = {
        "id": factor_id,
        "kind": "custom",
        "version": _next_version(data_dir, factor_id),
        "label": req.label,
        "group": req.group,
        "formula": req.formula,
        "description": req.description,
        "direction": req.direction,
        "status": "draft",
        "archived": False,
        "created_at": store._now(),
        "updated_at": store._now(),
    }
    try:
        store.to_spec(definition)  # 先做 schema/id/编译校验
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _trial_nonempty(request, req.formula)
    try:
        store.register_definition(definition)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.save_one(data_dir, definition)
    return {"ok": True, "id": factor_id, "version": definition["version"]}


@router.post("/composite")
def create_composite_factor(req: CompositeFactorCreateRequest, request: Request) -> dict:
    """保存复合因子: 成员校验 + 循环引用检查 (无需试算, 值由成员物化路径计算)。"""
    data_dir = _data_dir(request)
    factor_id = _resolve_id(req.id, req.label, "cf")
    definition = {
        "id": factor_id,
        "kind": "composite",
        "version": _next_version(data_dir, factor_id),
        "label": req.label,
        "group": req.group,
        "members": req.members,
        "description": req.description,
        "direction": req.direction,
        "status": "draft",
        "archived": False,
        "created_at": store._now(),
        "updated_at": store._now(),
    }
    try:
        store.register_definition(definition)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.save_one(data_dir, definition)
    return {"ok": True, "id": factor_id, "version": definition["version"]}


class CustomFactorUpdateRequest(BaseModel):
    label: str = Field(..., min_length=1, max_length=32)
    group: str = Field(default="自定义", max_length=16)
    formula: str = Field(..., min_length=1, max_length=2000)
    description: str = Field(default="", max_length=500)
    direction: str = Field(default="none", pattern="^(high|low|none)$")


@router.post("/custom/{factor_id}/update")
def update_custom_factor(factor_id: str, req: CustomFactorUpdateRequest, request: Request) -> dict:
    """编辑已有自定义因子: 编译校验 + 试算非空 (与创建同一门禁) → 版本提升注册。

    公式变化时状态回 draft (生命周期语义: 编辑后需重新检验激活); 仅改名称/分组保留状态。
    """
    data_dir = _data_dir(request)
    target = None
    for definition in store.load_all(data_dir):
        if str(definition.get("id")) == factor_id:
            target = definition
            break
    if target is None:
        raise HTTPException(status_code=404, detail=f"自定义因子不存在: {factor_id}")
    if str(target.get("kind", "custom")) != "custom":
        raise HTTPException(status_code=400, detail=f"仅自定义因子支持公式编辑 (kind={target.get('kind')})")
    formula_changed = str(target.get("formula")) != req.formula
    if formula_changed:
        _trial_nonempty(request, req.formula)
    target.update({
        "label": req.label,
        "group": req.group,
        "formula": req.formula,
        "description": req.description,
        "direction": req.direction,
        "version": int(target.get("version", 1)) + 1,  # 版本提升 → 注册表允许覆盖
        "status": "draft" if formula_changed else str(target.get("status", "draft")),
        "updated_at": store._now(),
    })
    try:
        store.register_definition(target)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.save_one(data_dir, target)
    return {"ok": True, "id": factor_id, "version": target["version"], "status": target["status"]}


def _iter_json_strings(node) -> Iterator[str]:
    """递归产出 JSON 树中的所有字符串键与值 (用于精确等值匹配)。"""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from _iter_json_strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_json_strings(item)


def _strategy_references_factor(text: str, factor_id: str) -> bool:
    """策略 JSON 是否引用该因子 — 解析后对字符串键值精确等值匹配。

    历史实现为子串包含 (`factor_id in text`), id 互为前缀时误报
    (删 uf_a 被 uf_ab 的引用挡住), 把无害删除逼成危险的强删路径。
    JSON 损坏时回退子串匹配 (fail-closed: 宁可误拒不可漏放)。
    """
    try:
        parsed = json.loads(text)
    except ValueError:
        return factor_id in text
    return any(value == factor_id for value in _iter_json_strings(parsed))


def _find_references(data_dir, factor_id: str) -> list[str]:
    """扫描策略与复合因子定义中的引用 (删除前 fail-closed 检查)。"""
    references: list[str] = []
    strategies_dir = data_dir / "strategies"
    if strategies_dir.is_dir():
        for file in strategies_dir.glob("*.json"):
            try:
                text = file.read_text(encoding="utf-8")
            except OSError:
                continue
            if _strategy_references_factor(text, factor_id):
                references.append(f"strategies/{file.name}")
    for definition in store.load_all(data_dir):
        if str(definition.get("id")) == factor_id:
            continue
        spec = get_factor(str(definition.get("id")))
        members = definition.get("members")
        if (isinstance(members, dict) and factor_id in members) or (spec and factor_id in spec.inputs):
            references.append(f"custom_factors/{definition.get('id')}.json")
    return references


@router.delete("/custom/{factor_id}")
def delete_custom_factor(factor_id: str, request: Request, force: bool = Query(default=False)) -> dict:
    """删除自定义/复合因子; 有引用时列出引用方并拒绝 (需 force)。"""
    data_dir = _data_dir(request)
    from app.factors.registry import get_factor

    # 引用检查必须排在存在性判定之前: 下面用来探测「盘上是否有定义」的
    # store.delete_one 本身就会删文件, 反过来会出现「拒绝删除」但定义已被删掉。
    references = _find_references(data_dir, factor_id)
    if references and not force:
        raise HTTPException(
            status_code=409,
            detail={"message": "该因子仍有引用, 拒绝删除 (可带 force=true 强制)", "references": references},
        )
    if get_factor(factor_id) is None and not store.delete_one(data_dir, factor_id):
        raise HTTPException(status_code=404, detail=f"因子不存在: {factor_id}")
    try:
        unregister_factor(factor_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.delete_one(data_dir, factor_id)
    return {"ok": True, "id": factor_id, "removed_references": references}


class FactorStatusRequest(BaseModel):
    status: str = Field(..., pattern="^(draft|active|watch|retired)$")


@router.post("/custom/{factor_id}/status")
def update_factor_status(factor_id: str, req: FactorStatusRequest, request: Request) -> dict:
    """生命周期状态迁移 (P4): draft->active->watch->retired, 编辑后回 draft。"""
    data_dir = _data_dir(request)
    target = None
    for definition in store.load_all(data_dir):
        if str(definition.get("id")) == factor_id:
            target = definition
            break
    if target is None:
        raise HTTPException(status_code=404, detail=f"自定义因子不存在: {factor_id}")
    target["status"] = req.status
    target["updated_at"] = store._now()
    try:
        # 动态因子先注销再注册: 元数据变更 (status/group) 不提升版本,
        # 直接 register 会因"版本未提升"被拒 (启动加载后的真实路径)
        unregister_factor(factor_id)
        store.register_definition(target)  # 状态与 stability 联动
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.save_one(data_dir, target)
    return {"ok": True, "id": factor_id, "status": req.status}


class FactorGroupRequest(BaseModel):
    group: str = Field(..., min_length=1, max_length=24)


def _set_factor_archived(factor_id: str, archived: bool, request: Request) -> dict:
    """归档/恢复自定义或复合因子 (可逆): 只改标记位, 不注销注册表 ——
    已引用该因子的策略/信号/评分列照常计算, 归档只影响因子库与选择器可见性。"""
    data_dir = _data_dir(request)
    target = None
    for definition in store.load_all(data_dir):
        if str(definition.get("id")) == factor_id:
            target = definition
            break
    if target is None:
        raise HTTPException(status_code=404, detail=f"自定义因子不存在: {factor_id}")
    target["archived"] = archived
    target["archived_at"] = store._now() if archived else None
    target["updated_at"] = store._now()
    store.save_one(data_dir, target)
    return {"ok": True, "id": factor_id, "archived": archived}


@router.post("/custom/{factor_id}/archive")
def archive_factor(factor_id: str, request: Request) -> dict:
    """归档因子: 移入档案库, 可随时恢复; 不删除定义文件。"""
    return _set_factor_archived(factor_id, True, request)


@router.post("/custom/{factor_id}/unarchive")
def unarchive_factor(factor_id: str, request: Request) -> dict:
    """恢复因子: 档案库移回因子库。"""
    return _set_factor_archived(factor_id, False, request)


@router.post("/custom/{factor_id}/group")
def update_factor_group(factor_id: str, req: FactorGroupRequest, request: Request) -> dict:
    """修改单个自定义/复合因子的分组 (内置因子分组与快照/预设绑定, 不可改)。"""
    data_dir = _data_dir(request)
    group = req.group.strip()
    if not group:
        raise HTTPException(status_code=400, detail="分组名不能为空")
    target = None
    for definition in store.load_all(data_dir):
        if str(definition.get("id")) == factor_id:
            target = definition
            break
    if target is None:
        raise HTTPException(status_code=404, detail=f"自定义因子不存在: {factor_id}")
    target["group"] = group
    target["updated_at"] = store._now()
    try:
        unregister_factor(factor_id)
        store.register_definition(target)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.save_one(data_dir, target)
    return {"ok": True, "id": factor_id, "group": group}


# ── AI 自由因子工厂 & 研报提取 ──────────────────────────────


class FactorAiGenerateRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=500)
    count: int = Field(default=3, ge=1, le=8)
    asset_type: str = Field(default="stock", pattern="^(stock|etf)$")
    days: int = Field(default=40, ge=20, le=120)
    max_repair_rounds: int = Field(default=3, ge=0, le=5)


class FactorAiSaveDraftItem(BaseModel):
    id: str | None = Field(default=None, max_length=48)
    suggested_id: str | None = Field(default=None, max_length=48)
    label: str | None = Field(default=None, max_length=32)
    name: str | None = Field(default=None, max_length=32)
    group: str = Field(default="AI工厂", max_length=16)
    lang: str = Field(default="dsl", pattern="^(dsl|python)$")
    formula: str = Field(..., min_length=1, max_length=4000)
    description: str = Field(default="", max_length=500)
    economic_rationale: str = Field(default="", max_length=500)
    direction: str | None = Field(default=None, pattern="^(high|low|none)$")
    direction_hint: str | None = Field(default=None, pattern="^(high|low|none)$")
    provenance: dict[str, Any] = Field(default_factory=dict)


class FactorAiSaveDraftsRequest(BaseModel):
    items: list[FactorAiSaveDraftItem] = Field(..., min_length=1, max_length=20)
    asset_type: str = Field(default="stock", pattern="^(stock|etf)$")


def _require_ai_configured() -> None:
    from app.services.ai_provider import ai_configured

    if not ai_configured():
        raise HTTPException(status_code=400, detail="AI 未配置，请先在设置页配置 API Key 与模型")


@router.post("/ai/generate")
async def ai_generate_factors(req: FactorAiGenerateRequest, request: Request) -> dict:
    """按研究主题生成候选因子, 执行编译自修复、Holdout 钳制试算与相关性去重。"""
    from app.api.backtest import _get_engine

    _require_ai_configured()
    data_dir = _data_dir(request)
    engine = _get_engine(request)
    try:
        return await ai_factory.generate_factors_by_topic(
            req.topic,
            engine=engine,
            data_dir=data_dir,
            count=req.count,
            asset_type=req.asset_type,
            days=req.days,
            max_repair_rounds=req.max_repair_rounds,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("AI 因子工厂生成失败")
        raise HTTPException(status_code=500, detail="AI 因子生成失败, 请稍后重试") from exc


@router.post("/ai/from-report")
async def ai_factors_from_report(request: Request) -> dict:
    """从研报 PDF (multipart/form-data) 或文本 (JSON/form) 提取因子并批量钳制试算。"""
    from app.api.backtest import _get_engine

    _require_ai_configured()
    data_dir = _data_dir(request)
    engine = _get_engine(request)

    content_type = (request.headers.get("content-type") or "").lower()
    text: str | None = None
    pdf_bytes: bytes | None = None
    source_name = ""
    asset_type = "stock"
    days = 40
    max_factors = 6
    max_repair_rounds = 3

    try:
        if "multipart/form-data" in content_type:
            form = await request.form()
            asset_type = str(form.get("asset_type") or "stock")
            if asset_type not in ("stock", "etf"):
                raise ValueError("asset_type 必须为 stock 或 etf")
            days = max(20, min(120, int(form.get("days") or 40)))
            max_factors = max(1, min(12, int(form.get("max_factors") or 6)))
            max_repair_rounds = max(0, min(5, int(form.get("max_repair_rounds") or 3)))
            source_name = str(form.get("source_name") or "").strip()

            upload = form.get("file")
            if upload is not None and hasattr(upload, "read"):
                raw = await upload.read(MAX_PDF_BYTES + 1)
                if len(raw) > MAX_PDF_BYTES:
                    raise ValueError("PDF 文件超过 20 MB 限制")
                if raw:
                    pdf_bytes = raw
                    if not source_name:
                        source_name = str(getattr(upload, "filename", "") or "report.pdf")
            raw_text = form.get("text")
            if pdf_bytes is None and isinstance(raw_text, str) and raw_text.strip():
                text = raw_text
                source_name = source_name or "粘贴文本"
        else:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("请求体必须是 JSON 对象")
            raw_text = body.get("text")
            if isinstance(raw_text, str) and raw_text.strip():
                text = raw_text
            source_name = str(body.get("source_name") or "粘贴文本").strip()
            asset_type = str(body.get("asset_type") or "stock")
            if asset_type not in ("stock", "etf"):
                raise ValueError("asset_type 必须为 stock 或 etf")
            days = max(20, min(120, int(body.get("days") or 40)))
            max_factors = max(1, min(12, int(body.get("max_factors") or 6)))
            max_repair_rounds = max(0, min(5, int(body.get("max_repair_rounds") or 3)))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"请求解析失败: {exc}") from exc

    if pdf_bytes is None and not text:
        raise HTTPException(status_code=400, detail="请提供研报文本或上传 PDF 文件")

    try:
        return await ai_factory.generate_factors_from_report(
            text=text,
            pdf_bytes=pdf_bytes,
            source_name=source_name,
            engine=engine,
            data_dir=data_dir,
            asset_type=asset_type,
            days=days,
            max_factors=max_factors,
            max_repair_rounds=max_repair_rounds,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("研报因子提取失败")
        raise HTTPException(status_code=500, detail="研报因子提取失败, 请稍后重试") from exc


@router.post("/ai/save-drafts")
def ai_save_factor_drafts(req: FactorAiSaveDraftsRequest, request: Request) -> dict:
    """服务端二次校验 (fail-closed) 后批量保存 AI 因子为 uf_* draft 草稿。"""
    from app.api.backtest import _get_engine

    data_dir = _data_dir(request)
    engine = _get_engine(request)
    try:
        result = ai_factory.save_factory_drafts(
            [item.model_dump() for item in req.items],
            engine=engine,
            data_dir=data_dir,
            asset_type=req.asset_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not result["saved"]:
        first_err = result["failed"][0]["error"] if result["failed"] else "保存失败"
        raise HTTPException(status_code=400, detail={"message": first_err, "failed": result["failed"]})
    return result
