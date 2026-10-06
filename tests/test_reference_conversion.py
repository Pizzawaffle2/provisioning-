"""
The real MiSOC workbook: conversion from the reference layout, and the
committed canonical matrix. These read files under config/ and make no
network calls.
"""

from pathlib import Path

import pytest

from app.models.user_request import UserRequest
from app.models.provisioning_task import Lifecycle
from app.services.matrix_loader import load_matrix
from app.services.planner import ProvisioningPlanner
from scripts.convert_reference_matrix import convert

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "config" / "reference" / "MatrixMisoc_Tools_Normalized.xlsx"
CANONICAL = ROOT / "config" / "misoc_lifecycle_matrix.xlsx"


@pytest.fixture(scope="module")
def converted(tmp_path_factory):
    out = tmp_path_factory.mktemp("conv") / "matrix.xlsx"
    convert(REFERENCE, out)
    return load_matrix(out)


def test_conversion_keeps_every_task(converted):
    assert converted.issues == []
    assert len(converted.for_lifecycle(Lifecycle.ONBOARD)) == 32
    assert len(converted.for_lifecycle(Lifecycle.OFFBOARD)) == 32
    for lifecycle in Lifecycle:
        rows = converted.for_lifecycle(lifecycle)
        assert [d.sequence for d in rows] == list(range(1, 33))


def test_conversion_infers_nothing(converted):
    by_id = {d.task_id: d for d in converted.definitions}
    # "Tool list" is not a routing decision.
    assert by_id["ONB-001"].assignment_type is None
    assert "assignment_type" in by_id["ONB-001"].unresolved_fields
    # Onboard and offboard ADM routing stay different.
    assert by_id["ONB-002"].support_group == "CID Azure Administrators"
    assert by_id["OFF-002"].assignee_name == "Moniqua Rearick"
    # Logins are not in the reference, so none are invented.
    assert all(d.assignee_login is None for d in converted.definitions)
    assert all(d.applicability is None for d in converted.definitions)


def test_conversion_carries_all_review_items(converted):
    assert len(converted.review_items) == 20
    assert all(i.status == "Open" for i in converted.review_items)
    targets = {i.target_label for i in converted.general_review_items}
    assert targets == {"TOOL-001", "TOOL-013", "workbook"}


def test_name_placeholder_becomes_template(converted):
    by_id = {d.task_id: d for d in converted.definitions}
    assert "{full_name} ({username})" in by_id["ONB-031"].notes


def test_committed_matrix_loads_cleanly():
    data = load_matrix(CANONICAL)
    assert data.issues == []
    assert data.has_review_sheet
    plan = ProvisioningPlanner(data).plan(UserRequest(
        "Jane", "Doe", "doej", "doej@michigan.gov", "John Smith", "onboard",
    ))
    # Plans against the real matrix must not crash; validity depends on
    # the matrix owners closing Review items and supplying logins.
    assert plan.task_count > 0
