from dataclasses import dataclass, field
from typing import List


@dataclass
class UserRequest:
    first_name: str
    last_name: str
    username: str
    email: str
    manager_name: str

    request_type: str = "onboard"

    requested_tools: List[str] = field(default_factory=list)

    notes: str = ""

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"
