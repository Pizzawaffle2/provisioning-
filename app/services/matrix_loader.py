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
TOOLS_SHEET_NAMES = ("Tool Owners", "Tools", "MiSOC Tools")

# The header may sit below title/description rows; it is the row, among
# the first few non-empty ones, that names the most known columns.
HEADER_SEARCH_ROWS = 10

# canonical column -> accepted normalized header spellings
TASK_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "task_id": ("task_id", "record_id"),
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
        "assignee_organization",
    ),
    "support_group": ("support_group", "group", "assignee_group"),
    "tool_owner": ("tool_owner", "owner"),
    "responsible_agency": ("responsible_agency",),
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

# A Review row may point at a task (task_id), a resource
# (resource_key [+ lifecycle]), a tool (tool_id), or nothing (a
# workbook-wide item).
REVIEW_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "task_id": ("task_id", "record_id"),
    "resource_key": ("resource_key", "tool_key", "key"),
    "tool_id": ("tool_id",),
    "lifecycle": ("lifecycle", "lifecycle_action"),
    "field": ("field", "item", "column"),
    "issue": ("issue", "note", "notes", "detail", "description"),
    "current_value": ("current_value",),
    "action": ("action", "action_required"),
    "status": ("status", "review_status"),
    "source_reference": ("source_reference", "source_ref", "source"),
}

REQUIRED_REVIEW_COLUMNS = ("issue",)

TOOLS_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "tool_id": ("tool_id", "resource_key", "tool_key", "key"),
    "tool_name": (
        "tool_name", "resource_name", "resource", "tool", "system",
    ),
    "owner_type": ("owner_type",),
    "owner_name": ("owner_name", "tool_owner", "owner"),
    "notes": ("notes", "review_notes"),
}

REQUIRED_TOOLS_COLUMNS = ("tool_id",)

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
    resource_key: Optional[str]
    # None means the review note applies to every lifecycle.
    lifecycle: Optional[Lifecycle]
    field: Optional[str]
    issue: Optional[str]
    status: Optional[str]
    source_row: int
    task_id: Optional[str] = None
    tool_id: Optional[str] = None
    current_value: Optional[str] = None
    action: Optional[str] = None
    source_reference: Optional[str] = None

    @property
    def targets_task(self) -> bool:
        return bool(self.task_id or self.resource_key)

    def applies_to(self, resource_key: str, lifecycle: Lifecycle) -> bool:
        return self.resource_key == resource_key and (
            self.lifecycle is None or self.lifecycle is lifecycle
        )

    def applies_to_definition(
        self, definition: ProvisioningTaskDefinition
    ) -> bool:
        if self.task_id:
            return (
                definition.task_id is not None
                and definition.task_id.lower() == self.task_id.lower()
            )
        if self.resource_key:
            return self.applies_to(
                definition.resource_key, definition.lifecycle
            )
        return False

    @property
    def target_label(self) -> str:
        if self.task_id:
            return self.task_id
        if self.resource_key:
            return self.resource_key
        if self.tool_id:
            return self.tool_id
        return "workbook"

    def describe(self) -> str:
        parts = []
        if self.field:
            parts.append(self.field)
        if self.issue:
            parts.append(self.issue)
        text = ": ".join(parts) if parts else "open review item"
        if self.current_value:
            text += f" (current: {self.current_value})"
        return text


@dataclass
class ToolInfo:
    tool_id: str
    tool_name: Optional[str]
    owner_type: Optional[str]
    owner_name: Optional[str]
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

    @property
    def general_review_items(self) -> List[ReviewItem]:
        """Open items about tools or the workbook rather than a task."""

        return [i for i in self.review_items if not i.targets_task]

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
        if self.path.suffix.lower() == ".csv":
            return self._load_csv()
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

    def _load_csv(self) -> MatrixData:
        """
        A CSV holds the task sheet only (one table, same columns).
        Review and Tools data stay in the workbook form.
        """

        import csv

        if not self.path.exists():
            raise MatrixNotFoundError(
                f"Matrix workbook not found: {self.path}"
            )
        try:
            with open(
                self.path, newline="", encoding="utf-8-sig"
            ) as handle:
                rows = [tuple(row) for row in csv.reader(handle)]
        except OSError as exc:
            raise MatrixLoadError(
                f"Could not open matrix CSV {self.path}: {exc}"
            ) from exc

        data = MatrixData(source=str(self.path))
        self._load_tasks(_CsvSheet(self.task_sheet or "CSV", rows), data)
        data.warnings.append(
            "CSV matrix: no Review sheet; no review items were loaded."
        )
        return data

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
    def _read_rows(
        sheet, spec: Dict[str, Tuple[str, ...]]
    ) -> Tuple[int, List[Any], List[Tuple[int, tuple]]]:
        """
        Returns (header_row_number, header_cells, [(row_number, cells)]).

        Title or description rows above the header are skipped: the
        header is whichever of the first HEADER_SEARCH_ROWS non-empty
        rows names the most known columns (the first non-empty row when
        none does, so a missing-column error still names what was found).
        """

        all_rows = [
            (index, cells)
            for index, cells in enumerate(
                sheet.iter_rows(values_only=True), start=1
            )
        ]
        non_empty = [
            (index, cells)
            for index, cells in all_rows
            if any(_cell_text(c) for c in cells)
        ]
        if not non_empty:
            return 0, [], []

        known = {alias for aliases in spec.values() for alias in aliases}

        def score(cells) -> int:
            return len({normalize_header(c) for c in cells} & known)

        candidates = non_empty[:HEADER_SEARCH_ROWS]
        best_index, best_cells = max(
            candidates, key=lambda item: (score(item[1]), -item[0])
        )
        if score(best_cells) == 0:
            best_index, best_cells = non_empty[0]

        rows = [(i, c) for i, c in all_rows if i > best_index]
        return best_index, list(best_cells), rows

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
        _, header, rows = self._read_rows(sheet, TASK_COLUMNS)
        if not header:
            raise MatrixSchemaError(f"Sheet '{sheet.title}' is empty.")

        columns = self._map_columns(
            sheet.title, header, TASK_COLUMNS, REQUIRED_TASK_COLUMNS
        )

        seen_task_ids: Dict[str, int] = {}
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
            if definition is None:
                continue
            if definition.task_id:
                key = definition.task_id.lower()
                if key in seen_task_ids:
                    data.issues.append(
                        LoadIssue(
                            sheet.title,
                            row_number,
                            f"duplicate task_id {definition.task_id!r} "
                            f"(first used at row {seen_task_ids[key]})",
                            resource_key=definition.resource_key,
                            lifecycle=definition.lifecycle,
                        )
                    )
                    continue
                seen_task_ids[key] = row_number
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
            task_id=take("task_id"),
            responsible_agency=take("responsible_agency"),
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
        _, header, rows = self._read_rows(sheet, REVIEW_COLUMNS)
        if not header:
            return

        columns = self._map_columns(
            sheet.title, header, REVIEW_COLUMNS, REQUIRED_REVIEW_COLUMNS
        )
        known_task_ids = {
            d.task_id.lower() for d in data.definitions if d.task_id
        }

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

            lifecycle_text = raw.get("lifecycle")
            lifecycle = parse_lifecycle(lifecycle_text)
            resource_key_text = raw.get("resource_key")
            resource_key = (
                normalize_resource_key(resource_key_text)
                if resource_key_text
                else None
            )
            task_id = raw.get("task_id")

            def reject(message: str) -> None:
                data.issues.append(
                    LoadIssue(
                        sheet.title,
                        row_number,
                        message,
                        resource_key=resource_key,
                        lifecycle_unknown=True,
                    )
                )

            if lifecycle_text and lifecycle is None:
                reject(f"review row has invalid lifecycle {lifecycle_text!r}")
                continue

            if task_id and task_id.lower() not in known_task_ids:
                # A typo here would silently unblock a task.
                reject(f"review row names unknown task_id {task_id!r}")
                continue

            data.review_items.append(
                ReviewItem(
                    resource_key=resource_key,
                    lifecycle=lifecycle,
                    field=raw.get("field"),
                    issue=raw.get("issue"),
                    status=status,
                    source_row=row_number,
                    task_id=task_id,
                    tool_id=raw.get("tool_id"),
                    current_value=raw.get("current_value"),
                    action=raw.get("action"),
                    source_reference=raw.get("source_reference"),
                )
            )

    # -----------------------------------------------------------------
    # TOOL OWNER ROWS
    # -----------------------------------------------------------------

    def _load_tools(self, sheet, data: MatrixData) -> None:
        _, header, rows = self._read_rows(sheet, TOOLS_COLUMNS)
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

        for _row_number, cells in rows:
            raw = {
                name: _cell_text(cells[index]) if index < len(cells) else None
                for name, index in columns.items()
            }
            tool_id = raw.get("tool_id")
            if not tool_id:
                continue
            data.tools[tool_id] = ToolInfo(
                tool_id=tool_id,
                tool_name=raw.get("tool_name"),
                owner_type=raw.get("owner_type"),
                owner_name=raw.get("owner_name"),
                notes=raw.get("notes"),
            )


class _CsvSheet:
    """Just enough of a worksheet for _read_rows: title + iter_rows."""

    def __init__(self, title: str, rows: List[tuple]) -> None:
        self.title = title
        self._rows = rows

    def iter_rows(self, values_only: bool = True):
        return iter(self._rows)


def export_task_sheet_csv(
    source: Union[str, Path],
    target: Union[str, Path],
    task_sheet: Optional[str] = None,
) -> int:
    """
    Write the workbook's task sheet to a CSV, cells verbatim (TBD
    markers, disabled rows and all), and return the data row count.
    """

    import csv

    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise MatrixLoadError(
            "openpyxl is required to read the matrix workbook."
        ) from exc

    source = Path(source)
    if not source.exists():
        raise MatrixNotFoundError(f"Matrix workbook not found: {source}")
    try:
        workbook = load_workbook(source, read_only=True, data_only=True)
    except Exception as exc:
        raise MatrixLoadError(
            f"Could not open matrix workbook {source}: {exc}"
        ) from exc

    try:
        sheet = MatrixLoader._find_sheet(
            workbook, (task_sheet,) if task_sheet else TASK_SHEET_NAMES
        )
        if sheet is None:
            wanted = task_sheet or " / ".join(TASK_SHEET_NAMES)
            raise MatrixSchemaError(
                f"Matrix workbook has no task sheet named {wanted}."
            )
        _, header, rows = MatrixLoader._read_rows(sheet, TASK_COLUMNS)
        if not header:
            raise MatrixSchemaError(f"Sheet '{sheet.title}' is empty.")
        count = 0
        with open(target, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow([_cell_text(c) or "" for c in header])
            for _row_number, cells in rows:
                values = [_cell_text(c) or "" for c in cells]
                if not any(values):
                    continue
                writer.writerow(values)
                count += 1
    finally:
        workbook.close()
    return count


def load_matrix(
    path: Union[str, Path], task_sheet: Optional[str] = None
) -> MatrixData:
    return MatrixLoader(path, task_sheet=task_sheet).load()


def load_task_definitions(
    path: Union[str, Path], task_sheet: Optional[str] = None
) -> List[ProvisioningTaskDefinition]:
    return load_matrix(path, task_sheet=task_sheet).definitions
