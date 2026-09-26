import pytest
from openpyxl import Workbook

from app.models.provisioning_task import AssignmentType, Lifecycle
from app.services.matrix_loader import (
    MatrixNotFoundError,
    MatrixSchemaError,
    load_matrix,
    load_task_definitions,
)
from tests.conftest import TASK_HEADER, standard_rows, task_row, write_workbook


def test_loads_definitions_in_workbook_order(standard_matrix_path):
    data = load_matrix(standard_matrix_path)

    assert [d.resource_key for d in data.definitions] == [
        "alpha_tool", "bravo_tool", "charlie_tool", "alpha_tool", "bravo_tool",
    ]
    first = data.definitions[0]
    assert first.lifecycle is Lifecycle.ONBOARD
    assert first.task_name == "Create account for {full_name}"
    assert first.assignment_type is AssignmentType.QUEUE
    assert first.support_group == "MCS Security Operations"
    assert first.tool_owner == "Owner A"
    assert first.source_reference == "Ref A"
    assert first.sequence == 1
    assert first.enabled is True
    assert first.source_sheet == "Lifecycle"
    assert first.source_row == 2
    assert data.issues == []
    assert data.has_review_sheet


def test_onboard_and_offboard_rows_are_independent(standard_matrix_path):
    data = load_matrix(standard_matrix_path)
    onboard = {d.resource_key: d for d in data.for_lifecycle(Lifecycle.ONBOARD)}
    offboard = {d.resource_key: d for d in data.for_lifecycle(Lifecycle.OFFBOARD)}
    assert "charlie_tool" in onboard and "charlie_tool" not in offboard
    assert onboard["alpha_tool"].support_group == "MCS Security Operations"
    assert offboard["alpha_tool"].support_group == "Offboard Group"


def test_missing_workbook(tmp_path):
    with pytest.raises(MatrixNotFoundError):
        load_matrix(tmp_path / "nope.xlsx")


def test_missing_task_sheet(tmp_path):
    path = write_workbook(tmp_path / "m.xlsx", standard_rows(), task_sheet="Other")
    with pytest.raises(MatrixSchemaError, match="no task sheet"):
        load_matrix(path)


def test_task_sheet_override(tmp_path):
    path = write_workbook(tmp_path / "m.xlsx", standard_rows(), task_sheet="Other")
    assert len(load_task_definitions(path, task_sheet="Other")) == 5


def test_missing_required_columns(tmp_path):
    header = [h for h in TASK_HEADER if h != "Support Group"]
    rows = [row[:11] + row[12:] for row in standard_rows()]
    path = write_workbook(tmp_path / "m.xlsx", rows, header=header)
    with pytest.raises(MatrixSchemaError, match="support_group"):
        load_matrix(path)


def test_header_aliases_are_accepted(tmp_path):
    header = [
        "Tool Key", "Tool", "Lifecycle Action", "Task Text",
        "Instructions", "Order", "Assignment Type", "Named Assignee",
        "Login ID", "Company", "Organization", "Assignee Group", "Owner",
    ]
    row = ["x_tool", "X", "Offboarding", "Remove x", "Do it", 4, "Group",
           "", "", "Co", "Org", "Grp", "Own"]
    path = write_workbook(tmp_path / "m.xlsx", [row], header=header)
    [definition] = load_task_definitions(path)
    assert definition.lifecycle is Lifecycle.OFFBOARD
    assert definition.assignment_type is AssignmentType.QUEUE
    assert definition.notes == "Do it"
    assert definition.sequence == 4
    assert definition.support_group == "Grp"
    assert definition.tool_owner == "Own"


def test_malformed_lifecycle_row_is_rejected_with_location(tmp_path):
    rows = standard_rows() + [task_row("delta_tool", "Sideways")]
    path = write_workbook(tmp_path / "m.xlsx", rows)
    data = load_matrix(path)
    assert len(data.definitions) == 5
    [issue] = data.issues
    assert issue.row == 7
    assert issue.lifecycle_unknown
    assert "Sideways" in issue.message
    assert "Lifecycle!row 7" in str(issue)


def test_rows_without_key_or_task_are_rejected(tmp_path):
    rows = [
        task_row("", "Onboard"),
        task_row("echo_tool", "Onboard", task=""),
        task_row("fox_tool", "Onboard", sequence="first"),
        task_row("fox2_tool", "Onboard", sequence=1.5),
        task_row("golf_tool", "Onboard", enabled="maybe"),
        task_row("hotel_tool", "Onboard", applicability="sometimes"),
    ]
    rows[1][3] = None
    data = load_matrix(write_workbook(tmp_path / "m.xlsx", rows))
    assert data.definitions == []
    messages = [i.message for i in data.issues]
    assert any("no resource_key" in m for m in messages)
    assert any("no task text" in m for m in messages)
    assert sum("invalid sequence" in m for m in messages) == 2
    assert any("1.5" in m for m in messages)
    assert any("invalid enabled" in m for m in messages)
    assert any("invalid applicability" in m for m in messages)


def test_blank_and_unresolved_values_are_preserved(tmp_path):
    rows = [
        task_row("alpha_tool", group=""),
        task_row("bravo_tool", group="TBD", assignment="Unresolved"),
        task_row("charlie_tool", assignment="Committee"),
    ]
    data = load_matrix(write_workbook(tmp_path / "m.xlsx", rows))
    alpha, bravo, charlie = data.definitions

    assert alpha.support_group is None
    assert alpha.unresolved_fields == []

    assert bravo.support_group is None
    assert bravo.assignment_type is None
    assert set(bravo.unresolved_fields) == {"support_group", "assignment_type"}

    assert charlie.assignment_type is None
    assert any("Committee" in f for f in charlie.unresolved_fields)


def test_blank_rows_are_skipped_and_values_normalized(tmp_path):
    rows = [
        task_row("  Alpha_Tool  ", sequence=2.0, enabled="No"),
        [None] * len(TASK_HEADER),
        task_row("bravo_tool", " Onboarding ", enabled="Yes"),
    ]
    data = load_matrix(write_workbook(tmp_path / "m.xlsx", rows))
    alpha, bravo = data.definitions
    assert alpha.resource_key == "alpha_tool"
    assert alpha.sequence == 2
    assert alpha.enabled is False
    assert bravo.lifecycle is Lifecycle.ONBOARD
    assert bravo.enabled is True


def test_review_and_tools_sheets(tmp_path):
    path = write_workbook(
        tmp_path / "m.xlsx",
        standard_rows(),
        review_rows=[
            ["alpha_tool", "Offboard", "Support Group", "Owner unconfirmed", "Open"],
            ["bravo_tool", "", "Applicability", "Scope unclear", ""],
            ["charlie_tool", "Onboard", "x", "old", "Resolved"],
            ["", "Onboard", "x", "no key", ""],
        ],
        tools_rows=[["alpha_tool", "Alpha Tool", "Owner A", "note"]],
    )
    data = load_matrix(path)

    assert len(data.review_items) == 3
    alpha_item, bravo_item, general = data.review_items
    # A row with no task, resource or tool is a workbook-wide item.
    assert data.general_review_items == [general]
    assert general.target_label == "workbook"
    assert alpha_item.applies_to("alpha_tool", Lifecycle.OFFBOARD)
    assert not alpha_item.applies_to("alpha_tool", Lifecycle.ONBOARD)
    assert bravo_item.lifecycle is None
    assert bravo_item.applies_to("bravo_tool", Lifecycle.ONBOARD)
    assert bravo_item.applies_to("bravo_tool", Lifecycle.OFFBOARD)
    assert data.issues == []

    assert data.tools["alpha_tool"].owner_name == "Owner A"


def test_missing_review_sheet_is_a_warning(tmp_path):
    data = load_matrix(write_workbook(tmp_path / "m.xlsx", standard_rows()))
    assert not data.has_review_sheet
    assert any("no Review sheet" in w for w in data.warnings)


def test_empty_task_sheet(tmp_path):
    workbook = Workbook()
    workbook.active.title = "Lifecycle"
    path = tmp_path / "m.xlsx"
    workbook.save(path)
    with pytest.raises(MatrixSchemaError, match="empty"):
        load_matrix(path)


def test_resource_choices(standard_matrix_path):
    data = load_matrix(standard_matrix_path)
    assert data.resource_choices(Lifecycle.OFFBOARD) == [
        ("alpha_tool", "Alpha Tool"), ("bravo_tool", "Bravo Tool"),
    ]


def test_header_below_title_rows(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Tasks"
    sheet.append(["MiSOC lifecycle tasks"])
    sheet.append(["Some description of the sheet."])
    sheet.append(["task_id", "lifecycle", "resource_key", "task_name",
                  "assignment_type", "support_company",
                  "assignee_organization", "assignee_group"])
    sheet.append(["ONB-001", "Onboarding", "x_tool", "Do x", "Queue",
                  "Co", "Org", "Grp"])
    path = tmp_path / "m.xlsx"
    workbook.save(path)
    [definition] = load_task_definitions(path)
    assert definition.task_id == "ONB-001"
    assert definition.support_organization == "Org"
    assert definition.source_row == 4


TASK_ID_HEADER = ["Task ID"] + TASK_HEADER


def test_duplicate_task_id_rejected(tmp_path):
    rows = [["T-1"] + task_row("alpha_tool"), ["t-1"] + task_row("bravo_tool")]
    data = load_matrix(write_workbook(tmp_path / "m.xlsx", rows,
                                      header=TASK_ID_HEADER))
    assert [d.resource_key for d in data.definitions] == ["alpha_tool"]
    assert "duplicate task_id" in data.issues[0].message


def test_review_targets(tmp_path):
    rows = [["T-1"] + task_row("alpha_tool"), ["T-2"] + task_row("bravo_tool")]
    path = write_workbook(
        tmp_path / "m.xlsx", rows, header=TASK_ID_HEADER,
        review_header=("task_id", "tool_id", "field", "issue", "review_status"),
        review_rows=[
            ["t-2", "", "routing", "confirm group", "Open"],
            ["", "TOOL-9", "owner", "confirm owner", "Open"],
            ["T-404", "", "routing", "typo", "Open"],
            ["T-1", "", "routing", "done", "Resolved"],
        ],
    )
    data = load_matrix(path)
    task_item, tool_item = data.review_items
    alpha, bravo = data.definitions
    assert task_item.applies_to_definition(bravo)
    assert not task_item.applies_to_definition(alpha)
    assert data.general_review_items == [tool_item]
    assert tool_item.target_label == "TOOL-9"
    [issue] = data.issues
    assert "unknown task_id 'T-404'" in issue.message
    assert issue.lifecycle_unknown


def test_tool_owner_sheet(tmp_path):
    path = write_workbook(
        tmp_path / "m.xlsx", standard_rows(),
        tools_header=("tool_id", "tool_name", "owner_type", "owner_name"),
        tools_rows=[["TOOL-1", "Gigamon", "Person", "Charlie Smith"]],
    )
    tool = load_matrix(path).tools["TOOL-1"]
    assert (tool.tool_name, tool.owner_type, tool.owner_name) == (
        "Gigamon", "Person", "Charlie Smith",
    )
