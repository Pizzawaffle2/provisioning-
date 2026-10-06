"""
Shared test helpers.

Every workbook used in tests is SYNTHETIC. Resource keys such as
"alpha_tool" are placeholders and say nothing about real MiSOC
lifecycle rows.
"""

import json
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import pytest
from openpyxl import Workbook

from app.models.user_request import UserRequest

FIXTURES = Path(__file__).parent / "fixtures"

DTMB = "Dept of Technology Management and Budget"

TASK_HEADER = [
    "Resource Key", "Resource", "Lifecycle", "Task", "Notes", "Sequence",
    "Assignment Type", "Assignee Name", "Assignee Login",
    "Support Company", "Support Organization", "Support Group",
    "Tool Owner", "Applicability", "Source Reference", "Enabled",
]


def task_row(
    key: str,
    lifecycle: str = "Onboard",
    task: Optional[str] = None,
    notes: str = "",
    sequence=None,
    assignment: str = "Queue",
    assignee_name: str = "",
    assignee_login: str = "",
    company: str = DTMB,
    org: str = "CIP",
    group: str = "MCS Security Operations",
    owner: str = "",
    applicability: str = "",
    source: str = "",
    enabled: str = "",
    name: Optional[str] = None,
) -> List:
    return [
        key,
        name if name is not None else key.replace("_", " ").title(),
        lifecycle,
        task if task is not None else f"{lifecycle} {key}",
        notes,
        sequence,
        assignment,
        assignee_name,
        assignee_login,
        company,
        org,
        group,
        owner,
        applicability,
        source,
        enabled,
    ]


def write_workbook(
    path: Path,
    task_rows: Sequence[Sequence],
    header: Sequence[str] = TASK_HEADER,
    task_sheet: str = "Lifecycle",
    review_rows: Optional[Sequence[Sequence]] = None,
    review_header: Sequence[str] = (
        "Resource Key", "Lifecycle", "Field", "Issue", "Status",
    ),
    tools_rows: Optional[Sequence[Sequence]] = None,
    tools_header: Sequence[str] = ("Resource Key", "Tool", "Owner", "Notes"),
) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = task_sheet
    sheet.append(list(header))
    for row in task_rows:
        sheet.append(list(row))

    if review_rows is not None:
        review = workbook.create_sheet("Review")
        review.append(list(review_header))
        for row in review_rows:
            review.append(list(row))

    if tools_rows is not None:
        tools = workbook.create_sheet("Tools")
        tools.append(list(tools_header))
        for row in tools_rows:
            tools.append(list(row))

    workbook.save(path)
    return path


def standard_rows() -> List[List]:
    """A small, valid synthetic matrix."""

    return [
        task_row("alpha_tool", "Onboard", "Create account for {full_name}",
                 sequence=1, owner="Owner A", source="Ref A"),
        task_row("bravo_tool", "Onboard", "Grant bravo access", sequence=2),
        task_row("charlie_tool", "Onboard", "Enroll in charlie", sequence=3,
                 group="Other Group", org="Other Org"),
        task_row("alpha_tool", "Offboard", "Disable alpha account",
                 sequence=1, group="Offboard Group"),
        task_row("bravo_tool", "Offboard", "Revoke bravo access",
                 sequence=2),
    ]


@pytest.fixture
def standard_matrix_path(tmp_path) -> Path:
    return write_workbook(
        tmp_path / "matrix.xlsx",
        standard_rows(),
        review_rows=[],
        tools_rows=[["alpha_tool", "Alpha Tool", "Owner A", ""]],
    )


@pytest.fixture
def user_request() -> UserRequest:
    return UserRequest(
        first_name="Jane",
        last_name="Doe",
        username="doej",
        email="doej@michigan.gov",
        manager_name="John Smith",
        request_type="onboard",
    )


def load_fixture(name: str) -> Dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))
