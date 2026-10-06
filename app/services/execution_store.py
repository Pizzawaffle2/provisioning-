# =====================================================================
# FILE: app/services/execution_store.py
# =====================================================================
"""
JSON-file store for execution results.

Each result is written to <dir>/<execution_id>.json. A submission
token issued with each preview maps to at most one execution, so a
double-submitted or re-posted confirmation form returns the existing
result instead of creating a second CRQ.

Records contain the request subject, operator identity, Helix
identifiers and error text. They never contain passwords or tokens.
"""

import json
import logging
import re
import threading
from pathlib import Path
from typing import List, Optional

from app.models.execution import ProvisioningExecutionResult

logger = logging.getLogger(__name__)

_SAFE_ID = re.compile(r"^[0-9a-f]{32}$")


def is_valid_id(value: str) -> bool:
    return bool(value) and bool(_SAFE_ID.match(value))


class ExecutionStore:
    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)
        self._lock = threading.Lock()

    def _result_path(self, execution_id: str) -> Path:
        if not is_valid_id(execution_id):
            raise ValueError("invalid execution id")
        return self.directory / f"{execution_id}.json"

    def _token_path(self, token: str) -> Path:
        if not is_valid_id(token):
            raise ValueError("invalid submission token")
        return self.directory / "tokens" / token

    # -----------------------------------------------------------------
    # SUBMISSION TOKENS
    # -----------------------------------------------------------------

    def claim(self, token: str, execution_id: str) -> Optional[str]:
        """
        Reserve a submission token for execution_id. Returns None when
        the claim succeeds, or the execution id that already holds it.
        Creation is atomic (O_EXCL), so it is safe across Gunicorn
        workers sharing the same directory.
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

    # -----------------------------------------------------------------
    # RECORDS
    # -----------------------------------------------------------------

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
        return self._read(path)

    def list_recent(self, limit: int = 50) -> List[ProvisioningExecutionResult]:
        """
        Most recent records first. Ordering uses the record's start
        time; unreadable files are logged and skipped rather than
        taking the history page down.
        """

        if not self.directory.is_dir():
            return []

        candidates = sorted(
            (p for p in self.directory.glob("*.json") if is_valid_id(p.stem)),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )

        records: List[ProvisioningExecutionResult] = []
        for path in candidates[: max(limit, 0)]:
            record = self._read(path)
            if record is not None:
                records.append(record)
        records.sort(key=lambda r: r.started_at, reverse=True)
        return records

    @staticmethod
    def _read(path: Path) -> Optional[ProvisioningExecutionResult]:
        try:
            return ProvisioningExecutionResult.from_dict(
                json.loads(path.read_text(encoding="utf-8"))
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.error(
                "event=execution_record_unreadable file=%s error=%s",
                path.name,
                type(exc).__name__,
            )
            return None
