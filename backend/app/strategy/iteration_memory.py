"""AI 策略迭代进化记忆 (RD-Agent Co-STEER 负知识与 HypothesisFeedback 轻量迁移).

完全离线, 零新依赖, 落盘 ``data/user_data/ai_iteration_memory.jsonl``。
- 线程锁 + ``.tmp`` 原子写 (``os.replace``), 上限 2000 条, 超限裁剪保留最新 1500 条。
- 检索算法: 词元 Jaccard + 因子名交集 + 执行后端/资产类型匹配。
- 严格防泄漏红线: ``holdout_verdict`` 仅作定性标签记录; 注入 Prompt 前剥离所有
  日期与盲测相关数值, ``overfit_flag`` / ``holdout_verdict == "overfit"`` 强制投影为
  纯定性警示。
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MEMORY_FILENAME = "ai_iteration_memory.jsonl"
MAX_ENTRIES = 2000
KEEP_ENTRIES = 1500
DEFAULT_MAX_CHARS = 600

VALID_OUTCOMES = frozenset({"improved", "regressed", "invalid", "zero_trades", "overfit_flag"})
NEGATIVE_OUTCOMES = frozenset({"regressed", "invalid", "zero_trades", "overfit_flag"})
VALID_HOLDOUT_VERDICTS = frozenset({"passed", "warning", "overfit", "error"})

_lock = threading.Lock()

_ASCII_TOKEN_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{1,31}")
_CJK_SEQ_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_FACTOR_COL_RE = re.compile(r"""(?:pl|ctx)\.col\(\s*['"]([a-zA-Z0-9_]+)['"]\s*\)""")
_SIGNAL_REF_RE = re.compile(r"""['"](signal_[a-zA-Z0-9_]+|csg_[a-zA-Z0-9_]+)['"]""")
_DATE_RE = re.compile(r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b")
_HOLDOUT_CLAUSE_RE = re.compile(
    r"(?:盲测|holdout|样本外|验证期)[^，。；;\n]*(?:\d+(?:\.\d+)?%?)[^，。；;\n]*",
    re.IGNORECASE,
)

_STOP_WORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "return", "def", "pl", "col",
    "dict", "str", "int", "float", "bool", "none", "true", "false", "params", "meta",
    "df", "ctx", "if", "else", "not", "import", "polars", "as", "id", "name", "type",
})

_SAFE_OVERFIT_LESSON = "历史警示：叠加过多过滤条件或过度收紧阈值曾触发过拟合，请控制参数自由度。"


def _memory_path(data_dir: Path) -> Path:
    return Path(data_dir) / "user_data" / MEMORY_FILENAME


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def extract_tokens(text: str) -> set[str]:
    """离线轻量词元提取 (英文标识符 + 中文 2-gram)。"""
    raw = (text or "").strip()
    if not raw:
        return set()
    tokens: set[str] = set()
    for match in _ASCII_TOKEN_RE.findall(raw.lower()):
        if match not in _STOP_WORDS:
            tokens.add(match)
    for seq in _CJK_SEQ_RE.findall(raw):
        if len(seq) <= 3:
            tokens.add(seq)
        else:
            for i in range(len(seq) - 1):
                tokens.add(seq[i : i + 2])
    return tokens


def extract_factor_refs(code: str) -> list[str]:
    """从策略代码中提取引用的列/因子/信号标识符 (排序去重)。"""
    raw = code or ""
    refs: set[str] = set()
    for m in _FACTOR_COL_RE.findall(raw):
        refs.add(m)
    for m in _SIGNAL_REF_RE.findall(raw):
        refs.add(m)
    return sorted(refs)[:40]


def _read_all_unlocked(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    entries: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict) and obj.get("entry_id"):
                        entries.append(obj)
                except ValueError:
                    continue
    except OSError as exc:
        logger.warning("读取 AI 迭代记忆失败: %s", exc)
    return entries


def _write_all_atomic_unlocked(path: Path, entries: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    content = "\n".join(json.dumps(e, ensure_ascii=False, default=str) for e in entries)
    if content:
        content += "\n"
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def _normalize_entry(raw: dict[str, Any]) -> dict[str, Any]:
    outcome = str(raw.get("outcome") or "regressed").strip().lower()
    if outcome not in VALID_OUTCOMES:
        outcome = "regressed"
    holdout_verdict = raw.get("holdout_verdict")
    if holdout_verdict is not None:
        hv = str(holdout_verdict).strip().lower()
        holdout_verdict = hv if hv in VALID_HOLDOUT_VERDICTS else None

    prompt_tags_raw = raw.get("prompt_tags")
    if isinstance(prompt_tags_raw, (list, tuple, set)):
        prompt_tags = sorted({str(t).strip() for t in prompt_tags_raw if str(t).strip()})[:30]
    else:
        prompt_tags = sorted(extract_tokens(str(raw.get("hypothesis") or "")))[:20]

    factor_refs_raw = raw.get("factor_refs")
    if isinstance(factor_refs_raw, (list, tuple, set)):
        factor_refs = sorted({str(f).strip() for f in factor_refs_raw if str(f).strip()})[:40]
    else:
        factor_refs = []

    train_delta = raw.get("train_delta")
    if not isinstance(train_delta, dict):
        train_delta = {}

    return {
        "entry_id": str(raw.get("entry_id") or f"mem_{uuid.uuid4().hex[:12]}"),
        "created_at": str(raw.get("created_at") or _now_iso()),
        "strategy_id": str(raw.get("strategy_id") or ""),
        "asset_type": str(raw.get("asset_type") or "stock"),
        "execution_backend": str(raw.get("execution_backend") or "polars_expr"),
        "prompt_tags": prompt_tags,
        "factor_refs": factor_refs,
        "hypothesis": str(raw.get("hypothesis") or "").strip()[:200],
        "change_summary": str(raw.get("change_summary") or "").strip()[:200],
        "outcome": outcome,
        "train_delta": train_delta,
        "holdout_verdict": holdout_verdict,
        "lesson": str(raw.get("lesson") or "").strip()[:240],
    }


def append_entry(data_dir: Path, entry: dict[str, Any]) -> dict[str, Any]:
    """原子追加一条迭代记忆; 超出 MAX_ENTRIES 自动裁剪保留最新 KEEP_ENTRIES 条。"""
    record = _normalize_entry(entry)
    path = _memory_path(data_dir)
    with _lock:
        entries = _read_all_unlocked(path)
        entries.append(record)
        if len(entries) > MAX_ENTRIES:
            entries = entries[-KEEP_ENTRIES:]
        try:
            _write_all_atomic_unlocked(path, entries)
        except OSError as exc:
            logger.warning("写入 AI 迭代记忆失败 (%s): %s", record["entry_id"], exc)
    return record


def list_entries(
    data_dir: Path,
    *,
    limit: int = 50,
    outcome: str | None = None,
    asset_type: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """倒序返回最新记忆条目及筛选后总数。"""
    path = _memory_path(data_dir)
    with _lock:
        entries = _read_all_unlocked(path)
    filtered = [
        e for e in reversed(entries)
        if (not outcome or e.get("outcome") == outcome)
        and (not asset_type or e.get("asset_type") == asset_type)
    ]
    total = len(filtered)
    eff_limit = max(1, min(int(limit), 500))
    return filtered[:eff_limit], total


def delete_entry(data_dir: Path, entry_id: str) -> bool:
    """按 entry_id 删除一条记忆 (原子重写); 未找到返回 False。"""
    target = (entry_id or "").strip()
    if not target:
        return False
    path = _memory_path(data_dir)
    with _lock:
        entries = _read_all_unlocked(path)
        kept = [e for e in entries if str(e.get("entry_id")) != target]
        if len(kept) == len(entries):
            return False
        _write_all_atomic_unlocked(path, kept)
    return True


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = len(a | b)
    return len(a & b) / union if union else 0.0


def sanitize_lesson_for_prompt(entry: dict[str, Any]) -> str:
    """防泄漏投影: 严禁把盲测日期或盲测数值注入 Prompt。"""
    outcome = str(entry.get("outcome") or "")
    holdout_verdict = str(entry.get("holdout_verdict") or "")
    if outcome == "overfit_flag" or holdout_verdict == "overfit":
        return _SAFE_OVERFIT_LESSON

    raw = str(entry.get("lesson") or entry.get("change_summary") or "").strip()
    if not raw:
        return ""
    # 剥离可能包含的盲测日期与数值子句
    cleaned = _DATE_RE.sub("", raw)
    cleaned = _HOLDOUT_CLAUSE_RE.sub("历史样本外警示", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ，。；;:")
    return cleaned[:140]


def retrieve_lessons(
    data_dir: Path,
    *,
    prompt: str,
    code: str = "",
    asset_type: str = "stock",
    execution_backend: str = "polars_expr",
    max_negative: int = 3,
    max_positive: int = 2,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> dict[str, Any]:
    """离线检索最相关的 Top-N 负知识与正知识, 并投影为受限长度的 Prompt 块。"""
    path = _memory_path(data_dir)
    with _lock:
        entries = _read_all_unlocked(path)
    if not entries:
        return {
            "hits": [],
            "negative": [],
            "positive": [],
            "prompt_block": "",
        }

    q_tokens = extract_tokens(prompt) | extract_tokens(code[:800])
    q_factors = set(extract_factor_refs(code))

    scored: list[tuple[float, int, dict[str, Any]]] = []
    for idx, entry in enumerate(entries):
        e_tokens = set(entry.get("prompt_tags") or []) | extract_tokens(
            f"{entry.get('hypothesis', '')} {entry.get('change_summary', '')} {entry.get('lesson', '')}"
        )
        e_factors = set(entry.get("factor_refs") or [])
        score = (
            0.5 * _jaccard(q_tokens, e_tokens)
            + 0.3 * _jaccard(q_factors, e_factors)
            + (0.15 if entry.get("execution_backend") == execution_backend else 0.0)
            + (0.10 if entry.get("asset_type") == asset_type else 0.0)
        )
        scored.append((score, idx, entry))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)

    negative: list[dict[str, Any]] = []
    positive: list[dict[str, Any]] = []
    for score, _idx, entry in scored:
        outcome = str(entry.get("outcome") or "")
        safe_text = sanitize_lesson_for_prompt(entry)
        if not safe_text:
            continue
        projected = {
            "entry_id": entry.get("entry_id"),
            "outcome": outcome,
            "lesson": safe_text,
            "holdout_verdict": entry.get("holdout_verdict"),
            "score": round(score, 4),
        }
        if outcome in NEGATIVE_OUTCOMES:
            if len(negative) < max(0, int(max_negative)):
                negative.append(projected)
        elif outcome == "improved" and len(positive) < max(0, int(max_positive)):
            positive.append(projected)
        if len(negative) >= max_negative and len(positive) >= max_positive:
            break

    lines: list[str] = []
    if negative:
        lines.append("历史避坑教训 (负知识, 切勿重复):")
        for item in negative:
            lines.append(f"- [{item['outcome']}] {item['lesson']}")
    if positive:
        lines.append("历史有效经验 (正知识, 可参考):")
        for item in positive:
            lines.append(f"- [improved] {item['lesson']}")

    block = "\n".join(lines).strip()
    if len(block) > max_chars:
        block = block[: max(0, max_chars - 1)].rstrip() + "…"

    hits = negative + positive
    return {
        "hits": hits,
        "negative": negative,
        "positive": positive,
        "prompt_block": block,
    }
