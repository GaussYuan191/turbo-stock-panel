"""Persistent JSON store for K-line strategy blind-box training sessions."""
from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

DataSourceMode = Literal["real", "simulated"]


class IndicatorConfig(BaseModel):
    ma: bool = True
    boll: bool = False
    vol: bool = True
    macd: bool = True


class TrainingRoundRecord(BaseModel):
    round_num: int = Field(ge=1)
    data_source: DataSourceMode
    scenario_key: str = Field(min_length=1, max_length=200)
    blind_box_label: str = Field(min_length=1, max_length=80)
    reveal_title: str = Field(min_length=1, max_length=200)
    reveal_desc: str = Field(default="", max_length=500)
    symbol: str | None = Field(default=None, max_length=32)
    stock_name: str | None = Field(default=None, max_length=80)
    start_date: str | None = Field(default=None, max_length=32)
    end_date: str | None = Field(default=None, max_length=32)
    start_equity: float = Field(gt=0)
    end_equity: float = Field(ge=0)
    strat_ret: float
    bench_ret: float
    win_rate: int = Field(ge=0, le=100)
    trade_count: int = Field(ge=0)
    max_dd: float = Field(ge=0)
    completed_at: str = Field(min_length=1, max_length=64)


class TrainingSessionRecord(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    created_at: str = Field(min_length=1, max_length=32)
    planned_rounds: int = Field(ge=1, le=20)
    initial_cash: float = Field(ge=10_000)
    data_source: DataSourceMode = "real"
    default_normalize: bool = True
    default_indicators: IndicatorConfig = Field(default_factory=IndicatorConfig)
    rounds: list[TrainingRoundRecord] = Field(default_factory=list)


class CreateSessionRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    planned_rounds: int = Field(default=3, ge=1, le=20)
    initial_cash: float = Field(default=100_000, ge=10_000, le=100_000_000)
    data_source: DataSourceMode = "real"
    default_normalize: bool = True
    default_indicators: IndicatorConfig = Field(default_factory=IndicatorConfig)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("请先输入策略训练标题")
        return cleaned

    @field_validator("description")
    @classmethod
    def _clean_desc(cls, value: str) -> str:
        return value.strip()


class CreateRoundRequest(BaseModel):
    round_num: int = Field(ge=1)
    data_source: DataSourceMode
    scenario_key: str = Field(min_length=1, max_length=200)
    blind_box_label: str = Field(min_length=1, max_length=80)
    reveal_title: str = Field(min_length=1, max_length=200)
    reveal_desc: str = Field(default="", max_length=500)
    symbol: str | None = Field(default=None, max_length=32)
    stock_name: str | None = Field(default=None, max_length=80)
    start_date: str | None = Field(default=None, max_length=32)
    end_date: str | None = Field(default=None, max_length=32)
    start_equity: float = Field(gt=0)
    end_equity: float = Field(ge=0)
    strat_ret: float
    bench_ret: float
    win_rate: int = Field(ge=0, le=100)
    trade_count: int = Field(ge=0)
    max_dd: float = Field(ge=0)


class BlindBoxRequest(BaseModel):
    data_source: DataSourceMode = "real"
    exclude_keys: list[str] = Field(default_factory=list, max_length=200)
    scenario_idx: int | None = Field(default=None, ge=0, le=50)


class BlindBoxBar(BaseModel):
    open: float
    high: float
    low: float
    close: float
    volume: float


class BlindBoxReveal(BaseModel):
    title: str
    desc: str
    symbol: str | None = None
    stock_name: str | None = None
    start_date: str | None = None
    end_date: str | None = None


class BlindBoxPayload(BaseModel):
    data_source: DataSourceMode
    scenario_key: str
    blind_box_label: str
    warmup_end: int
    bars: list[BlindBoxBar]
    reveal: BlindBoxReveal


class TrainingStatusResponse(BaseModel):
    real_stock_count: int
    min_bars_required: int
    simulated_count: int


class KlineTrainingStore:
    """Thread-safe JSON persistence for K-line training sessions under data/user_data."""

    def __init__(self, data_dir: Path) -> None:
        self._path = Path(data_dir) / "user_data" / "kline_training.json"
        self._lock = threading.Lock()

    def _read_all_unlocked(self) -> list[TrainingSessionRecord]:
        if not self._path.exists():
            return []
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(raw, list):
            return []
        records: list[TrainingSessionRecord] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            try:
                records.append(TrainingSessionRecord.model_validate(item))
            except ValidationError:
                continue
        return records

    def _write_all_unlocked(self, records: list[TrainingSessionRecord]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._path.with_name(f".{self._path.name}.{uuid.uuid4().hex}.tmp")
        payload = [record.model_dump(mode="json") for record in records]
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp_path, self._path)

    def list_sessions(self) -> list[TrainingSessionRecord]:
        with self._lock:
            return self._read_all_unlocked()

    def get_session(self, session_id: str) -> TrainingSessionRecord | None:
        with self._lock:
            for item in self._read_all_unlocked():
                if item.id == session_id:
                    return item
            return None

    def create_session(self, req: CreateSessionRequest) -> TrainingSessionRecord:
        now = datetime.now()
        record = TrainingSessionRecord(
            id=f"kt-{now.strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}",
            title=req.title,
            description=req.description or "自定义技术指标模拟交易策略验证。",
            created_at=now.strftime("%Y-%m-%d"),
            planned_rounds=req.planned_rounds,
            initial_cash=req.initial_cash,
            data_source=req.data_source,
            default_normalize=req.default_normalize,
            default_indicators=req.default_indicators,
            rounds=[],
        )
        with self._lock:
            records = self._read_all_unlocked()
            records.insert(0, record)
            self._write_all_unlocked(records)
        return record

    def delete_session(self, session_id: str) -> bool:
        with self._lock:
            records = self._read_all_unlocked()
            remaining = [item for item in records if item.id != session_id]
            if len(remaining) == len(records):
                return False
            self._write_all_unlocked(remaining)
            return True

    def append_round(
        self,
        session_id: str,
        req: CreateRoundRequest,
    ) -> TrainingSessionRecord | None:
        round_record = TrainingRoundRecord(
            **req.model_dump(),
            completed_at=datetime.now().isoformat(timespec="seconds"),
        )
        with self._lock:
            records = self._read_all_unlocked()
            updated: TrainingSessionRecord | None = None
            for idx, sess in enumerate(records):
                if sess.id != session_id:
                    continue
                new_rounds = [*sess.rounds, round_record]
                updated = sess.model_copy(update={"rounds": new_rounds})
                records[idx] = updated
                break
            if updated is None:
                return None
            self._write_all_unlocked(records)
            return updated
