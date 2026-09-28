# =====================================================================
# FILE: app/models/provisioning_task.py
# =====================================================================
"""
Lifecycle task definitions loaded from the normalized MiSOC matrix.

A definition is one matrix row: one resource, one lifecycle, one task.
Onboard and offboard rows for the same resource are independent
records; nothing here derives one from the other.

Tool owner and task assignee are deliberately separate fields. The
owner is informational; the assignment decides where the TAS routes.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Union


class Lifecycle(str, Enum):
    ONBOARD = "onboard"
    OFFBOARD = "offboard"


class AssignmentType(str, Enum):
    QUEUE = "queue"
    PERSON = "person"


# Workbook terminology accepted for each canonical value. Matching is
# done after lower-casing and collapsing whitespace, hyphens and
# underscores to single spaces.
LIFECYCLE_ALIASES = {
    "onboard": Lifecycle.ONBOARD,
    "onboarding": Lifecycle.ONBOARD,
    "on board": Lifecycle.ONBOARD,
    "on boarding": Lifecycle.ONBOARD,
    "offboard": Lifecycle.OFFBOARD,
    "offboarding": Lifecycle.OFFBOARD,
    "off board": Lifecycle.OFFBOARD,
    "off boarding": Lifecycle.OFFBOARD,
}

ASSIGNMENT_TYPE_ALIASES = {
    "queue": AssignmentType.QUEUE,
    "group": AssignmentType.QUEUE,
    "support group": AssignmentType.QUEUE,
    "person": AssignmentType.PERSON,
    "individual": AssignmentType.PERSON,
    "named": AssignmentType.PERSON,
    "named assignee": AssignmentType.PERSON,
    "analyst": AssignmentType.PERSON,
}


def _normalize_token(value: str) -> str:
    return " ".join(
        value.strip().lower().replace("-", " ").replace("_", " ").split()
    )


def parse_lifecycle(value: Optional[str]) -> Optional[Lifecycle]:
    if value is None:
        return None
    if isinstance(value, Lifecycle):
        return value
    return LIFECYCLE_ALIASES.get(_normalize_token(str(value)))


def parse_assignment_type(
    value: Optional[str],
) -> Optional[AssignmentType]:
    if value is None:
        return None
    if isinstance(value, AssignmentType):
        return value
    return ASSIGNMENT_TYPE_ALIASES.get(_normalize_token(str(value)))


# =====================================================================
# ASSIGNMENT
# =====================================================================

@dataclass(frozen=True)
class QueueAssignment:
    support_company: str
    support_organization: str
    support_group: str

    assignment_type = AssignmentType.QUEUE

    def describe(self) -> str:
        return (
            f"{self.support_company} / {self.support_organization} / "
            f"{self.support_group}"
        )


@dataclass(frozen=True)
class PersonAssignment:
    name: str
    login: str
    support_company: str
    support_organization: str
    support_group: str

    assignment_type = AssignmentType.PERSON

    def describe(self) -> str:
        return (
            f"{self.name} ({self.login}) - {self.support_company} / "
            f"{self.support_organization} / {self.support_group}"
        )


Assignment = Union[QueueAssignment, PersonAssignment]


# =====================================================================
# TASK DEFINITION
# =====================================================================

@dataclass
class ProvisioningTaskDefinition:
    resource_key: str
    lifecycle: Lifecycle
    task_name: str

    # Stable identifier from the matrix (e.g. ONB-002). Review items
    # reference it.
    task_id: Optional[str] = None
    resource_name: Optional[str] = None
    notes: str = ""
    sequence: Optional[int] = None

    # Raw workbook value; None when blank or marked unresolved.
    assignment_type: Optional[AssignmentType] = None

    assignee_name: Optional[str] = None
    assignee_login: Optional[str] = None
    support_company: Optional[str] = None
    support_organization: Optional[str] = None
    support_group: Optional[str] = None

    # Informational only. Never used for routing.
    tool_owner: Optional[str] = None
    responsible_agency: Optional[str] = None

    # "always" or "selected"; None when the workbook has no
    # applicability column or the cell is blank/unresolved.
    applicability: Optional[str] = None

    source_reference: Optional[str] = None
    enabled: bool = True

    # Fields that were present in the workbook but explicitly marked
    # unresolved (e.g. "TBD"). Kept so validation can say why.
    unresolved_fields: List[str] = field(default_factory=list)

    source_sheet: Optional[str] = None
    source_row: Optional[int] = None

    @property
    def display_name(self) -> str:
        return self.resource_name or self.resource_key

    @property
    def source_location(self) -> str:
        location = "unknown source row"
        if self.source_sheet and self.source_row:
            location = f"{self.source_sheet}!row {self.source_row}"
        if self.task_id:
            return f"{self.task_id}, {location}"
        return location
