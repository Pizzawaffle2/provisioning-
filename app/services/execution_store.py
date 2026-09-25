# =====================================================================
# FILE: app/services/execution_store.py
# =====================================================================
"""
JSON-file store for execution results.

Each result is written to <dir>/<execution_id>.json. A submission
token issued with each preview maps to at most one execution, so a
double-submitted or re-posted confirmation form returns the existing
result instead of creating a second CRQ.
"""

import json
import re
import threading
from pathlib import Path
from typing import Optional

from app.models.execution import ProvisioningExecutionResult

_SAFE_ID = re.compile(r"^[0-9a-f]{32}$")


class ExecutionStore:
    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)
        self._lock = threading.Lock()

    def _result_path(self, execution_id: str) -> Path:
        if not _SAFE_ID.match(execution_id):
            raise ValueError("invalid execution id")
        return self.directory / f"{execution_id}.json"

    def _token_path(self, token: str) -> Path:
        if not _SAFE_ID.match(token):
            raise ValueError("invalid submission token")
        return self.directory / "tokens" / token

    def claim(self, token: str, execution_id: str) -> Optional[str]:
        """
        Reserve a submission token for execution_id. Returns None when
        the claim succeeds, or the execution id that already holds it.
        """

        path = self._token_path(token)
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with open(path, "x", encoding="utf-8") as handle:
                    handle.write(execution_id)
            except FileExistsError:
                return path.read_text(encoding="utf-8").strip()
        return None

    def get_execution_for_token(self, token: str) -> Optional[str]:
        path = self._token_path(token)
        if not path.exists():
            return None
        return path.read_text(encoding="utf-8").strip() or None

    def release(self, token: str) -> None:
        """Free a claimed token when nothing was sent to Helix."""

        path = self._token_path(token)
        with self._lock:
            if path.exists():
                path.unlink()

    def save(self, result: ProvisioningExecutionResult) -> None:
        path = self._result_path(result.execution_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(result.to_dict(), indent=2), encoding="utf-8"
        )
        tmp.replace(path)

    def get(self, execution_id: str) -> Optional[ProvisioningExecutionResult]:
        try:
            path = self._result_path(execution_id)
        except ValueError:
            return None
        if not path.exists():
            return None
        return ProvisioningExecutionResult.from_dict(
            json.loads(path.read_text(encoding="utf-8"))
        )
