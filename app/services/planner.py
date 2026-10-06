# =====================================================================
# FILE: app/services/planner.py
# =====================================================================
"""
Turn a UserRequest plus the loaded matrix into a ProvisioningPlan.

The planner owns every business decision: which lifecycle rows apply,
how each task is routed, the order tasks are created in, and whether
the plan is safe to execute. It never calls Helix.

Anything the matrix does not establish becomes a plan error. Nothing
is inferred: a blank support group is not defaulted to the MiSOC
queue, an unresolved Review item is not skipped, and an offboard task
is never derived from an onboard row.
"""

import re
import string
import uuid
from typing import Dict, List, Optional, Set, Tuple

from app.models.user_request import UserRequest
from app.models.plan import PlannedTask, ProvisioningPlan
from app.models.provisioning_task import (
    Assignment,
    AssignmentType,
    Lifecycle,
    PersonAssignment,
    ProvisioningTaskDefinition,
    QueueAssignment,
    parse_lifecycle,
)
from app.services import provisioning
from app.services.matrix_loader import MatrixData, normalize_resource_key


EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Upper bounds for operator-entered text. They keep the CRQ and TAS
# fields well inside what Helix accepts and stop a stray paste from
# becoming a 50 KB task note.
FIELD_LIMITS = {
    "first_name": 60,
    "last_name": 60,
    "username": 64,
    "email": 254,
    "manager_name": 100,
    "notes": 2000,
}

FIELD_LABELS = {
    "first_name": "First name",
    "last_name": "Last name",
    "username": "Username",
    "email": "Email",
    "manager_name": "Manager",
    "notes": "Notes",
}

_CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Placeholders a matrix task name or note may use.
TEMPLATE_FIELDS = (
    "full_name",
    "first_name",
    "last_name",
    "username",
    "email",
    "manager_name",
)


def validate_request(request: UserRequest) -> List[str]:
    """
    Operator-input checks. These are the errors the form can fix on
    the spot; matrix and routing problems are reported by the planner.
    """

    errors: List[str] = []

    required = (
        "first_name", "last_name", "username", "email", "manager_name",
    )
    for attribute in required:
        value = str(getattr(request, attribute, "") or "")
        if not value.strip():
            errors.append(f"{FIELD_LABELS[attribute]} is required.")

    for attribute, limit in FIELD_LIMITS.items():
        value = str(getattr(request, attribute, "") or "")
        if len(value) > limit:
            errors.append(
                f"{FIELD_LABELS[attribute]} must be {limit} characters or "
                f"fewer (currently {len(value)})."
            )
        if _CONTROL_CHARACTERS.search(value):
            errors.append(
                f"{FIELD_LABELS[attribute]} contains unsupported control "
                "characters."
            )

    if request.username and re.search(r"\s", request.username.strip()):
        errors.append("Username must not contain spaces.")

    if request.email and not EMAIL_PATTERN.match(request.email.strip()):
        errors.append(f"Email {request.email!r} is not a valid address.")

    if parse_lifecycle(request.request_type) is None:
        errors.append(
            f"Lifecycle {request.request_type!r} is not recognised "
            "(expected onboard or offboard)."
        )

    return errors


class ProvisioningPlanner:
    def __init__(
        self,
        matrix: MatrixData,
        person_assignment_supported: bool = False,
    ) -> None:
        self.matrix = matrix
        self.person_assignment_supported = person_assignment_supported

    # -----------------------------------------------------------------

    def plan(self, request: UserRequest) -> ProvisioningPlan:
        lifecycle = parse_lifecycle(request.request_type)

        plan = ProvisioningPlan(
            request=request,
            lifecycle=lifecycle,
            change_manager=(
                f"{provisioning.CHANGE_MANAGER_FULL_NAME} "
                f"({provisioning.CHANGE_MANAGER_LOGIN_ID})"
            ),
            change_coordinator=(
                f"{provisioning.CHANGE_COORDINATOR_FULL_NAME} "
                f"({provisioning.CHANGE_COORDINATOR_LOGIN_ID})"
            ),
            change_support_group=(
                f"{provisioning.DTMB_COMPANY} / "
                f"{provisioning.MISOC_SUPPORT_ORGANIZATION} / "
                f"{provisioning.MISOC_SUPPORT_GROUP}"
            ),
            matrix_source=self.matrix.source,
            plan_id=uuid.uuid4().hex,
        )

        plan.errors.extend(validate_request(request))
        plan.warnings.extend(self.matrix.warnings)
        for item in self.matrix.general_review_items:
            plan.warnings.append(
                f"Open Review item for {item.target_label} "
                f"(Review!row {item.source_row}): {item.describe()}"
            )

        if lifecycle is None:
            return plan

        plan.change_description = provisioning.build_change_payload(
            user=request,
            submitter=provisioning.API_CUSTOMER_LOGIN_ID,
        )["Description"]

        self._apply_load_issues(plan, lifecycle)

        selected = self._select(plan, request, lifecycle)
        self._check_duplicates(plan, selected)

        ordered = sorted(
            selected,
            key=lambda d: (
                d.sequence is None,
                d.sequence if d.sequence is not None else 0,
                d.source_row or 0,
            ),
        )

        unsequenced = sum(1 for d in ordered if d.sequence is None)
        if unsequenced:
            plan.warnings.append(
                f"{unsequenced} task(s) have no sequence in the matrix; "
                "they are placed after sequenced tasks in workbook order."
            )

        for position, definition in enumerate(ordered, start=1):
            plan.tasks.append(
                self._plan_task(plan, request, definition, position)
            )

        if not plan.tasks and self._has_enabled_rows(lifecycle):
            plan.errors.append(
                f"No {lifecycle.value} tasks were selected for this request."
            )

        return plan

    # -----------------------------------------------------------------

    def _apply_load_issues(
        self, plan: ProvisioningPlan, lifecycle: Lifecycle
    ) -> None:
        for issue in self.matrix.issues:
            message = f"Matrix row rejected - {issue}"
            if issue.lifecycle_unknown or issue.lifecycle is lifecycle:
                plan.errors.append(message)
            else:
                plan.warnings.append(message)

    def _has_enabled_rows(self, lifecycle: Lifecycle) -> bool:
        return any(d.enabled for d in self.matrix.for_lifecycle(lifecycle))

    def _select(
        self,
        plan: ProvisioningPlan,
        request: UserRequest,
        lifecycle: Lifecycle,
    ) -> List[ProvisioningTaskDefinition]:
        rows = self.matrix.for_lifecycle(lifecycle)
        enabled = [d for d in rows if d.enabled]

        disabled = len(rows) - len(enabled)
        if disabled:
            plan.warnings.append(
                f"{disabled} disabled {lifecycle.value} matrix row(s) "
                "were skipped."
            )

        if not enabled:
            plan.errors.append(
                f"The matrix has no enabled {lifecycle.value} tasks."
            )
            return []

        requested: List[str] = []
        for tool in request.requested_tools or []:
            key = normalize_resource_key(str(tool))
            if key and key not in requested:
                requested.append(key)

        if not requested:
            return enabled

        all_keys = {d.resource_key for d in rows}
        enabled_keys = {d.resource_key for d in enabled}
        for key in requested:
            if key not in all_keys:
                plan.errors.append(
                    f"Requested resource '{key}' has no {lifecycle.value} "
                    "rows in the matrix."
                )
            elif key not in enabled_keys:
                plan.errors.append(
                    f"Requested resource '{key}' has no enabled "
                    f"{lifecycle.value} tasks in the matrix."
                )

        requested_set: Set[str] = set(requested)
        selected: List[ProvisioningTaskDefinition] = []
        for definition in enabled:
            if definition.resource_key in requested_set:
                selected.append(definition)
            elif definition.applicability == "always":
                selected.append(definition)
            elif "applicability" in definition.unresolved_fields:
                plan.errors.append(
                    f"{definition.display_name} ({lifecycle.value}, "
                    f"{definition.source_location}): applicability is "
                    "unresolved, so it cannot be decided whether this "
                    "task applies."
                )
        return selected

    @staticmethod
    def _check_duplicates(
        plan: ProvisioningPlan,
        selected: List[ProvisioningTaskDefinition],
    ) -> None:
        seen: Dict[Tuple[str, str], ProvisioningTaskDefinition] = {}
        for definition in selected:
            key = (
                definition.resource_key,
                " ".join(definition.task_name.lower().split()),
            )
            first = seen.get(key)
            if first is None:
                seen[key] = definition
                continue
            plan.errors.append(
                f"Duplicate task for {definition.display_name} "
                f"({definition.lifecycle.value}): '{definition.task_name}' "
                f"appears at {first.source_location} and "
                f"{definition.source_location}."
            )

    # -----------------------------------------------------------------

    def _plan_task(
        self,
        plan: ProvisioningPlan,
        request: UserRequest,
        definition: ProvisioningTaskDefinition,
        sequence: int,
    ) -> PlannedTask:
        issues: List[str] = []

        for field_name in definition.unresolved_fields:
            issues.append(f"{field_name} is marked unresolved")

        assignment = self._resolve_assignment(definition, issues)

        for item in self.matrix.review_items:
            if item.applies_to_definition(definition):
                issues.append(
                    f"open Review item (Review!row {item.source_row}): "
                    f"{item.describe()}"
                )

        task_name = self._render(definition.task_name, request, issues)
        matrix_notes = self._render(definition.notes, request, issues)

        planned = PlannedTask(
            sequence=sequence,
            definition=definition,
            task_name=task_name,
            notes=self._compose_notes(request, definition, matrix_notes),
            assignment=assignment,
            issues=issues,
        )

        for issue in issues:
            plan.errors.append(
                f"{definition.display_name} ({definition.lifecycle.value}, "
                f"{definition.source_location}): {issue}."
            )

        return planned

    def _resolve_assignment(
        self,
        definition: ProvisioningTaskDefinition,
        issues: List[str],
    ) -> Optional[Assignment]:
        if definition.assignment_type is None:
            if not any(
                f.startswith("assignment_type")
                for f in definition.unresolved_fields
            ):
                issues.append("assignment type is blank")
            return None

        routing = {
            "support_company": definition.support_company,
            "support_organization": definition.support_organization,
            "support_group": definition.support_group,
        }

        already_flagged = set(definition.unresolved_fields)

        if definition.assignment_type is AssignmentType.QUEUE:
            missing = [
                k for k, v in routing.items()
                if not v and k not in already_flagged
            ]
            if any(not v for v in routing.values()) and not missing:
                return None
            if missing:
                issues.append(
                    "queue assignment is missing " + ", ".join(missing)
                )
                return None
            return QueueAssignment(**routing)

        person = dict(routing)
        person["assignee_name"] = definition.assignee_name
        person["assignee_login"] = definition.assignee_login
        missing = [
            k for k, v in person.items()
            if not v and k not in already_flagged
        ]
        if any(not v for v in person.values()) and not missing:
            return None
        if missing:
            issues.append(
                "person assignment is missing " + ", ".join(missing)
            )
            return None

        if not self.person_assignment_supported:
            issues.append(
                "person assignment to "
                f"{definition.assignee_login} cannot be executed: the "
                "TMS:Task individual-assignee fields have not been "
                "live-validated or configured"
            )

        return PersonAssignment(
            name=definition.assignee_name,
            login=definition.assignee_login,
            **routing,
        )

    @staticmethod
    def _render(
        template: str, request: UserRequest, issues: List[str]
    ) -> str:
        if not template or "{" not in template:
            return template

        values = {
            "full_name": request.full_name,
            "first_name": request.first_name,
            "last_name": request.last_name,
            "username": request.username,
            "email": request.email,
            "manager_name": request.manager_name,
        }

        try:
            fields = [
                (name, spec, conversion)
                for _, name, spec, conversion in string.Formatter().parse(
                    template
                )
                if name is not None
            ]
        except ValueError as exc:
            issues.append(f"task text has malformed placeholders ({exc})")
            return template

        names = [name for name, _, _ in fields]
        decorated = sorted({
            name for name, spec, conversion in fields if spec or conversion
        })
        if decorated:
            issues.append(
                "task text placeholders must be plain names; remove the "
                "format specification or conversion from "
                + ", ".join("{" + n + "...}" for n in decorated)
            )
            return template

        unknown = sorted({n for n in names if n not in values})
        if unknown:
            issues.append(
                "task text uses unknown placeholder(s) "
                + ", ".join("{" + n + "}" for n in unknown)
                + "; allowed: "
                + ", ".join("{" + f + "}" for f in TEMPLATE_FIELDS)
            )
            return template

        try:
            return template.format(**values)
        except (ValueError, KeyError, IndexError, AttributeError) as exc:
            issues.append(f"task text could not be rendered ({exc})")
            return template

    @staticmethod
    def _compose_notes(
        request: UserRequest,
        definition: ProvisioningTaskDefinition,
        matrix_notes: str,
    ) -> str:
        lines = []
        if matrix_notes:
            lines.extend([matrix_notes, ""])
        lines.extend([
            f"MiSOC {definition.lifecycle.value} request",
            f"User: {request.full_name}",
            f"Username: {request.username}",
            f"Email: {request.email}",
            f"Manager: {request.manager_name}",
            f"Resource: {definition.display_name}",
        ])
        if definition.task_id:
            lines.append(f"Matrix task: {definition.task_id}")
        if definition.tool_owner:
            lines.append(f"Tool owner (informational): {definition.tool_owner}")
        if definition.source_reference:
            lines.append(f"Matrix reference: {definition.source_reference}")
        if request.notes:
            lines.append(f"Request notes: {request.notes}")
        return "\n".join(lines)
