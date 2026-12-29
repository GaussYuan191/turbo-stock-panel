"""研报 PDF / 文本因子抽取器 (RD-Agent pdf_loader 三阶段思想迁移).

流水线:
1. 文本提取与分块 (支持纯文本 / Markdown 或纯 Python pypdf 解析 PDF, ≤20MB / ≤120 页)
2. 相关性初筛 (跳过不含可量化因子公式的纯宏观/新闻/目录片段)
3. 结构化抽取 + 去重 + 字段可行性检查 (对照 BASE_COLUMNS ∪ all_factors())

所有提示词内联为模块常量, 不新增非 .py 静态资源文件, 兼容 Web 与 TSP.exe 冻结态。
"""
from __future__ import annotations

import io
import json
import logging
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from app.factors import dsl
from app.factors.registry import all_factors
from app.services.ai_provider import generate_ai_text

logger = logging.getLogger(__name__)

MAX_PDF_BYTES = 20 * 1024 * 1024  # 20 MB
MAX_PDF_PAGES = 120
MAX_TEXT_CHARS = 120_000
CHUNK_CHARS = 6_000
CHUNK_OVERLAP = 300
MAX_CHUNKS = 12
MAX_EXTRACTED_FACTORS = 12

_VALID_DIRECTIONS = frozenset({"high", "low", "none"})
_UF_ID_RE = re.compile(r"^uf_[a-z0-9_]{1,40}$")
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)

# 常见研报字段别名 → 本地标准列名 (保守映射, 不做猜测性替换)
_FIELD_ALIASES: dict[str, str] = {
    "vol": "volume",
    "amt": "amount",
    "pre_close": "prev_close",
    "turnover": "turnover_rate",
    "pct_chg": "change_pct",
    "pct_change": "change_pct",
    "daily_return": "change_pct",
    "ret": "change_pct",
    "return": "change_pct",
}

_RELEVANCE_SYSTEM_PROMPT = """你是量化研报初筛助手。判断给定研报片段是否包含【可量化的股票/ETF选股因子】描述或公式。
纯宏观评论、新闻摘要、目录、免责声明、合规条款、行业定性观点属于不相关。
只返回一段合法 JSON 对象, 不要任何额外文字:
{"relevant": true, "reason": "一句话原因"}"""

_EXTRACT_SYSTEM_PROMPT = """你是量化因子抽取助手。请从给定研报片段中抽取所有可量化的横截面/时序选股因子。
要求:
1. 每个因子只输出可验证的定量逻辑, 不要编造原文未提及的复杂公式。
2. suggested_id 必须是小写字母/数字/下划线组成的英文短 ID, 以 uf_ 开头, 总长度 ≤ 43。
3. direction_hint 只能是 "high"(值越大预期收益越高)、"low"(值越小预期收益越高) 或 "none"。
4. required_fields 列出公式所需的原始数据字段名 (尽量使用常见英文名如 close, open, high, low, volume, amount, turnover_rate, change_pct, prev_close, raw_close, pe_ttm, pb, roe 等; 若原文明确依赖盘口委托簿/逐笔成交/Level-2等, 请如实填写如 level2_order_book, tick_bid_vol, order_flow)。
5. 如果该片段实际没有明确因子, 返回空数组 {"factors": []}。

只返回合法 JSON 对象, 不要任何额外文字:
{
  "factors": [
    {
      "name": "因子中文名(≤32字)",
      "suggested_id": "uf_example_factor",
      "economic_rationale": "金融/经济逻辑(1-2句)",
      "math_formula": "原文数学表达式或中文定义",
      "direction_hint": "high",
      "required_fields": ["close", "volume"],
      "source_excerpt": "原文关键短句(≤160字)"
    }
  ]
}"""


@dataclass
class ExtractedFactorCandidate:
    name: str
    suggested_id: str
    economic_rationale: str
    math_formula: str
    direction_hint: str = "none"
    required_fields: list[str] = field(default_factory=list)
    feasible: bool = True
    missing_fields: list[str] = field(default_factory=list)
    source_excerpt: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ReportExtractionResult:
    source_type: str  # "text" | "pdf"
    source_name: str
    page_count: int | None
    chunks_total: int
    chunks_relevant: int
    candidates: list[ExtractedFactorCandidate]
    skipped_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_type": self.source_type,
            "source_name": self.source_name,
            "page_count": self.page_count,
            "chunks_total": self.chunks_total,
            "chunks_relevant": self.chunks_relevant,
            "candidates": [c.to_dict() for c in self.candidates],
            "skipped_reason": self.skipped_reason,
        }


def normalize_factor_id(raw: str | None, fallback_name: str = "factor") -> str:
    """规范化为合法的自定义因子 ID (^uf_[a-z0-9_]{1,40}$)。"""
    text = (raw or "").strip().lower()
    if not text:
        text = fallback_name.strip().lower()
    if text.startswith("uf_"):
        text = text[3:]
    cleaned = re.sub(r"[^a-z0-9_]+", "_", text)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned:
        cleaned = "factor"
    candidate = f"uf_{cleaned[:40]}".rstrip("_")
    if not _UF_ID_RE.match(candidate):
        return "uf_factor"
    return candidate


def _dedupe_factor_id(suggested: str, used: set[str]) -> str:
    base = normalize_factor_id(suggested)
    if base not in used:
        used.add(base)
        return base
    for idx in range(2, 1000):
        suffix = f"_{idx}"
        body = base[: 43 - len(suffix)].rstrip("_")
        candidate = f"{body}{suffix}"
        if _UF_ID_RE.match(candidate) and candidate not in used:
            used.add(candidate)
            return candidate
    fallback = f"uf_f_{len(used) + 1}"
    used.add(fallback)
    return fallback


def parse_json_payload(raw_text: str) -> Any:
    """容错解析 LLM 返回的 JSON (支持 ```json 代码块与散文包裹)。"""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("LLM 返回内容为空")

    candidates = [text]
    for match in _CODE_FENCE_RE.finditer(text):
        candidates.append(match.group(1).strip())

    for cand in candidates:
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            continue

    # 回退: 提取首个 {...} 或 [...] 片段
    for start_ch, end_ch in (("{", "}"), ("[", "]")):
        start = text.find(start_ch)
        end = text.rfind(end_ch)
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                continue

    raise ValueError("无法从 LLM 输出解析合法 JSON")


def extract_text_from_pdf(raw_bytes: bytes, *, filename: str = "report.pdf") -> tuple[str, int]:
    """用纯 Python pypdf 从 PDF 字节流提取文本, 强制限制大小与页数。"""
    if not raw_bytes:
        raise ValueError("PDF 文件为空")
    if len(raw_bytes) > MAX_PDF_BYTES:
        raise ValueError(f"PDF 文件超过 20 MB 限制 ({len(raw_bytes) / (1024 * 1024):.1f} MB)")

    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("未安装 pypdf 依赖, 无法解析 PDF 研报") from exc

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise ValueError(f"PDF 解析失败 ({filename}): {exc}") from exc

    page_count = len(reader.pages)
    if page_count == 0:
        raise ValueError("PDF 不包含任何页面")
    if page_count > MAX_PDF_PAGES:
        raise ValueError(f"PDF 页数超过 120 页限制 ({page_count} 页)")

    parts: list[str] = []
    for idx, page in enumerate(reader.pages, start=1):
        try:
            page_text = (page.extract_text() or "").strip()
        except Exception:  # noqa: BLE001 — 单页异常跳过, 不阻断整篇提取
            page_text = ""
        if page_text:
            parts.append(f"[Page {idx}]\n{page_text}")

    combined = "\n\n".join(parts).strip()
    if not combined:
        raise ValueError("PDF 未提取到可用文本（可能是纯扫描图片）")
    return combined, page_count


def chunk_report_text(
    text: str,
    *,
    chunk_size: int = CHUNK_CHARS,
    overlap: int = CHUNK_OVERLAP,
    max_chunks: int = MAX_CHUNKS,
) -> list[str]:
    """按段落边界将研报文本切分为受限块数。"""
    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError("研报文本为空")
    if len(cleaned) > MAX_TEXT_CHARS:
        cleaned = cleaned[:MAX_TEXT_CHARS]

    if len(cleaned) <= chunk_size:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    total = len(cleaned)
    while start < total and len(chunks) < max_chunks:
        end = min(total, start + chunk_size)
        if end < total:
            # 尽量在段落或句号边界切分
            split_at = cleaned.rfind("\n\n", start + chunk_size // 2, end)
            if split_at == -1:
                split_at = cleaned.rfind("\n", start + chunk_size // 2, end)
            if split_at == -1:
                split_at = cleaned.rfind("。", start + chunk_size // 2, end)
                if split_at != -1:
                    split_at += 1
            if split_at != -1 and split_at > start:
                end = split_at
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= total:
            break
        start = max(end - overlap, start + 1)
    return chunks


def _available_fields(asset_type: str = "stock") -> set[str]:
    fields = set(dsl.BASE_COLUMNS)
    for spec in all_factors(asset_type=asset_type):
        fields.add(spec.id)
    return fields


def check_field_feasibility(
    required_fields: Sequence[str],
    *,
    asset_type: str = "stock",
) -> tuple[bool, list[str], list[str]]:
    """检查候选因子依赖字段是否均在本地数据可用 (BASE_COLUMNS ∪ all_factors)。

    返回: (feasible, normalized_fields, missing_fields)
    """
    available = _available_fields(asset_type)
    normalized: list[str] = []
    missing: list[str] = []
    seen: set[str] = set()
    for raw in required_fields:
        token = str(raw or "").strip()
        if not token:
            continue
        low = token.lower()
        mapped = token if token in available else _FIELD_ALIASES.get(low, low)
        if mapped in seen:
            continue
        seen.add(mapped)
        normalized.append(mapped)
        if mapped not in available:
            missing.append(token)
    return (len(missing) == 0), normalized, missing


async def _screen_chunk_relevance(chunk: str) -> tuple[bool, str]:
    messages = [
        {"role": "system", "content": _RELEVANCE_SYSTEM_PROMPT},
        {"role": "user", "content": f"研报片段:\n{chunk}"},
    ]
    try:
        raw = await generate_ai_text(messages, temperature=0.0, max_tokens=200)
        parsed = parse_json_payload(raw)
        if isinstance(parsed, dict):
            return bool(parsed.get("relevant", True)), str(parsed.get("reason") or "")
    except Exception as exc:  # noqa: BLE001 — 初筛失败保守放行, 交给抽取阶段处理
        logger.warning("研报相关性初筛解析失败, 降级放行: %s", exc)
    return True, "初筛降级放行"


async def _extract_chunk_candidates(chunk: str) -> list[dict[str, Any]]:
    messages = [
        {"role": "system", "content": _EXTRACT_SYSTEM_PROMPT},
        {"role": "user", "content": f"研报片段:\n{chunk}"},
    ]
    raw = await generate_ai_text(messages, temperature=0.1, max_tokens=2500)
    parsed = parse_json_payload(raw)
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    if isinstance(parsed, dict):
        items = parsed.get("factors")
        if isinstance(items, list):
            return [item for item in items if isinstance(item, dict)]
    return []


async def extract_factors_from_text(
    text: str,
    *,
    source_name: str = "粘贴文本",
    source_type: str = "text",
    page_count: int | None = None,
    asset_type: str = "stock",
    max_factors: int = MAX_EXTRACTED_FACTORS,
) -> ReportExtractionResult:
    """对研报文本执行分块、初筛、结构化抽取、去重与字段可行性检查。"""
    chunks = chunk_report_text(text)
    relevant_count = 0
    raw_items: list[dict[str, Any]] = []
    skip_reasons: list[str] = []

    for chunk in chunks:
        relevant, reason = await _screen_chunk_relevance(chunk)
        if not relevant:
            if reason:
                skip_reasons.append(reason)
            continue
        relevant_count += 1
        try:
            extracted = await _extract_chunk_candidates(chunk)
        except Exception as exc:  # noqa: BLE001 — 单块抽取失败不中断其余分块
            logger.warning("研报分块抽取失败: %s", exc)
            continue
        raw_items.extend(extracted)
        if len(raw_items) >= max_factors * 2:
            break

    if relevant_count == 0:
        return ReportExtractionResult(
            source_type=source_type,
            source_name=source_name,
            page_count=page_count,
            chunks_total=len(chunks),
            chunks_relevant=0,
            candidates=[],
            skipped_reason=skip_reasons[0] if skip_reasons else "未检测到可量化的因子定义或公式",
        )

    candidates: list[ExtractedFactorCandidate] = []
    used_ids: set[str] = set()
    seen_fingerprints: set[tuple[str, str]] = set()
    limit = max(1, min(int(max_factors), MAX_EXTRACTED_FACTORS))

    for item in raw_items:
        name = str(item.get("name") or "").strip()[:32]
        math_formula = str(item.get("math_formula") or "").strip()[:500]
        rationale = str(item.get("economic_rationale") or "").strip()[:500]
        if not name or (not math_formula and not rationale):
            continue
        fp = (re.sub(r"\s+", "", name.lower()), re.sub(r"\s+", "", math_formula.lower()))
        if fp in seen_fingerprints:
            continue
        seen_fingerprints.add(fp)

        direction = str(item.get("direction_hint") or "none").strip().lower()
        if direction not in _VALID_DIRECTIONS:
            direction = "none"

        req_fields_raw = item.get("required_fields")
        req_fields = (
            [str(f).strip() for f in req_fields_raw if str(f).strip()]
            if isinstance(req_fields_raw, list)
            else []
        )
        feasible, norm_fields, missing_fields = check_field_feasibility(
            req_fields, asset_type=asset_type,
        )
        suggested_id = _dedupe_factor_id(str(item.get("suggested_id") or name), used_ids)

        candidates.append(
            ExtractedFactorCandidate(
                name=name,
                suggested_id=suggested_id,
                economic_rationale=rationale,
                math_formula=math_formula,
                direction_hint=direction,
                required_fields=norm_fields,
                feasible=feasible,
                missing_fields=missing_fields,
                source_excerpt=str(item.get("source_excerpt") or "").strip()[:160],
            )
        )
        if len(candidates) >= limit:
            break

    return ReportExtractionResult(
        source_type=source_type,
        source_name=source_name,
        page_count=page_count,
        chunks_total=len(chunks),
        chunks_relevant=relevant_count,
        candidates=candidates,
        skipped_reason=None if candidates else "相关片段中未能解析出结构化因子定义",
    )


async def extract_factors_from_pdf(
    raw_bytes: bytes,
    *,
    filename: str = "report.pdf",
    asset_type: str = "stock",
    max_factors: int = MAX_EXTRACTED_FACTORS,
) -> ReportExtractionResult:
    """解析 PDF 研报字节流并执行因子抽取流水线。"""
    text, page_count = extract_text_from_pdf(raw_bytes, filename=filename)
    return await extract_factors_from_text(
        text,
        source_name=filename,
        source_type="pdf",
        page_count=page_count,
        asset_type=asset_type,
        max_factors=max_factors,
    )
