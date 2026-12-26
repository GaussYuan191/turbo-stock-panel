"""Holdout Vault（锁定盲测仓）单元测试。"""
from __future__ import annotations

from datetime import date

import pytest

from app.backtest.holdout_vault import (
    check_holdout_overlap,
    clamp_end_for_holdout,
    get_vault_status,
    record_holdout_evaluation,
    update_vault_config,
)


def test_default_disabled_and_no_clamp(tmp_path):
    status = get_vault_status(tmp_path, reference_date=date(2026, 6, 1))
    assert status["enabled"] is False
    assert status["cutoff_date"] is None
    res = clamp_end_for_holdout(
        tmp_path,
        date(2026, 5, 30),
        source="robust_optimize",
        reference_date=date(2026, 6, 1),
    )
    assert res["clamped"] is False
    assert res["effective_end"] == date(2026, 5, 30)


def test_rolling_lock_clamps_and_audits(tmp_path):
    ref = date(2026, 12, 26)
    status = update_vault_config(
        tmp_path,
        enabled=True,
        mode="rolling_days",
        holdout_days=180,
        note="锁定最近半年",
        reference_date=ref,
    )
    assert status["enabled"] is True
    assert status["cutoff_date"] == "2026-06-29"
    assert status["unlock_count"] == 0

    clamped = clamp_end_for_holdout(
        tmp_path,
        date(2026, 12, 1),
        source="walkforward",
        strategy_id="demo",
        reference_date=ref,
    )
    assert clamped["clamped"] is True
    assert clamped["unlocked"] is False
    assert clamped["effective_end"] == date(2026, 6, 29)

    overlap = check_holdout_overlap(tmp_path, date(2026, 12, 1), reference_date=ref)
    assert overlap["overlaps"] is True
    assert overlap["clamp_count"] == 1

    unlocked = clamp_end_for_holdout(
        tmp_path,
        date(2026, 12, 1),
        source="walkforward",
        strategy_id="demo",
        reference_date=ref,
        allow_holdout=True,
        unlock_reason="终极验收",
    )
    assert unlocked["unlocked"] is True
    assert unlocked["clamped"] is False
    assert unlocked["unlock_count"] == 1


def test_fixed_date_and_relaxing_increments_unlock(tmp_path):
    update_vault_config(
        tmp_path,
        enabled=True,
        mode="fixed_date",
        holdout_start="2026-07-01",
    )
    # 放宽盲测起始日（缩短盲测期）必须记录 unlock
    st = update_vault_config(
        tmp_path,
        enabled=True,
        mode="fixed_date",
        holdout_start="2026-09-01",
        reason="季报更新后放宽",
    )
    assert st["unlock_count"] == 1
    assert st["cutoff_date"] == "2026-08-31"

    # 关闭锁定必须再记录 unlock
    st2 = update_vault_config(tmp_path, enabled=False, mode="fixed_date", holdout_start="2026-09-01")
    assert st2["unlock_count"] == 2

    # 登记盲测验收
    st3 = record_holdout_evaluation(tmp_path, strategy_id="quant_watch_resonance", note="首轮验收")
    assert st3["evaluation_count"] == 1


def test_invalid_config_raises(tmp_path):
    with pytest.raises(ValueError, match="fixed_date"):
        update_vault_config(tmp_path, enabled=True, mode="fixed_date", holdout_start=None)
    with pytest.raises(ValueError, match="holdout_days"):
        update_vault_config(tmp_path, enabled=True, mode="rolling_days", holdout_days=5)


@pytest.mark.parametrize("content", ["{", "[]", "{}", '{"enabled": "false"}',
    '{"enabled": true, "mode": "fixed_date", "holdout_start": "invalid"}',
    '{"enabled": true, "mode": "not-a-mode"}', '{"enabled": true, "holdout_days": -9}'])
def test_corrupt_existing_vault_blocks_research_without_overwrite(tmp_path, content):
    p = tmp_path / "user_data" / "holdout_vault.json"
    p.parent.mkdir()
    p.write_text(content)
    with pytest.raises(ValueError, match="Holdout Vault"):
        clamp_end_for_holdout(tmp_path, date(2026, 12, 1), source="optimizer")
    assert p.read_text() == content
