import pytest

from app.helix.client import FakeHelixClient
from app.models.execution import ExecutionStatus, TaskStatus
from app.services.executor import (
    DuplicateExecutionError,
    PlanNotExecutableError,
    ProvisioningExecutor,
)
from app.services.matrix_loader import load_matrix
from app.services.planner import ProvisioningPlanner
from app.services.provisioning import PersonAssignmentFields
from tests.conftest import task_row, write_workbook


@pytest.fixture
def plan(tmp_path, user_request):
    rows = [task_row(f"tool_{i}", sequence=i) for i in range(1, 6)]
    rows[2] = task_row("tool_3", sequence=3, group="Other Group")
    path = write_workbook(tmp_path / "m.xlsx", rows, review_rows=[])
    result = ProvisioningPlanner(load_matrix(path)).plan(user_request)
    assert result.is_valid, result.errors
    return result


def test_successful_execution(plan):
    client = FakeHelixClient()
    result = ProvisioningExecutor(client).execute(plan)

    assert result.status is ExecutionStatus.SUCCEEDED
    assert result.crq_number == "CRQ000000000001"
    assert result.crq_instance_id == "FAKEINSTANCECRQ000000000001"
    assert [t.task_id for t in result.tasks] == [
        f"TAS{i:012d}" for i in range(1, 6)
    ]
    assert all(t.success for t in result.tasks)
    assert result.finished_at
    assert result.backend == "fake"
    assert client.calls == ["create_change", "get_change"] + ["create_task"] * 5

    # CRQ payload is the proven builder's output.
    change = client.changes[result.crq_number]
    assert change["CAB Manager ( Change Co-ord )"] == "Thomas Nevai"
    assert change["ASLOGID"] == "belongan"
    assert change["Description"] == "MiSOC onboard - Jane Doe"

    # TAS payloads are linked to the CRQ and routed per the plan.
    first = client.tasks[0]["values"]
    assert first["RootRequestID"] == result.crq_number
    assert first["RootRequestInstanceID"] == result.crq_instance_id
    assert first["RootRequestFormName"] == "CHG:Infrastructure Change"
    assert first["TaskName"] == "Onboard tool_1"
    assert "User: Jane Doe" in first["Notes"]
    assert client.tasks[2]["values"]["Assignee Group"] == "Other Group"
    assert [t["values"]["Sequence"] for t in client.tasks] == [1, 2, 3, 4, 5]


def test_crq_creation_failure_attempts_no_tasks(plan):
    client = FakeHelixClient(fail_change=True)
    result = ProvisioningExecutor(client).execute(plan)

    assert result.status is ExecutionStatus.CRQ_FAILED
    assert result.crq_number is None
    assert "CRQ creation failed" in result.crq_error
    assert len(result.not_attempted) == 5
    assert client.calls == ["create_change"]


def test_crq_created_but_not_retrievable(plan):
    client = FakeHelixClient(fail_get_change=True)
    result = ProvisioningExecutor(client).execute(plan)
    assert result.status is ExecutionStatus.CRQ_FAILED
    assert result.crq_number == "CRQ000000000001"
    assert "could not be retrieved" in result.crq_error
    assert "create_task" not in client.calls


def test_crq_without_instance_id(plan):
    client = FakeHelixClient(omit_instance_id=True)
    result = ProvisioningExecutor(client).execute(plan)
    assert result.status is ExecutionStatus.CRQ_FAILED
    assert result.crq_number == "CRQ000000000001"
    assert "InstanceId" in result.crq_error
    assert "create_task" not in client.calls


def test_first_task_failure(plan):
    client = FakeHelixClient(fail_task_sequences=[1])
    result = ProvisioningExecutor(client).execute(plan)
    assert result.status is ExecutionStatus.PARTIAL
    assert result.tasks[0].status is TaskStatus.FAILED
    assert "Task creation failed" in result.tasks[0].error
    assert len(result.not_attempted) == 4
    assert client.calls.count("create_task") == 1


def test_mid_run_failure_preserves_created_task_ids(plan):
    client = FakeHelixClient(fail_task_sequences=[4])
    result = ProvisioningExecutor(client).execute(plan)

    assert result.status is ExecutionStatus.PARTIAL
    assert result.crq_number == "CRQ000000000001"
    assert [t.status for t in result.tasks] == [
        TaskStatus.SUCCEEDED, TaskStatus.SUCCEEDED, TaskStatus.SUCCEEDED,
        TaskStatus.FAILED, TaskStatus.NOT_ATTEMPTED,
    ]
    assert [t.task_id for t in result.succeeded] == [
        "TAS000000000001", "TAS000000000002", "TAS000000000003",
    ]
    # Exactly one CRQ, no retries of the failed task, nothing after it.
    assert client.calls.count("create_change") == 1
    assert client.calls.count("create_task") == 4
    assert len(client.changes) == 1


def test_same_plan_cannot_be_executed_twice(plan):
    client = FakeHelixClient(fail_task_sequences=[2])
    executor = ProvisioningExecutor(client)
    executor.execute(plan)
    with pytest.raises(DuplicateExecutionError):
        executor.execute(plan)
    assert len(client.changes) == 1


def test_invalid_plan_is_refused(plan):
    plan.errors.append("something unresolved")
    client = FakeHelixClient()
    with pytest.raises(PlanNotExecutableError):
        ProvisioningExecutor(client).execute(plan)
    assert client.calls == []


def test_empty_plan_is_refused(plan):
    plan.tasks = []
    with pytest.raises(PlanNotExecutableError):
        ProvisioningExecutor(FakeHelixClient()).execute(plan)


class NoIdClient(FakeHelixClient):
    def create_task(self, task_payload):
        record = super().create_task(task_payload)
        record["values"].pop("Task ID")
        return record


class WrongParentClient(FakeHelixClient):
    def create_task(self, task_payload):
        record = super().create_task(task_payload)
        record["values"]["RootRequestID"] = "CRQ999"
        return record


def test_missing_task_id_stops_execution(plan):
    result = ProvisioningExecutor(NoIdClient()).execute(plan)
    assert result.tasks[0].status is TaskStatus.FAILED
    assert "no Task ID" in result.tasks[0].error
    assert len(result.not_attempted) == 4


def test_wrong_parent_link_stops_execution(plan):
    result = ProvisioningExecutor(WrongParentClient()).execute(plan)
    assert result.tasks[0].status is TaskStatus.FAILED
    assert result.tasks[0].task_id == "TAS000000000001"
    assert "CRQ999" in result.tasks[0].error


def test_person_task_without_field_config_fails_that_task(tmp_path, user_request):
    rows = [
        task_row("alpha_tool", sequence=1),
        task_row("bravo_tool", sequence=2, assignment="Person",
                 assignee_name="Pat Analyst", assignee_login="analystp"),
    ]
    path = write_workbook(tmp_path / "m.xlsx", rows, review_rows=[])
    plan = ProvisioningPlanner(
        load_matrix(path), person_assignment_supported=True
    ).plan(user_request)

    # Executor was not given the field names: it fails safely.
    result = ProvisioningExecutor(FakeHelixClient()).execute(plan)
    assert result.tasks[0].success
    assert result.tasks[1].status is TaskStatus.FAILED
    assert "not configured" in result.tasks[1].error

    client = FakeHelixClient()
    result = ProvisioningExecutor(
        client, person_fields=PersonAssignmentFields("NameF", "LoginF")
    ).execute(plan)
    assert result.status is ExecutionStatus.SUCCEEDED
    assert client.tasks[1]["values"]["LoginF"] == "analystp"


def test_result_round_trips_through_dict(plan):
    result = ProvisioningExecutor(
        FakeHelixClient(fail_task_sequences=[3])
    ).execute(plan)
    from app.models.execution import ProvisioningExecutionResult

    copy = ProvisioningExecutionResult.from_dict(result.to_dict())
    assert copy.to_dict() == result.to_dict()
    assert copy.status is ExecutionStatus.PARTIAL


def test_progress_checkpoints_before_and_during_writes(plan):
    client = FakeHelixClient(fail_task_sequences=[3])
    snapshots = []

    def checkpoint(result):
        snapshots.append((
            list(client.calls),
            result.crq_number,
            [t.task_id for t in result.tasks],
        ))

    ProvisioningExecutor(client).execute(plan, on_progress=checkpoint)

    # First checkpoint happens before any Helix call.
    assert snapshots[0] == ([], None, [None] * 5)
    # The CRQ number is checkpointed as soon as it is known, before the
    # InstanceId read-back, then again after it.
    assert snapshots[1] == (["create_change"], "CRQ000000000001", [None] * 5)
    assert snapshots[2][0] == ["create_change", "get_change"]
    # Then after each created task, and after the failure.
    assert snapshots[3][2][:1] == ["TAS000000000001"]
    assert snapshots[4][2][:2] == ["TAS000000000001", "TAS000000000002"]
    assert len(snapshots) == 6


def test_failing_checkpoint_before_writes_prevents_any_write(plan):
    client = FakeHelixClient()

    def broken(result):
        raise OSError("disk full")

    result = ProvisioningExecutor(client).execute(plan, on_progress=broken)
    assert client.calls == []
    assert "disk full" in result.execution_error
    assert result.status is ExecutionStatus.CRQ_FAILED


def test_unexpected_error_mid_run_is_recorded(plan):
    client = FakeHelixClient()
    calls = {"n": 0}

    def flaky(result):
        calls["n"] += 1
        # 1 before writes, 2 CRQ number, 3 InstanceId, 4 task 1, 5 task 2
        if calls["n"] == 5:
            raise OSError("record write failed")

    result = ProvisioningExecutor(client).execute(plan, on_progress=flaky)
    assert result.finished_at
    assert "record write failed" in result.execution_error
    assert result.status is ExecutionStatus.PARTIAL
    # Stopped after the task whose checkpoint failed.
    assert client.calls.count("create_task") == 2
    assert [t.task_id for t in result.succeeded] == [
        "TAS000000000001", "TAS000000000002",
    ]


class GarbageClient(FakeHelixClient):
    def create_task(self, task_payload):
        super().create_task(task_payload)
        return "not a record"


def test_non_dict_task_response_fails_task(plan):
    result = ProvisioningExecutor(GarbageClient()).execute(plan)
    assert result.tasks[0].status is TaskStatus.FAILED
    assert result.execution_error is None


def test_unfinished_result_reports_in_progress(plan):
    from app.models.execution import ProvisioningExecutionResult

    result = ProvisioningExecutor(FakeHelixClient()).execute(plan)
    data = result.to_dict()
    data["finished_at"] = None
    assert (
        ProvisioningExecutionResult.from_dict(data).status
        is ExecutionStatus.IN_PROGRESS
    )


def test_result_keeps_routing_and_notes_for_manual_recovery(plan):
    result = ProvisioningExecutor(
        FakeHelixClient(fail_task_sequences=[2])
    ).execute(plan)
    third = result.tasks[2]
    assert third.status is TaskStatus.NOT_ATTEMPTED
    assert third.assignment == (
        "Dept of Technology Management and Budget / CIP / Other Group"
    )
    assert "User: Jane Doe" in third.notes

    from app.services.reporting import format_execution

    text = format_execution(result)
    assert "Tasks to complete by hand" in text
    assert (
        "Routed to: Dept of Technology Management and Budget / CIP / "
        "Other Group"
    ) in text
    assert "003 Onboard tool_3" in text
    # Created tasks are not listed for manual creation.
    assert "001 Onboard tool_1" not in text.split("Tasks to complete")[1]


def test_old_records_without_notes_still_load():
    from app.models.execution import ProvisioningExecutionResult

    data = {
        "execution_id": "a" * 32, "plan_id": "p", "plan_fingerprint": "f",
        "user_full_name": "Jane Doe", "lifecycle": "onboard",
        "started_at": "2026-10-01T10:00:00+00:00", "finished_at": None,
        "tasks": [{"sequence": 1, "resource_key": "x", "task_name": "T",
                   "status": "not_attempted"}],
    }
    record = ProvisioningExecutionResult.from_dict(data)
    assert record.tasks[0].assignment is None
    assert record.tasks[0].notes == ""
