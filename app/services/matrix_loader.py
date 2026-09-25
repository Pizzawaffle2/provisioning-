# =====================================================================
# FILE: app/services/matrix_loader.py
# =====================================================================
"""
Load the normalized MiSOC lifecycle workbook into task definitions.

This module parses; it does not decide applicability or call Helix.
The expected layout is documented in docs/MATRIX_SCHEMA.md.

Rules:

- Blank cells stay blank (None). Cells holding an explicit
  "unresolved" marker (TBD, Unresolved, ?, ...) are also stored as
  None and recorded on the definition's unresolved_fields.
- Nothing missing is filled in or guessed.
- Malformed rows are rejected and reported as LoadIssues with their
  sheet and row number, never silently dropped.
- Output order is workbook row order.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

from app.models.provisioning_task import (
    Lifecycle,
    ProvisioningTaskDefinition,
    parse_assignment_type,
    parse_lifecycle,
)


# =====================================================================
# ERRORS
# =====================================================================

class MatrixLoadError(Exception):
    """The workbook could not be used at all."""


class MatrixNotFoundError(MatrixLoadError):
    pass


class MatrixSchemaError(MatrixLoadError):
    pass


# =====================================================================
# SCHEMA
# =====================================================================

TASK_SHEET_NAMES = ("Lifecycle", "Lifecycle Matrix", "Tasks", "Matrix")
REVIEW_SHEET_NAMES = ("Review",)
TOOLS_SHEET_NAMES = ("Tools", "Tool Owners", "MiSOC Tools")

# canonical column -> accepted normalized header spellings
TASK_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "resource_key": ("resource_key", "tool_key", "key"),
    "resource_name": (
        "resource_name", "resource", "tool", "resource_tool",
        "tool_name", "system",
    ),
    "lifecycle": ("lifecycle", "lifecycle_action", "action"),
    "task_name": ("task_name", "task", "task_text"),
    "notes": ("notes", "instructions", "notes_instructions"),
    "sequence": ("sequence", "seq", "order"),
    "assignment_type": ("assignment_type",),
    "assignee_name": (
        "assignee_name", "named_assignee", "assignee",
        "support_assignee",
    ),
    "assignee_login": (
        "assignee_login", "assignee_login_id", "login", "login_id",
    ),
    "support_company": ("support_company", "company"),
    "support_organization": (
        "support_organization", "support_org", "organization",
    ),
    "support_group": ("support_group", "group", "assignee_group"),
    "tool_owner": ("tool_owner", "owner"),
    "applicability": ("applicability",),
    "source_reference": (
        "source_reference", "source", "reference", "source_ref",
    ),
    "enabled": ("enabled", "active"),
}

REQUIRED_TASK_COLUMNS = (
    "resource_key",
    "lifecycle",
    "task_name",
    "assignment_type",
    "support_company",
    "support_organization",
    "support_group",
)

REVIEW_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "resource_key": ("resource_key", "tool_key", "key"),
    "lifecycle": ("lifecycle", "lifecycle_action", "action"),
    "field": ("field", "item", "column"),
    "issue": ("issue", "note", "notes", "detail", "description"),
    "status": ("status",),
}

REQUIRED_REVIEW_COLUMNS = ("resource_key",)

TOOLS_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "resource_key": ("resource_key", "tool_key", "key"),
    "resource_name": (
        "resource_name", "resource", "tool", "tool_name", "system",
    ),
    "tool_owner": ("tool_owner", "owner"),
    "notes": ("notes",),
}

REQUIRED_TOOLS_COLUMNS = ("resource_key",)

# Cell text that means "someone still has to decide this".
UNRESOLVED_MARKERS = frozenset({
    "tbd", "tbc", "unresolved", "unknown", "review", "needs review",
    "?", "??", "???", "pending", "unconfirmed",
})

REVIEW_CLOSED_STATUSES = frozenset({"resolved", "closed", "done"})

_TRUE_CELLS = frozenset({"yes", "y", "true", "1", "enabled", "active"})
_FALSE_CELLS = frozenset({"no", "n", "false", "0", "disabled", "inactive"})

APPLICABILITY_ALIASES = {
    "always": "always",
    "required": "always",
    "mandatory": "always",
    "selected": "selected",
    "optional": "selected",
    "selectable": "selected",
}


# =====================================================================
# RESULT TYPES
# =====================================================================

@dataclass
class LoadIssue:
    sheet: str
    row: int
    message: str
    resource_key: Optional[str] = None
    lifecycle: Optional[Lifecycle] = None
    # True when the row's lifecycle could not be determined.
    lifecycle_unknown: bool = False

    def __str__(self) -> str:
        return f"{self.sheet}!row {self.row}: {self.message}"


@dataclass
class ReviewItem:
    resource_key: str
    # None means the review note applies to every lifecycle.
    lifecycle: Optional[Lifecycle]
    field: Optional[str]
    issue: Optional[str]
    status: Optional[str]
    source_row: int

    def applies_to(self, resource_key: str, lifecycle: Lifecycle) -> bool:
        return self.resource_key == resource_key and (
            self.lifecycle is None or self.lifecycle is lifecycle
        )

    def describe(self) -> str:
        parts = []
        if self.field:
            parts.append(self.field)
        if self.issue:
            parts.append(self.issue)
        return ": ".join(parts) if parts else "open review item"


@dataclass
class ToolInfo:
    resource_key: str
    resource_name: Optional[str]
    tool_owner: Optional[str]
    notes: Optional[str]


@dataclass
class MatrixData:
    source: str
    definitions: List[ProvisioningTaskDefinition] = field(
        default_factory=list
    )
    review_items: List[ReviewItem] = field(default_factory=list)
    tools: Dict[str, ToolInfo] = field(default_factory=dict)
    issues: List[LoadIssue] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    has_review_sheet: bool = False

    def for_lifecycle(
        self, lifecycle: Lifecycle
    ) -> List[ProvisioningTaskDefinition]:
        return [d for d in self.definitions if d.lifecycle is lifecycle]

    def resource_choices(
        self, lifecycle: Optional[Lifecycle] = None
    ) -> List[Tuple[str, str]]:
        """(resource_key, display name) in first-seen order."""

        seen: Dict[str, str] = {}
        for definition in self.definitions:
            if lifecycle is not None and definition.lifecycle is not lifecycle:
                continue
            if definition.resource_key in seen:
                continue
            name = definition.resource_name
            tool = self.tools.get(definition.resource_key)
            if not name and tool and tool.resource_name:
                name = tool.resource_name
            seen[definition.resource_key] = name or definition.resource_key
        return list(seen.items())


# =====================================================================
# CELL NORMALIZATION
# =====================================================================

def normalize_header(value: Any) -> str:
    text = "" if value is None else str(value)
    text = re.sub(r"[^0-9a-zA-Z]+", "_", text.strip().lower())
    return text.strip("_")


def normalize_resource_key(value: str) -> str:
    return " ".join(value.strip().split()).lower()


def _cell_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).replace("\r\n", "\n").strip()
    return text or None


def is_unresolved_marker(text: Optional[str]) -> bool:
    return (
        text is not None
        and " ".join(text.lower().split()) in UNRESOLVED_MARKERS
    )


# =====================================================================
# LOADER
# =====================================================================

class MatrixLoader:
    def __init__(
        self,
        path: Union[str, Path],
        task_sheet: Optional[str] = None,
    ) -> None:
        self.path = Path(path)
        self.task_sheet = task_sheet

    def load(self) -> MatrixData:
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover
            raise MatrixLoadError(
                "openpyxl is required to read the matrix workbook."
            ) from exc

        if not self.path.exists():
            raise MatrixNotFoundError(
                f"Matrix workbook not found: {self.path}"
            )

        try:
            workbook = load_workbook(
                self.path, read_only=True, data_only=True
            )
        except Exception as exc:
            raise MatrixLoadError(
                f"Could not open matrix workbook {self.path}: {exc}"
            ) from exc

        try:
            return self._load_workbook(workbook)
        finally:
            workbook.close()

    # -----------------------------------------------------------------

    def _load_workbook(self, workbook) -> MatrixData:
        data = MatrixData(source=str(self.path))

        task_sheet = self._find_sheet(
            workbook,
            (self.task_sheet,) if self.task_sheet else TASK_SHEET_NAMES,
        )
        if task_sheet is None:
            wanted = self.task_sheet or " / ".join(TASK_SHEET_NAMES)
            raise MatrixSchemaError(
                f"Matrix workbook has no task sheet named {wanted}. "
                f"Sheets present: {', '.join(workbook.sheetnames)}"
            )
        self._load_tasks(task_sheet, data)

        review_sheet = self._find_sheet(workbook, REVIEW_SHEET_NAMES)
        if review_sheet is None:
            data.warnings.append(
                "Matrix workbook has no Review sheet; no review items "
                "were loaded."
            )
        else:
            data.has_review_sheet = True
            self._load_review(review_sheet, data)

        tools_sheet = self._find_sheet(workbook, TOOLS_SHEET_NAMES)
        if tools_sheet is not None:
            self._load_tools(tools_sheet, data)

        return data

    @staticmethod
    def _find_sheet(workbook, names: Iterable[Optional[str]]):
        by_lower = {name.strip().lower(): name for name in workbook.sheetnames}
        for name in names:
            if not name:
                continue
            actual = by_lower.get(name.strip().lower())
            if actual is not None:
                return workbook[actual]
        return None

    @staticmethod
    def _read_rows(sheet) -> Tuple[int, List[Any], List[Tuple[int, tuple]]]:
        """
        Returns (header_row_number, header_cells, [(row_number, cells)]).
        The header is the first non-empty row.
        """

        header_row = 0
        header: List[Any] = []
        rows: List[Tuple[int, tuple]] = []
        for index, cells in enumerate(
            sheet.iter_rows(values_only=True), start=1
        ):
            if not header:
                if any(_cell_text(c) for c in cells):
                    header_row = index
                    header = list(cells)
                continue
            rows.append((index, cells))
        return header_row, header, rows

    @staticmethod
    def _map_columns(
        sheet_title: str,
        header: List[Any],
        spec: Dict[str, Tuple[str, ...]],
        required: Iterable[str],
    ) -> Dict[str, int]:
        normalized = [normalize_header(h) for h in header]
        mapping: Dict[str, int] = {}
        for canonical, aliases in spec.items():
            for alias in aliases:
                if alias in normalized:
                    mapping[canonical] = normalized.index(alias)
                    break

        missing = [c for c in required if c not in mapping]
        if missing:
            raise MatrixSchemaError(
                f"Sheet '{sheet_title}' is missing required column(s): "
                f"{', '.join(missing)}. Found headers: "
                f"{', '.join(str(h) for h in header if h is not None)}"
            )
        return mapping

    # -----------------------------------------------------------------
    # TASK ROWS
    # -----------------------------------------------------------------

    def _load_tasks(self, sheet, data: MatrixData) -> None:
        _, header, rows = self._read_rows(sheet)
        if not header:
            raise MatrixSchemaError(f"Sheet '{sheet.title}' is empty.")

        columns = self._map_columns(
            sheet.title, header, TASK_COLUMNS, REQUIRED_TASK_COLUMNS
        )

        for row_number, cells in rows:
            raw = {
                name: _cell_text(cells[index]) if index < len(cells) else None
                for name, index in columns.items()
            }
            if not any(raw.values()):
                continue
            definition = self._parse_task_row(
                sheet.title, row_number, raw, data
            )
            if definition is not None:
                data.definitions.append(definition)

    def _parse_task_row(
        self,
        sheet_title: str,
        row_number: int,
        raw: Dict[str, Optional[str]],
        data: MatrixData,
    ) -> Optional[ProvisioningTaskDefinition]:
        unresolved: List[str] = []

        def take(name: str) -> Optional[str]:
            value = raw.get(name)
            if is_unresolved_marker(value):
                unresolved.append(name)
                return None
            return value

        def reject(message: str, **context) -> None:
            data.issues.append(
                LoadIssue(sheet_title, row_number, message, **context)
            )

        resource_key_text = take("resource_key")
        lifecycle_text = raw.get("lifecycle")
        lifecycle = parse_lifecycle(lifecycle_text)

        resource_key = (
            normalize_resource_key(resource_key_text)
            if resource_key_text
            else None
        )

        if resource_key is None:
            reject(
                "row has no resource_key",
                lifecycle=lifecycle,
                lifecycle_unknown=lifecycle is None,
            )
            return None

        if lifecycle is None:
            reject(
                f"invalid lifecycle {lifecycle_text!r} "
                "(expected onboard or offboard)",
                resource_key=resource_key,
                lifecycle_unknown=True,
            )
            return None

        task_name = take("task_name")
        if not task_name:
            reject(
                "row has no task text",
                resource_key=resource_key,
                lifecycle=lifecycle,
            )
            return None

        sequence: Optional[int] = None
        sequence_text = take("sequence")
        if sequence_text is not None:
            try:
                number = float(sequence_text)
            except ValueError:
                number = None
            if number is not None and number.is_integer():
                sequence = int(number)
            else:
                reject(
                    f"invalid sequence {sequence_text!r}",
                    resource_key=resource_key,
                    lifecycle=lifecycle,
                )
                return None

        enabled = True
        enabled_text = raw.get("enabled")
        if enabled_text is not None:
            lowered = enabled_text.strip().lower()
            if lowered in _TRUE_CELLS:
                enabled = True
            elif lowered in _FALSE_CELLS:
                enabled = False
            else:
                reject(
                    f"invalid enabled value {enabled_text!r}",
                    resource_key=resource_key,
                    lifecycle=lifecycle,
                )
                return None

        applicability: Optional[str] = None
        applicability_text = take("applicability")
        if applicability_text is not None:
            applicability = APPLICABILITY_ALIASES.get(
                applicability_text.strip().lower()
            )
            if applicability is None:
                reject(
                    f"invalid applicability {applicability_text!r} "
                    "(expected always or selected)",
                    resource_key=resource_key,
                    lifecycle=lifecycle,
                )
                return None

        assignment_type = None
        assignment_text = take("assignment_type")
        if assignment_text is not None:
            assignment_type = parse_assignment_type(assignment_text)
            if assignment_type is None:
                unresolved.append(
                    f"assignment_type (unrecognized: {assignment_text!r})"
                )

        return ProvisioningTaskDefinition(
            resource_key=resource_key,
            lifecycle=lifecycle,
            task_name=task_name,
            resource_name=take("resource_name"),
            notes=take("notes") or "",
            sequence=sequence,
            assignment_type=assignment_type,
            assignee_name=take("assignee_name"),
            assignee_login=take("assignee_login"),
            support_company=take("support_company"),
            support_organization=take("support_organization"),
            support_group=take("support_group"),
            tool_owner=take("tool_owner"),
            applicability=applicability,
            source_reference=take("source_reference"),
            enabled=enabled,
            unresolved_fields=unresolved,
            source_sheet=sheet_title,
            source_row=row_number,
        )

    # -----------------------------------------------------------------
    # REVIEW ROWS
    # -----------------------------------------------------------------

    def _load_review(self, sheet, data: MatrixData) -> None:
        _, header, rows = self._read_rows(sheet)
        if not header:
            return

        columns = self._map_columns(
            sheet.title, header, REVIEW_COLUMNS, REQUIRED_REVIEW_COLUMNS
        )

        for row_number, cells in rows:
            raw = {
                name: _cell_text(cells[index]) if index < len(cells) else None
                for name, index in columns.items()
            }
            if not any(raw.values()):
                continue

            status = raw.get("status")
            if status and status.strip().lower() in REVIEW_CLOSED_STATUSES:
                continue

            resource_key_text = raw.get("resource_key")
            if not resource_key_text:
                data.issues.append(
                    LoadIssue(
                        sheet.title,
                        row_number,
                        "review row has no resource_key",
                        lifecycle_unknown=True,
                    )
                )
                continue

            lifecycle_text = raw.get("lifecycle")
            lifecycle = parse_lifecycle(lifecycle_text)
            resource_key = normalize_resource_key(resource_key_text)
            if lifecycle_text and lifecycle is None:
                data.issues.append(
                    LoadIssue(
                        sheet.title,
                        row_number,
                        f"review row has invalid lifecycle "
                        f"{lifecycle_text!r}",
                        resource_key=resource_key,
                        lifecycle_unknown=True,
                    )
                )
                continue

            data.review_items.append(
                ReviewItem(
                    resource_key=resource_key,
                    lifecycle=lifecycle,
                    field=raw.get("field"),
                    issue=raw.get("issue"),
                    status=status,
                    source_row=row_number,
                )
            )

    # -----------------------------------------------------------------
    # TOOL OWNER ROWS
    # -----------------------------------------------------------------

    def _load_tools(self, sheet, data: MatrixData) -> None:
        _, header, rows = self._read_rows(sheet)
        if not header:
            return

        try:
            columns = self._map_columns(
                sheet.title, header, TOOLS_COLUMNS, REQUIRED_TOOLS_COLUMNS
            )
        except MatrixSchemaError as exc:
            # Tool-owner data is informational; do not block loading.
            data.warnings.append(str(exc))
            return

        for row_number, cells in rows:
            raw = {
                name: _cell_text(cells[index]) if index < len(cells) else None
                for name, index in columns.items()
            }
            key_text = raw.get("resource_key")
            if not key_text:
                continue
            key = normalize_resource_key(key_text)
            data.tools[key] = ToolInfo(
                resource_key=key,
                resource_name=raw.get("resource_name"),
                tool_owner=raw.get("tool_owner"),
                notes=raw.get("notes"),
            )


def load_matrix(
    path: Union[str, Path], task_sheet: Optional[str] = None
) -> MatrixData:
    return MatrixLoader(path, task_sheet=task_sheet).load()


def load_task_definitions(
    path: Union[str, Path], task_sheet: Optional[str] = None
) -> List[ProvisioningTaskDefinition]:
    return load_matrix(path, task_sheet=task_sheet).definitions
