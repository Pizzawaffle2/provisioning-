# =====================================================================
# FILE: app/helix/client.py
# =====================================================================
"""
Client interface over the proven procedural functions in helix.py.

RealHelixClient only delegates to helix.py; it does not change any
endpoint, form name or payload. FakeHelixClient lets the executor,
CLI and web app run end to end without a network.
"""

import time
from typing import Any, Callable, Dict, List, Optional

from app.helix import helix


def _find_field(values: Dict[str, Any], *names: str) -> Optional[str]:
    """Case-insensitive field lookup (AR field-name casing varies)."""

    if not isinstance(values, dict):
        return None
    wanted = {n.strip().lower() for n in names}
    for key, value in values.items():
        if str(key).strip().lower() in wanted and value:
            return str(value).strip()
    return None


def extract_instance_id(change_entry: Dict[str, Any]) -> Optional[str]:
    return _find_field(change_entry.get("values", {}), "InstanceId")


def extract_task_id(task_record: Dict[str, Any]) -> Optional[str]:
    return _find_field(task_record.get("values", {}), "Task ID", "TaskID")


class HelixClient:
    """
    Interface used by the executor.

    create_change(payload) -> CRQ number
    get_change(crq_number) -> CHG:Infrastructure Change entry
    create_task(payload)   -> TMS:Task record ({"values": {...}})
    """

    name = "abstract"

    def create_change(self, change_payload: dict) -> str:
        raise NotImplementedError

    def get_change(self, change_number: str) -> dict:
        raise NotImplementedError

    def create_task(self, task_payload: dict) -> dict:
        raise NotImplementedError

    def close(self) -> None:
        pass

    def __enter__(self) -> "HelixClient":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


# =====================================================================
# REAL CLIENT
# =====================================================================

class RealHelixClient(HelixClient):
    """
    Authenticates once, then delegates each call to helix.py.

    The password is used for login and not retained. The JWT is held
    only for the lifetime of the client and released on close().
    """

    name = "helix"

    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        verify_ssl: bool = True,
        change_retrieval_attempts: int = 6,
        change_retrieval_delay: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not password:
            raise ValueError("Helix password cannot be empty.")

        self.base_url = base_url
        self.verify_ssl = verify_ssl
        self.change_retrieval_attempts = change_retrieval_attempts
        self.change_retrieval_delay = change_retrieval_delay
        self._sleep = sleep
        self._token: Optional[str] = helix.get_jwt_token(
            base_url=base_url,
            username=username,
            password=password,
            verify_ssl=verify_ssl,
        )

    def _require_token(self) -> str:
        if not self._token:
            raise RuntimeError("Helix client is closed.")
        return self._token

    def create_change(self, change_payload: dict) -> str:
        return helix.create_change(
            base_url=self.base_url,
            token=self._require_token(),
            change_payload=change_payload,
            verify_ssl=self.verify_ssl,
        )

    def get_change(self, change_number: str) -> dict:
        """
        Retrieve the CRQ, giving assignment workflow a few seconds to
        populate InstanceId and routing (as validate_crq_routing did).
        """

        entry: dict = {}
        for attempt in range(1, self.change_retrieval_attempts + 1):
            entry = helix.get_change(
                base_url=self.base_url,
                token=self._require_token(),
                change_number=change_number,
                verify_ssl=self.verify_ssl,
            )
            if extract_instance_id(entry):
                return entry
            if attempt < self.change_retrieval_attempts:
                self._sleep(self.change_retrieval_delay)
        return entry

    def create_task(self, task_payload: dict) -> dict:
        return helix.create_task(
            base_url=self.base_url,
            token=self._require_token(),
            task_payload=task_payload,
            verify_ssl=self.verify_ssl,
        )

    def close(self) -> None:
        token, self._token = self._token, None
        if token:
            try:
                helix.logout(
                    base_url=self.base_url,
                    token=token,
                    verify_ssl=self.verify_ssl,
                )
            except Exception:
                # Logout failure must not mask the execution result.
                pass


# =====================================================================
# FAKE CLIENT
# =====================================================================

class FakeHelixClient(HelixClient):
    """
    In-memory stand-in that mimics the shapes Helix returned during
    production validation.

    fail_change: raise on create_change.
    fail_get_change: raise on get_change.
    omit_instance_id: return a change entry without InstanceId.
    fail_task_sequences: TAS sequence numbers whose create raises.
    """

    name = "fake"

    def __init__(
        self,
        fail_change: bool = False,
        fail_get_change: bool = False,
        omit_instance_id: bool = False,
        fail_task_sequences: Optional[List[int]] = None,
        first_change_number: int = 1,
        first_task_number: int = 1,
    ) -> None:
        self.fail_change = fail_change
        self.fail_get_change = fail_get_change
        self.omit_instance_id = omit_instance_id
        self.fail_task_sequences = set(fail_task_sequences or [])
        self._next_change = first_change_number
        self._next_task = first_task_number
        self.changes: Dict[str, dict] = {}
        self.tasks: List[dict] = []
        self.calls: List[str] = []

    def create_change(self, change_payload: dict) -> str:
        self.calls.append("create_change")
        if self.fail_change:
            raise RuntimeError(
                "Change Request creation failed.\nHTTP Status: 500 (fake)"
            )
        number = f"CRQ{self._next_change:012d}"
        self._next_change += 1
        values = dict(change_payload)
        values["Infrastructure Change ID"] = number
        values["InstanceId"] = f"FAKEINSTANCE{number}"
        values["ASGRPID"] = "SGP000000012217"
        values["CAB Manager Login"] = change_payload.get("CAB_Manager_Login")
        values["Status"] = 0
        self.changes[number] = values
        return number

    def get_change(self, change_number: str) -> dict:
        self.calls.append("get_change")
        if self.fail_get_change:
            raise RuntimeError(
                f"Change Request was not found.\nCRQ: {change_number}"
            )
        values = dict(self.changes.get(change_number, {}))
        if not values:
            raise RuntimeError(
                f"Change Request was not found.\nCRQ: {change_number}"
            )
        if self.omit_instance_id:
            values.pop("InstanceId", None)
        return {"values": values}

    def create_task(self, task_payload: dict) -> dict:
        self.calls.append("create_task")
        values = dict(task_payload.get("values", {}))
        sequence = int(values.get("Sequence", 0))
        if sequence in self.fail_task_sequences:
            raise RuntimeError(
                "Task creation failed.\nHTTP Status: 500 (fake)"
            )
        task_id = f"TAS{self._next_task:012d}"
        self._next_task += 1
        values["Task ID"] = task_id
        values["RootRequestMode"] = "Real"
        values["Sequence"] = sequence
        values["Assignee Group ID"] = (
            "SGP000000012217"
            if values.get("Assignee Group") == "MCS Security Operations"
            else None
        )
        record = {"values": values}
        self.tasks.append(record)
        return record
