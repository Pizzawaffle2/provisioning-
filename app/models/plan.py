# =====================================================================
# FILE: app/models/plan.py
# =====================================================================
"""
A ProvisioningPlan describes everything that would be written to
Helix before any write happens. The same object drives the CLI dry
run, the web preview, tests and the executor.
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional

from app.models.user_request import UserRequest
from app.models.provisioning_task import (
    Assignment,
    AssignmentType,
    Lifecycle,
    PersonAssignment,
    ProvisioningTaskDefinition,
)


@dataclass
class PlannedTask:
    sequence: int
    definition: ProvisioningTaskDefinition
    task_name: str
    notes: str
    assignment: Optional[Assignment] = None
    issues: List[str] = field(default_factory=list)

    @property
    def resource_key(self) -> str:
        return self.definition.resource_key

    @property
    def assignment_label(self) -> str:
        if self.assignment is None:
            return "Unresolved"
        if isinstance(self.assignment, PersonAssignment):
            return "Person"
        return "Queue"


@dataclass
class ProvisioningPlan:
    request: UserRequest
    lifecycle: Optional[Lifecycle]
    tasks: List[PlannedTask] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    change_description: str = ""
    change_manager: str = ""
    change_coordinator: str = ""
    change_support_group: str = ""

    matrix_source: Optional[str] = None
    plan_id: str = ""
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    @property
    def is_valid(self) -> bool:
        return not self.errors

    @property
    def task_count(self) -> int:
        return len(self.tasks)

    @property
    def resources(self) -> List[str]:
        seen: List[str] = []
        for task in self.tasks:
            if task.resource_key not in seen:
                seen.append(task.resource_key)
        return seen

    @property
    def named_assignee_count(self) -> int:
        return sum(
            1
            for task in self.tasks
            if task.assignment is not None
            and task.assignment.assignment_type is AssignmentType.PERSON
        )

    @property
    def queue_assignee_count(self) -> int:
        return sum(
            1
            for task in self.tasks
            if task.assignment is not None
            and task.assignment.assignment_type is AssignmentType.QUEUE
        )

    def fingerprint(self) -> str:
        """
        Stable digest of what would be written. Used to confirm that
        the plan being executed is the plan that was previewed.
        """

        request = self.request
        payload = {
            "request": {
                "first_name": request.first_name,
                "last_name": request.last_name,
                "username": request.username,
                "email": request.email,
                "manager_name": request.manager_name,
                "request_type": request.request_type,
                "requested_tools": list(request.requested_tools),
                "notes": request.notes,
            },
            "lifecycle": self.lifecycle.value if self.lifecycle else None,
            "change_description": self.change_description,
            "tasks": [
                {
                    "sequence": task.sequence,
                    "resource_key": task.resource_key,
                    "task_name": task.task_name,
                    "notes": task.notes,
                    "assignment": (
                        task.assignment.describe()
                        if task.assignment
                        else None
                    ),
                }
                for task in self.tasks
            ],
            "errors": list(self.errors),
        }
        encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()
