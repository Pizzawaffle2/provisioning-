"""
The operator's request: who is being onboarded or offboarded, and
which resources (if any) were explicitly selected.
"""

from dataclasses import dataclass, field
from typing import List


@dataclass
class UserRequest:
    first_name: str
    last_name: str
    username: str
    email: str
    manager_name: str

    # "onboard" or "offboard" (aliases are accepted by the planner).
    request_type: str = "onboard"

    # Resource keys selected on the form. Empty means every applicable
    # resource for the lifecycle.
    requested_tools: List[str] = field(default_factory=list)

    notes: str = ""

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"
