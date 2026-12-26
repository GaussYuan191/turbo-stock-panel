"""跨会话策略实验账本与 DSR（Deflated Sharpe Ratio）多重检验校正。

将正式回测、稳健优化、Walk-Forward、AI 迭代与防过拟合实验室的试验次数
以只追加 JSONL 记录到 ``data/user_data/research_ledger.jsonl``，结合
``stats_v2`` 的 ``expected_max_sharpe`` 与 ``deflated_sharpe_psr`` 评估
经多重试验惩罚后的夏普显著性。
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from app.backtest import stats_v2

logger = logging.getLogger(__name__)

LEDGER_FILENAME = "research_ledger.jsonl"
_MAX_LINES = 20_000
_KEEP_LINES = 10_000
_PRIOR_VARIANCE_DEFAULT = 0.25
_lock = threading.Lock()


def _ledger_path(data_dir: Path) -> Path:
    return data_dir / "user_data" / LEDGER_FILENAME


def _finite(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _finite_int(val: Any) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = int(val)
    except (TypeError, ValueError):
        return None
    return num


def _make_config_sig(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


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
                    if isinstance(obj, dict):
                        entries.append(obj)
                except ValueError:
                    continue
    except OSError as exc:
        logger.warning("读取实验账本失败: %s", exc)
    return entries


def _write_all_atomic_unlocked(path: Path, entries: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    content = "\n".join(json.dumps(e, ensure_ascii=False, default=str) for e in entries)
    if content:
        content += "\n"
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def record_experiment(
    data_dir: Path,
    *,
    strategy_id: str,
    source: str,
    config_sig: str | None = None,
    config: dict[str, Any] | None = None,
    n_trials_added: int = 1,
    sharpe: float | None = None,
    total_return: float | None = None,
    max_drawdown: float | None = None,
    n_trades: int | None = None,
    n_obs: int | None = None,
    entry_fill: str | None = None,
    exit_fill: str | None = None,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, Any]:
    """追加记录一次策略试验到账本，失败仅记录告警不影响主流程。"""
    sid = str(strategy_id or "").strip()
    if not sid:
        return {}
    sig = config_sig or _make_config_sig(
        config
        if isinstance(config, dict)
        else {
            "strategy_id": sid,
            "source": source,
            "start": start or "",
            "end": end or "",
            "entry_fill": entry_fill or "",
            "exit_fill": exit_fill or "",
        }
    )
    entry: dict[str, Any] = {
        "ts": int(time.time() * 1000),
        "strategy_id": sid,
        "source": str(source or "unknown"),
        "config_sig": str(sig),
        "n_trials_added": max(1, int(n_trials_added or 1)),
        "sharpe": _finite(sharpe),
        "total_return": _finite(total_return),
        "max_drawdown": _finite(max_drawdown),
        "n_trades": _finite_int(n_trades),
        "n_obs": _finite_int(n_obs),
        "entry_fill": entry_fill,
        "exit_fill": exit_fill,
        "start": start,
        "end": end,
    }
    path = _ledger_path(data_dir)
    with _lock:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
            # 软裁剪，避免 JSONL 无限增长
            with path.open("r", encoding="utf-8") as fh:
                lines = fh.readlines()
            if len(lines) > _MAX_LINES:
                tmp = path.with_name(f"{path.name}.tmp")
                tmp.write_text("".join(lines[-_KEEP_LINES:]), encoding="utf-8")
                os.replace(tmp, path)
        except OSError as exc:
            logger.warning("写入实验账本失败 (%s): %s", sid, exc)
    return entry


def compute_dsr_report(
    *,
    sharpe: float | None,
    n_obs: int | None,
    n_trials: int,
    trial_sharpes: Sequence[float | None] = (),
    skewness: float | None = None,
    kurtosis: float | None = None,
    periods_per_year: int = 252,
) -> dict[str, Any]:
    """基于 stats_v2 计算期望最大夏普 (EM) 与 Deflated Sharpe 概率 (DSR)。

    输入 ``sharpe`` 与 ``trial_sharpes`` 为年化夏普，调用 ``stats_v2.deflated_sharpe_psr``
    前按 ``sqrt(periods_per_year)`` 换算为每 bar（日频）夏普量纲，避免 z 值虚高放大。
    """
    sr = _finite(sharpe)
    obs = _finite_int(n_obs)
    trials = max(1, int(n_trials or 1))
    ppy = max(1, int(periods_per_year or 252))
    scale = math.sqrt(float(ppy))

    clean_trial_sharpes = [
        fv
        for v in trial_sharpes
        if (fv := _finite(v)) is not None
    ]
    if len(clean_trial_sharpes) >= 2:
        variance = float(np.var(np.asarray(clean_trial_sharpes, dtype=np.float64), ddof=1))
        variance_source = "empirical"
    elif trials > 1:
        variance = _PRIOR_VARIANCE_DEFAULT
        variance_source = "prior_default"
    else:
        variance = 0.0
        variance_source = "single_trial"

    em = stats_v2.expected_max_sharpe(trials, variance)
    dsr_prob: float | None = None
    if sr is not None and obs is not None and obs >= 5:
        dsr_prob = stats_v2.deflated_sharpe_psr(
            sharpe=sr / scale,
            n_obs=obs,
            skewness=_finite(skewness),
            kurtosis=_finite(kurtosis),
            expected_max_sharpe=em / scale,
        )

    if dsr_prob is None or trials < 2:
        # One recorded configuration provides a PSR, not a selection-risk assessment.
        risk_level = "insufficient"
    elif dsr_prob >= 0.90:
        risk_level = "low"
    elif dsr_prob >= 0.70:
        risk_level = "medium"
    else:
        risk_level = "high"

    return {
        "sharpe": round(sr, 4) if sr is not None else None,
        "n_obs": obs,
        "n_trials": trials,
        "sharpe_variance": round(variance, 4),
        "variance_source": variance_source,
        "expected_max_sharpe": round(em, 4),
        "dsr_probability": round(dsr_prob, 4) if dsr_prob is not None else None,
        "risk_level": risk_level,
    }


def summarize_strategy_ledger(
    data_dir: Path,
    strategy_id: str,
    *,
    current_sharpe: float | None = None,
    n_obs: int | None = None,
    skewness: float | None = None,
    kurtosis: float | None = None,
    extra_trials: int = 0,
) -> dict[str, Any]:
    """汇总单个策略的累计试验次数、不同配置数及 DSR 校正报告。"""
    sid = str(strategy_id or "").strip()
    path = _ledger_path(data_dir)
    with _lock:
        all_entries = _read_all_unlocked(path)
    entries = [e for e in all_entries if e.get("strategy_id") == sid]

    max_trials_by_sig: dict[str, int] = {}
    sharpes_by_sig: dict[str, float] = {}
    latest_entry: dict[str, Any] | None = None
    for e in entries:
        sig = str(e.get("config_sig") or "")
        added = max(1, int(e.get("n_trials_added") or 1))
        if sig:
            max_trials_by_sig[sig] = max(max_trials_by_sig.get(sig, 0), added)
        sr = _finite(e.get("sharpe"))
        # Replaying one configuration does not create new cross-trial observations.
        # A grid's winner is not a sample of every candidate in that grid.
        if sr is not None and sig and added == 1:
            sharpes_by_sig[sig] = sr
        if latest_entry is None or int(e.get("ts") or 0) >= int(latest_entry.get("ts") or 0):
            latest_entry = e

    distinct_configs = len(max_trials_by_sig)
    effective_trials = max(1, sum(max_trials_by_sig.values())) + max(0, int(extra_trials or 0))

    eff_sharpe = _finite(current_sharpe)
    if eff_sharpe is None and latest_entry is not None:
        eff_sharpe = _finite(latest_entry.get("sharpe"))
    eff_obs = _finite_int(n_obs)
    if eff_obs is None and latest_entry is not None:
        eff_obs = _finite_int(latest_entry.get("n_obs"))

    trial_sharpes = list(sharpes_by_sig.values())
    if any(n > 1 for n in max_trials_by_sig.values()):
        # Ledger aggregates do not store the whole distribution; use the documented
        # prior rather than inventing an empirical variance from selected winners.
        trial_sharpes = []

    dsr = compute_dsr_report(
        sharpe=eff_sharpe,
        n_obs=eff_obs,
        n_trials=effective_trials,
        trial_sharpes=trial_sharpes,
        skewness=skewness,
        kurtosis=kurtosis,
    )

    recent = sorted(entries, key=lambda item: int(item.get("ts") or 0), reverse=True)[:15]
    return {
        "strategy_id": sid,
        "total_runs": len(entries),
        "distinct_configs": distinct_configs,
        "effective_trials": effective_trials,
        "latest_ts": int(latest_entry.get("ts")) if latest_entry and latest_entry.get("ts") else None,
        "latest_sharpe": _finite(latest_entry.get("sharpe")) if latest_entry else None,
        "dsr": dsr,
        "recent_entries": recent,
    }


def list_ledger_summaries(data_dir: Path, limit: int = 100) -> list[dict[str, Any]]:
    """按策略聚合实验账本摘要，按最近运行时间倒序返回。"""
    path = _ledger_path(data_dir)
    with _lock:
        all_entries = _read_all_unlocked(path)
    by_sid: dict[str, list[dict[str, Any]]] = {}
    for e in all_entries:
        sid = str(e.get("strategy_id") or "").strip()
        if sid:
            by_sid.setdefault(sid, []).append(e)

    rows: list[dict[str, Any]] = []
    for sid, entries in by_sid.items():
        max_trials_by_sig: dict[str, int] = {}
        latest_entry: dict[str, Any] | None = None
        for e in entries:
            sig = str(e.get("config_sig") or "")
            added = max(1, int(e.get("n_trials_added") or 1))
            if sig:
                max_trials_by_sig[sig] = max(max_trials_by_sig.get(sig, 0), added)
            if latest_entry is None or int(e.get("ts") or 0) >= int(latest_entry.get("ts") or 0):
                latest_entry = e
        rows.append({
            "strategy_id": sid,
            "total_runs": len(entries),
            "distinct_configs": len(max_trials_by_sig),
            "effective_trials": max(1, sum(max_trials_by_sig.values())),
            "latest_ts": int(latest_entry.get("ts")) if latest_entry and latest_entry.get("ts") else None,
            "latest_sharpe": _finite(latest_entry.get("sharpe")) if latest_entry else None,
            "latest_source": latest_entry.get("source") if latest_entry else None,
        })
    rows.sort(key=lambda r: int(r.get("latest_ts") or 0), reverse=True)
    return rows[: max(1, int(limit))]


def clear_strategy_ledger(data_dir: Path, strategy_id: str | None = None) -> int:
    """清理指定策略（或全部）实验账本记录，返回删除条数。"""
    path = _ledger_path(data_dir)
    with _lock:
        if not path.is_file():
            return 0
        entries = _read_all_unlocked(path)
        if strategy_id is None:
            deleted = len(entries)
            path.unlink(missing_ok=True)
            return deleted
        sid = str(strategy_id).strip()
        kept = [e for e in entries if e.get("strategy_id") != sid]
        deleted = len(entries) - len(kept)
        if deleted > 0:
            _write_all_atomic_unlocked(path, kept)
        return deleted
