"""AI 大盘复盘报告持久化存储。

与 stock_reports.py(个股分析报告)/ ai_reports.py(财务分析报告)完全独立 ——
单独的文件、字段、上限,互不影响。存储机制委托给共享的 JsonReportStore
(原子写 + 实例锁), 本模块只固化 大盘复盘报告 的文件名 / 上限 / id 前缀
(复盘无 symbol, id 不带 symbol 后缀), 对外保持原有函数签名不变。

存储位置: data/user_data/ai_market_recaps.json (数组,按 created_at 降序)
保留最近 MAX_REPORTS 条 (5 时段 × 30 个交易日); 超出自动裁剪最旧的。

每条报告结构:
{
  "id": "mkr_xxx",            # 唯一 id(market-recap-report)
  "as_of": "2026-06-27",      # 复盘日期
  "slot": "post_close",       # 复盘时段 (pre_open/morning/midday/late_session/post_close)
  "focus": "",                # 用户追加的关心点(可为空)
  "content": "# ...markdown", # 报告正文
  "summary": "三大指数齐涨...",  # 一句话摘要
  "emotion_score": 68,        # 情绪分(0-100, 复盘生成时的市场情绪雷达均分)
  "emotion_label": "偏暖",     # 情绪标签(强势/偏暖/震荡/偏冷/冰点)
  "created_at": "2026-06-27T15:35:00"
}
"""
from __future__ import annotations

from app.services.json_report_store import JsonReportStore

# 一日最多 5 段复盘, 150 条可完整覆盖约 30 个交易日
MAX_REPORTS = 150

_VALID_SLOTS = frozenset({"pre_open", "morning", "midday", "late_session", "post_close"})

_store = JsonReportStore(
    "ai_market_recaps.json", MAX_REPORTS, id_prefix="mkr", id_with_symbol=False,
)


def _normalize_slot_field(rep: dict) -> dict:
    slot = rep.get("slot")
    if slot in _VALID_SLOTS:
        return rep
    return {**rep, "slot": "post_close"}


def list_reports() -> list[dict]:
    """返回全部报告(按 created_at 降序, 存量缺 slot 记录自动归口为 post_close)。"""
    return [_normalize_slot_field(r) for r in _store.list_reports()]


def save_report(report: dict) -> dict:
    """新增一条报告并持久化。返回保存后的报告(含 id / created_at)。"""
    payload = dict(report)
    if payload.get("slot") not in _VALID_SLOTS:
        payload["slot"] = "post_close"
    from uuid import uuid4

    from app.services.recap_verification import capture

    with _store._lock:
        reports = _store.list_reports()
        for old in reports:
            if all(old.get(k) == payload.get(k) for k in ("as_of", "slot", "content", "focus")):
                return _normalize_slot_field(old)
        payload["id"] = "mkr_" + uuid4().hex
        payload["created_at"] = _store._now_iso()
        payload["forecasts"] = capture(payload)
        from app.config import settings
        from app.services.regime_builder import load_regime_history
        history = load_regime_history(settings.data_dir)
        if {"date", "phase"} <= set(history.columns):
            prior = [(str(day), phase) for day, phase in history.select("date", "phase").iter_rows()
                     if str(day) < str(payload.get("as_of"))]
            if prior:
                day, phase = max(prior, key=lambda pair: pair[0])
                for call in payload["forecasts"]:
                    call.update(phase=phase, phase_date=day)
        _store._save_all([payload, *reports])
    return payload


def verify_reports(repo):
    from app.services.recap_verification import verify
    return verify(_store, repo)


def delete_report(report_id: str) -> bool:
    """删除指定报告。返回是否删除成功。"""
    return _store.delete_report(report_id)
