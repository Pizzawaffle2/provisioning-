# =====================================================================
# FILE: app/models/execution.py
# =====================================================================
"""
Execution results. These are built to survive a partial failure: the
CRQ and every TAS created before a failure are recorded, and tasks
after the failure are marked not attempted. Nothing is retried
automatically.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional


class TaskStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    NOT_ATTEMPTED = "not_attempted"


class ExecutionStatus(str, Enum):
    # Started and not finished: still running, or the process died.
    IN_PROGRESS = "in_progress"
    SUCCEEDED = "succeeded"
    # CRQ created, at least one TAS failed or was not attempted.
    PARTIAL = "partial"
    # No CRQ was created, or its InstanceId could not be retrieved.
    CRQ_FAILED = "crq_failed"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class TaskExecutionResult:
    sequence: int
    resource_key: str
    task_name: str
    status: TaskStatus = TaskStatus.NOT_ATTEMPTED
    task_id: Optional[str] = None
    error: Optional[str] = None
    # What the plan intended for this task, kept so that a failed or
    # not-attempted task can be created by hand from the record alone.
    assignment: Optional[str] = None
    notes: str = ""

    @property
    def success(self) -> bool:
        return self.status is TaskStatus.SUCCEEDED


@dataclass
class ProvisioningExecutionResult:
    execution_id: str
    plan_id: str
    plan_fingerprint: str
    user_full_name: str
    lifecycle: Optional[str]
    crq_number: Optional[str] = None
    crq_instance_id: Optional[str] = None
    crq_error: Optional[str] = None
    # Unexpected failure outside the guarded Helix calls.
    execution_error: Optional[str] = None
    operator: Optional[str] = None
    tasks: List[TaskExecutionResult] = field(default_factory=list)
    started_at: str = field(default_factory=_now)
    finished_at: Optional[str] = None
    backend: str = "unknown"

    @property
    def succeeded(self) -> List[TaskExecutionResult]:
        return [t for t in self.tasks if t.status is TaskStatus.SUCCEEDED]

    @property
    def failed(self) -> List[TaskExecutionResult]:
        return [t for t in self.tasks if t.status is TaskStatus.FAILED]

    @property
    def not_attempted(self) -> List[TaskExecutionResult]:
        return [
            t for t in self.tasks if t.status is TaskStatus.NOT_ATTEMPTED
        ]

    @property
    def status(self) -> ExecutionStatus:
        if self.finished_at is None:
            return ExecutionStatus.IN_PROGRESS
        if not self.crq_number or not self.crq_instance_id:
            return ExecutionStatus.CRQ_FAILED
        if len(self.succeeded) == len(self.tasks):
            return ExecutionStatus.SUCCEEDED
        return ExecutionStatus.PARTIAL

    def to_dict(self) -> Dict[str, Any]:
        return {
            "execution_id": self.execution_id,
            "plan_id": self.plan_id,
            "plan_fingerprint": self.plan_fingerprint,
            "user_full_name": self.user_full_name,
            "lifecycle": self.lifecycle,
            "crq_number": self.crq_number,
            "crq_instance_id": self.crq_instance_id,
            "crq_error": self.crq_error,
            "execution_error": self.execution_error,
            "operator": self.operator,
            "status": self.status.value,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "backend": self.backend,
            "tasks": [
                {
                    "sequence": t.sequence,
                    "resource_key": t.resource_key,
                    "task_name": t.task_name,
                    "status": t.status.value,
                    "task_id": t.task_id,
                    "error": t.error,
                    "assignment": t.assignment,
                    "notes": t.notes,
                }
                for t in self.tasks
            ],
        }

    @classmethod
    def from_dict(
        cls, data: Dict[str, Any]
    ) -> "ProvisioningExecutionResult":
        return cls(
            execution_id=data["execution_id"],
            plan_id=data["plan_id"],
            plan_fingerprint=data["plan_fingerprint"],
            user_full_name=data["user_full_name"],
            lifecycle=data.get("lifecycle"),
            crq_number=data.get("crq_number"),
            crq_instance_id=data.get("crq_instance_id"),
            crq_error=data.get("crq_error"),
            execution_error=data.get("execution_error"),
            operator=data.get("operator"),
            started_at=data.get("started_at") or _now(),
            finished_at=data.get("finished_at"),
            backend=data.get("backend") or "unknown",
            tasks=[
                TaskExecutionResult(
                    sequence=t["sequence"],
                    resource_key=t["resource_key"],
                    task_name=t["task_name"],
                    status=TaskStatus(t["status"]),
                    task_id=t.get("task_id"),
                    error=t.get("error"),
                    # Records written before these fields existed load
                    # without them.
                    assignment=t.get("assignment"),
                    notes=t.get("notes") or "",
                )
                for t in data.get("tasks", [])
            ],
        )
