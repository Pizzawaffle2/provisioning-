from app.models.provisioning_task import (
    AssignmentType,
    Lifecycle,
    PersonAssignment,
    QueueAssignment,
)
from app.services.matrix_loader import load_matrix
from app.services.planner import ProvisioningPlanner, validate_request
from tests.conftest import TASK_HEADER, standard_rows, task_row, write_workbook


def plan_for(tmp_path, rows, request, review_rows=None, person=False, **kw):
    path = write_workbook(tmp_path / "m.xlsx", rows, review_rows=review_rows, **kw)
    return ProvisioningPlanner(
        load_matrix(path), person_assignment_supported=person
    ).plan(request)


def test_onboard_plan(standard_matrix_path, user_request):
    plan = ProvisioningPlanner(load_matrix(standard_matrix_path)).plan(user_request)

    assert plan.is_valid, plan.errors
    assert plan.lifecycle is Lifecycle.ONBOARD
    assert plan.task_count == 3
    assert plan.resources == ["alpha_tool", "bravo_tool", "charlie_tool"]
    assert [t.sequence for t in plan.tasks] == [1, 2, 3]
    assert plan.tasks[0].task_name == "Create account for Jane Doe"
    assert plan.tasks[2].assignment == QueueAssignment(
        "Dept of Technology Management and Budget", "Other Org", "Other Group"
    )
    assert plan.queue_assignee_count == 3
    assert plan.named_assignee_count == 0
    assert plan.change_description == "MiSOC onboard - Jane Doe"
    assert plan.change_manager == "Thomas Nevai (nevait)"
    assert plan.change_coordinator == "Nathaniel Belonga (belongan)"


def test_offboard_plan_uses_only_offboard_rows(standard_matrix_path, user_request):
    user_request.request_type = "Offboarding"
    plan = ProvisioningPlanner(load_matrix(standard_matrix_path)).plan(user_request)
    assert plan.is_valid, plan.errors
    assert plan.lifecycle is Lifecycle.OFFBOARD
    assert [t.task_name for t in plan.tasks] == [
        "Disable alpha account", "Revoke bravo access",
    ]
    assert plan.tasks[0].assignment.support_group == "Offboard Group"


def test_requested_tools_filter(standard_matrix_path, user_request):
    user_request.requested_tools = ["Charlie_Tool", "alpha_tool"]
    plan = ProvisioningPlanner(load_matrix(standard_matrix_path)).plan(user_request)
    assert plan.is_valid
    # Order comes from the matrix, not the request.
    assert plan.resources == ["alpha_tool", "charlie_tool"]


def test_unknown_requested_tool_is_an_error(standard_matrix_path, user_request):
    user_request.request_type = "offboard"
    user_request.requested_tools = ["charlie_tool", "zulu_tool"]
    plan = ProvisioningPlanner(load_matrix(standard_matrix_path)).plan(user_request)
    assert not plan.is_valid
    assert any("'charlie_tool' has no offboard rows" in e for e in plan.errors)
    assert any("'zulu_tool'" in e for e in plan.errors)


def test_always_rows_included_with_selection(tmp_path, user_request):
    rows = [
        task_row("base_tool", applicability="Always", sequence=1),
        task_row("alpha_tool", applicability="Optional", sequence=2),
        task_row("bravo_tool", applicability="Selected", sequence=3),
    ]
    user_request.requested_tools = ["bravo_tool"]
    plan = plan_for(tmp_path, rows, user_request)
    assert plan.is_valid, plan.errors
    assert plan.resources == ["base_tool", "bravo_tool"]


def test_unresolved_applicability_blocks_selection(tmp_path, user_request):
    rows = [
        task_row("alpha_tool", applicability="TBD"),
        task_row("bravo_tool"),
    ]
    user_request.requested_tools = ["bravo_tool"]
    plan = plan_for(tmp_path, rows, user_request)
    assert not plan.is_valid
    assert any("applicability is unresolved" in e for e in plan.errors)


def test_deterministic_sequence(tmp_path, user_request):
    rows = [
        task_row("no_seq_b"),
        task_row("seq_ten", sequence=10),
        task_row("no_seq_a"),
        task_row("seq_two", sequence=2),
        task_row("seq_two_again", sequence=2),
    ]
    first = plan_for(tmp_path, rows, user_request)
    second = plan_for(tmp_path, rows, user_request)
    order = [t.resource_key for t in first.tasks]
    assert order == [
        "seq_two", "seq_two_again", "seq_ten", "no_seq_b", "no_seq_a",
    ]
    assert order == [t.resource_key for t in second.tasks]
    assert [t.sequence for t in first.tasks] == [1, 2, 3, 4, 5]
    assert first.fingerprint() == second.fingerprint()
    assert any("no sequence" in w for w in first.warnings)


def test_duplicate_rows_are_errors(tmp_path, user_request):
    rows = [
        task_row("alpha_tool", task="Grant access"),
        task_row("alpha_tool", task="grant  ACCESS"),
        task_row("alpha_tool", task="Different task"),
    ]
    plan = plan_for(tmp_path, rows, user_request)
    assert not plan.is_valid
    [error] = [e for e in plan.errors if "Duplicate" in e]
    assert "row 2" in error and "row 3" in error


def test_same_task_text_in_both_lifecycles_is_not_duplicate(tmp_path, user_request):
    rows = [
        task_row("alpha_tool", "Onboard", task="Review access"),
        task_row("alpha_tool", "Offboard", task="Review access"),
    ]
    assert plan_for(tmp_path, rows, user_request).is_valid


def test_unresolved_assignment_is_an_error_not_a_default(tmp_path, user_request):
    rows = [
        task_row("alpha_tool", assignment=""),
        task_row("bravo_tool", assignment="TBD"),
        task_row("charlie_tool", group=""),
        task_row("delta_tool", group="?"),
    ]
    plan = plan_for(tmp_path, rows, user_request)
    assert not plan.is_valid
    text = "\n".join(plan.errors)
    assert "assignment type is blank" in text
    assert "assignment_type is marked unresolved" in text
    assert "queue assignment is missing support_group" in text
    assert "support_group is marked unresolved" in text
    # An unresolved field is reported once, not again as "missing".
    assert sum("Delta Tool" in e for e in plan.errors) == 1
    for task in plan.tasks:
        assert task.assignment is None
        assert task.issues


def test_person_assignment_blocked_until_fields_validated(tmp_path, user_request):
    rows = [task_row("alpha_tool", assignment="Person",
                     assignee_name="Pat Analyst", assignee_login="analystp")]
    plan = plan_for(tmp_path, rows, user_request)
    assert not plan.is_valid
    assert any("live-validated" in e for e in plan.errors)
    # The preview still shows who it would go to.
    assert isinstance(plan.tasks[0].assignment, PersonAssignment)


def test_person_assignment_when_supported(tmp_path, user_request):
    rows = [
        task_row("alpha_tool", assignment="Named",
                 assignee_name="Pat Analyst", assignee_login="analystp"),
        task_row("bravo_tool", assignment="Person", assignee_name="No Login"),
    ]
    plan = plan_for(tmp_path, rows, user_request, person=True)
    alpha, bravo = plan.tasks
    assert alpha.assignment.assignment_type is AssignmentType.PERSON
    assert alpha.assignment.login == "analystp"
    assert alpha.issues == []
    assert bravo.assignment is None
    assert any("missing assignee_login" in e for e in plan.errors)
    assert plan.named_assignee_count == 1


def test_owner_is_not_used_as_assignee(tmp_path, user_request):
    rows = [task_row("alpha_tool", assignment="Person", owner="Olive Owner")]
    plan = plan_for(tmp_path, rows, user_request, person=True)
    assert plan.tasks[0].assignment is None
    assert any("missing assignee_name, assignee_login" in e for e in plan.errors)


def test_open_review_item_blocks_matching_lifecycle_only(tmp_path, user_request):
    review = [["alpha_tool", "Offboard", "Support Group", "Owner unconfirmed", ""]]
    onboard = plan_for(tmp_path, standard_rows(), user_request, review_rows=review)
    assert onboard.is_valid, onboard.errors

    user_request.request_type = "offboard"
    offboard = plan_for(tmp_path, standard_rows(), user_request, review_rows=review)
    assert not offboard.is_valid
    assert any("Owner unconfirmed" in e for e in offboard.errors)


def test_rejected_rows_are_errors_for_matching_lifecycle(tmp_path, user_request):
    rows = standard_rows() + [
        task_row("x_tool", "Offboard", sequence="bad"),
    ]
    onboard = plan_for(tmp_path, rows, user_request)
    assert onboard.is_valid
    assert any("Matrix row rejected" in w for w in onboard.warnings)

    user_request.request_type = "offboard"
    assert not plan_for(tmp_path, rows, user_request).is_valid

    rows.append(task_row("y_tool", "Bogus"))
    user_request.request_type = "onboard"
    assert not plan_for(tmp_path, rows, user_request).is_valid


def test_disabled_rows_skipped(tmp_path, user_request):
    rows = [task_row("alpha_tool", enabled="No"), task_row("bravo_tool")]
    plan = plan_for(tmp_path, rows, user_request)
    assert plan.resources == ["bravo_tool"]
    assert any("disabled" in w for w in plan.warnings)

    user_request.requested_tools = ["alpha_tool"]
    plan = plan_for(tmp_path, rows, user_request)
    assert any("no enabled onboard tasks" in e for e in plan.errors)


def test_no_rows_for_lifecycle(tmp_path, user_request):
    rows = [task_row("alpha_tool", "Offboard")]
    plan = plan_for(tmp_path, rows, user_request)
    assert not plan.is_valid
    assert any("no enabled onboard tasks" in e for e in plan.errors)


def test_placeholders(tmp_path, user_request):
    rows = [
        task_row("alpha_tool", task="Create {username} ({email})",
                 notes="Manager: {manager_name}"),
        task_row("bravo_tool", task="Create {employee_id}"),
        task_row("charlie_tool", task="Broken {username"),
        task_row("delta_tool", task="Spec {username:bad}"),
        task_row("echo_tool", task="Conv {username!z}"),
        task_row("fox_tool", task="Attr {username.__class__}"),
    ]
    plan = plan_for(tmp_path, rows, user_request)
    alpha, bravo, charlie, delta, echo, fox = plan.tasks
    assert any("plain names" in i for i in delta.issues)
    assert any("plain names" in i for i in echo.issues)
    assert any("unknown placeholder" in i for i in fox.issues)
    assert delta.task_name == "Spec {username:bad}"
    assert not plan.is_valid
    assert alpha.task_name == "Create doej (doej@michigan.gov)"
    assert alpha.notes.startswith("Manager: John Smith")
    assert any("{employee_id}" in i for i in bravo.issues)
    assert any("malformed" in i for i in charlie.issues)


def test_notes_include_user_and_informational_owner(standard_matrix_path, user_request):
    user_request.notes = "Contractor"
    plan = ProvisioningPlanner(load_matrix(standard_matrix_path)).plan(user_request)
    notes = plan.tasks[0].notes
    assert "User: Jane Doe" in notes
    assert "Username: doej" in notes
    assert "Tool owner (informational): Owner A" in notes
    assert "Matrix reference: Ref A" in notes
    assert "Request notes: Contractor" in notes


def test_request_validation(user_request):
    assert validate_request(user_request) == []
    user_request.email = "not-an-email"
    user_request.username = "has space"
    user_request.first_name = " "
    user_request.request_type = "transfer"
    errors = validate_request(user_request)
    assert len(errors) == 4


def test_invalid_lifecycle_produces_empty_invalid_plan(standard_matrix_path, user_request):
    user_request.request_type = "transfer"
    plan = ProvisioningPlanner(load_matrix(standard_matrix_path)).plan(user_request)
    assert not plan.is_valid
    assert plan.tasks == []


def test_fingerprint_changes_with_content(standard_matrix_path, user_request):
    matrix = load_matrix(standard_matrix_path)
    first = ProvisioningPlanner(matrix).plan(user_request)
    user_request.username = "doej2"
    second = ProvisioningPlanner(matrix).plan(user_request)
    assert first.plan_id != second.plan_id
    assert first.fingerprint() != second.fingerprint()


def test_review_by_task_id_and_general_items(tmp_path, user_request):
    header = ["Task ID"] + TASK_HEADER
    rows = [["T-1"] + task_row("alpha_tool"), ["T-2"] + task_row("bravo_tool")]
    plan = plan_for(
        tmp_path, rows, user_request, header=header,
        review_header=("task_id", "tool_id", "field", "issue", "status"),
        review_rows=[
            ["T-2", "", "routing", "confirm group", "Open"],
            ["", "", "scope", "more tasks may be needed", "Open"],
        ],
    )
    alpha, bravo = plan.tasks
    assert alpha.issues == []
    assert any("confirm group" in i for i in bravo.issues)
    assert len(plan.errors) == 1
    assert any("more tasks may be needed" in w for w in plan.warnings)
    assert "Matrix task: T-1" in alpha.notes
    assert alpha.definition.source_location.startswith("T-1, ")
