"""File store behaviour that the web tests do not reach directly."""

import pytest

from app.models.execution import ProvisioningExecutionResult, TaskExecutionResult
from app.services.execution_store import ExecutionStore


def record(execution_id, started_at, crq=None):
    return ProvisioningExecutionResult(
        execution_id=execution_id,
        plan_id="p" * 32,
        plan_fingerprint="f",
        user_full_name="Jane Doe",
        lifecycle="onboard",
        crq_number=crq,
        started_at=started_at,
        finished_at=started_at,
        tasks=[TaskExecutionResult(1, "alpha_tool", "Task")],
    )


def test_list_recent_orders_by_start_time_and_respects_limit(tmp_path):
    store = ExecutionStore(tmp_path / "ex")
    assert store.list_recent() == []
    store.save(record("a" * 32, "2026-10-01T10:00:00+00:00", "CRQ1"))
    store.save(record("b" * 32, "2026-10-03T10:00:00+00:00", "CRQ3"))
    store.save(record("c" * 32, "2026-10-02T10:00:00+00:00", "CRQ2"))

    assert [r.crq_number for r in store.list_recent()] == ["CRQ3", "CRQ2", "CRQ1"]
    assert len(store.list_recent(limit=2)) == 2
    assert store.list_recent(limit=0) == []


def test_invalid_identifiers_are_rejected(tmp_path):
    store = ExecutionStore(tmp_path)
    with pytest.raises(ValueError):
        store.claim("../etc/passwd", "a" * 32)
    with pytest.raises(ValueError):
        store.get_execution_for_token("short")
    assert store.get("not-hex") is None


def test_claim_is_first_writer_wins_and_release_frees(tmp_path):
    store = ExecutionStore(tmp_path)
    token = "1" * 32
    assert store.claim(token, "a" * 32) is None
    assert store.claim(token, "b" * 32) == "a" * 32
    assert store.get_execution_for_token(token) == "a" * 32
    store.release(token)
    assert store.get_execution_for_token(token) is None
    assert store.claim(token, "c" * 32) is None
