# =====================================================================
# FILE: app/services/executor.py
# =====================================================================
"""
Execute an already-validated ProvisioningPlan against a HelixClient.

The executor makes no business decisions. It creates one CRQ, reads
back its InstanceId, then creates each planned TAS in sequence.

Failure handling:

- If the CRQ cannot be created (or its InstanceId cannot be read),
  no tasks are attempted.
- If a task fails, execution stops. Tasks already created keep their
  TAS IDs in the result; later tasks are marked not attempted.
- A progress callback is invoked before the first write, as soon as
  the CRQ number is known (before its InstanceId is read back), and
  after every TAS created, so callers can checkpoint identifiers
  durably. An unexpected error is recorded on the result rather than
  lost.
- Nothing is retried automatically and nothing is rolled back.
  Re-running a partially executed plan would duplicate the CRQ and
  tasks, so the executor refuses to run the same plan twice.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Callable, Optional, Set

from app.helix.client import (
    HelixClient,
    extract_instance_id,
    extract_task_id,
)
from app.logging_utils import log_event
from app.models.execution import (
    ProvisioningExecutionResult,
    TaskExecutionResult,
    TaskStatus,
)
from app.models.plan import ProvisioningPlan
from app.services import provisioning
from app.services.provisioning import PersonAssignmentFields


logger = logging.getLogger(__name__)


class PlanNotExecutableError(Exception):
    pass


class DuplicateExecutionError(Exception):
    pass


ProgressCallback = Callable[[ProvisioningExecutionResult], None]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProvisioningExecutor:
    def __init__(
        self,
        client: HelixClient,
        person_fields: Optional[PersonAssignmentFields] = None,
        submitter: str = provisioning.API_CUSTOMER_LOGIN_ID,
    ) -> None:
        self.client = client
        self.person_fields = person_fields
        self.submitter = submitter
        self._executed_plan_ids: Set[str] = set()
        self._checkpoint: ProgressCallback = lambda _result: None

    def execute(
        self,
        plan: ProvisioningPlan,
        execution_id: Optional[str] = None,
        on_progress: Optional[ProgressCallback] = None,
        operator: Optional[str] = None,
    ) -> ProvisioningExecutionResult:
        if not plan.is_valid:
            raise PlanNotExecutableError(
                "Plan has validation errors and cannot be executed: "
                + "; ".join(plan.errors)
            )
        if not plan.tasks:
            raise PlanNotExecutableError("Plan has no tasks.")
        if plan.plan_id in self._executed_plan_ids:
            raise DuplicateExecutionError(
                f"Plan {plan.plan_id} has already been executed."
            )
        self._executed_plan_ids.add(plan.plan_id)

        result = ProvisioningExecutionResult(
            execution_id=execution_id or uuid.uuid4().hex,
            plan_id=plan.plan_id,
            plan_fingerprint=plan.fingerprint(),
            user_full_name=plan.request.full_name,
            lifecycle=plan.lifecycle.value if plan.lifecycle else None,
            backend=getattr(self.client, "name", "unknown"),
            operator=operator,
            tasks=[
                TaskExecutionResult(
                    sequence=task.sequence,
                    resource_key=task.resource_key,
                    task_name=task.task_name,
                    assignment=(
                        task.assignment.describe() if task.assignment else None
                    ),
                    notes=task.notes,
                )
                for task in plan.tasks
            ],
        )

        self._checkpoint = on_progress or (lambda _result: None)

        try:
            # Durable record before any Helix write.
            self._checkpoint(result)
            self._create_change(plan, result)
            self._checkpoint(result)
            if result.crq_number and result.crq_instance_id:
                self._create_tasks(plan, result)
        except Exception as exc:
            result.execution_error = (
                f"Unexpected error during execution: "
                f"{type(exc).__name__}: {exc}"
            )
            log_event(
                logger,
                "execution_error",
                logging.ERROR,
                execution_id=result.execution_id,
                error=type(exc).__name__,
            )
        finally:
            result.finished_at = _now()
            log_event(
                logger,
                "provisioning_completed",
                execution_id=result.execution_id,
                plan_id=plan.plan_id,
                status=result.status.value,
                crq=result.crq_number,
                succeeded=len(result.succeeded),
                failed=len(result.failed),
                not_attempted=len(result.not_attempted),
            )

        return result

    # -----------------------------------------------------------------

    def _create_change(
        self,
        plan: ProvisioningPlan,
        result: ProvisioningExecutionResult,
    ) -> None:
        payload = provisioning.build_change_payload(
            user=plan.request,
            submitter=self.submitter,
        )

        try:
            result.crq_number = self.client.create_change(payload)
        except Exception as exc:
            result.crq_error = f"CRQ creation failed: {exc}"
            log_event(
                logger,
                "crq_failed",
                logging.ERROR,
                execution_id=result.execution_id,
                error=type(exc).__name__,
            )
            return

        # The CRQ exists in Helix from this moment: persist its number
        # before anything else (including the InstanceId read-back) so
        # it survives a crash and can be found for manual recovery.
        self._checkpoint(result)
        log_event(
            logger,
            "crq_created",
            execution_id=result.execution_id,
            crq=result.crq_number,
        )

        try:
            entry = self.client.get_change(result.crq_number)
        except Exception as exc:
            result.crq_error = (
                f"CRQ {result.crq_number} was created but could not be "
                f"retrieved: {exc}"
            )
            return

        result.crq_instance_id = extract_instance_id(entry)
        if not result.crq_instance_id:
            result.crq_error = (
                f"CRQ {result.crq_number} was created but its InstanceId "
                "was not returned; no tasks were created."
            )

    def _create_tasks(
        self,
        plan: ProvisioningPlan,
        result: ProvisioningExecutionResult,
    ) -> None:
        for planned, task_result in zip(plan.tasks, result.tasks):
            try:
                payload = provisioning.build_task_payload(
                    parent_number=result.crq_number,
                    parent_instance_id=result.crq_instance_id,
                    parent_form_name=provisioning.CHANGE_FORM_NAME,
                    task_name=planned.task_name,
                    notes=planned.notes,
                    submitter=self.submitter,
                    sequence=planned.sequence,
                    assignment=planned.assignment,
                    person_fields=self.person_fields,
                )
                record = self.client.create_task(payload)
            except Exception as exc:
                self._fail(result, task_result, str(exc))
                return

            values = record.get("values") if isinstance(record, dict) else None
            values = values if isinstance(values, dict) else {}
            task_id = extract_task_id({"values": values})
            root_id = values.get("RootRequestID")

            if not task_id:
                self._fail(
                    result,
                    task_result,
                    "Helix accepted the task but returned no Task ID. "
                    "Check the CRQ in Helix before doing anything else.",
                )
                return

            if root_id and root_id != result.crq_number:
                task_result.task_id = task_id
                self._fail(
                    result,
                    task_result,
                    f"Task {task_id} was linked to {root_id}, "
                    f"not {result.crq_number}.",
                )
                return

            task_result.status = TaskStatus.SUCCEEDED
            task_result.task_id = task_id
            self._checkpoint(result)
            log_event(
                logger,
                "task_created",
                execution_id=result.execution_id,
                crq=result.crq_number,
                sequence=planned.sequence,
                task=task_id,
            )

    def _fail(
        self,
        result: ProvisioningExecutionResult,
        task_result: TaskExecutionResult,
        error: str,
    ) -> None:
        task_result.status = TaskStatus.FAILED
        task_result.error = error
        self._checkpoint(result)
        log_event(
            logger,
            "task_failed",
            logging.ERROR,
            execution_id=result.execution_id,
            crq=result.crq_number,
            sequence=task_result.sequence,
        )
