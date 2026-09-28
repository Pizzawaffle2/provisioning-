"""
Convert the reference MiSOC workbook into the canonical matrix format.

    python -m scripts.convert_reference_matrix \\
        config/reference/MatrixMisoc_Tools_Normalized.xlsx \\
        config/misoc_lifecycle_matrix.xlsx

The reference workbook is the source of assignment facts. This script
only reshapes it into the format documented in docs/MATRIX_SCHEMA.md.
It never fills in a value the reference does not contain: blank stays
blank, and every Review item is carried over with its status. The few
deliberate transformations are listed in CHANGES and written to the
output's About sheet.
"""

import re
import sys
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

LIFECYCLE_HEADER = [
    "task_id", "sequence", "lifecycle", "resource_key", "resource_name",
    "task_name", "notes", "assignment_type", "assignee_name",
    "assignee_login", "support_company", "support_organization",
    "support_group", "responsible_agency", "applicability", "enabled",
    "source_reference",
]

REVIEW_HEADER = [
    "task_id", "resource_key", "tool_id", "lifecycle", "field", "issue",
    "current_value", "action", "status", "source_reference",
]

TOOLS_HEADER = [
    "tool_id", "tool_name", "owner_type", "owner_name", "notes",
    "source_reference",
]

# Display names, taken from the reference onboarding task text.
RESOURCE_NAMES = {
    "misoc_tools": "MiSOC tools",
    "adm_account": "ADM account",
    "es_elevated_accounts": "ES elevated accounts",
    "building_access": "Building access (MICARP)",
    "data_center_access": "Data center access",
    "saturn_access": "Saturn access",
    "phone": "Phone",
    "laptop": "Laptop",
    "yubikey": "YubiKey",
    "rsa_token": "RSA token",
    "laptop_docking_station": "Laptop docking station",
    "monitors": "Monitors",
    "laptop_bag": "Laptop bag",
    "gigamon_support_account": "Gigamon support account",
    "firepower_support_account": "Firepower support account",
    "netwitness_support_account": "NetWitness support account",
    "cortex_support_account": "Palo Alto (XSOAR) support account",
    "google_security_support_account": "Google Security support account",
    "forcepoint_support_account": "Forcepoint support account",
    "mandiant_support_account": "Mandiant support account",
    "trellix_support_account": "Trellix support account",
    "ipcontrol_access": "IPControl access",
    "keylight_access": "Keylight access",
    "esc_portal_access": "ESC Portal access",
    "itam_access": "ITAM access",
    "cmdb_access": "CMDB access",
    "tufin_access": "Tufin access",
    "smms_access": "SMMS access",
    "dynatrace_access": "Dynatrace access",
    "entuity_access": "Entuity access",
    "rsa_groups": "RSA groups",
    "cyberark_access_and_groups": "CyberArk access and groups",
}

LIFECYCLE_VALUES = {"onboarding": "Onboard", "offboarding": "Offboard"}

EMPTY_NAME_PLACEHOLDER = '""'
NAME_TEMPLATE = "{full_name} ({username})"

CHANGES = [
    "Lifecycle values 'Onboarding'/'Offboarding' written as "
    "'Onboard'/'Offboard'.",
    "resource_key lower-cased (Cortex_support_account -> "
    "cortex_support_account).",
    "sequence set from the reference task_id number, which is the "
    "source row order. No reordering.",
    "resource_name added from the reference onboarding task text.",
    "assignment_type 'Tool list' (ONB-001, OFF-001) written as "
    "'Unresolved'; the 'Tool list' placeholders in assignee_name and "
    "responsible_agency are left blank. The original value is kept in "
    "notes. The open Review item for per-tool routing still blocks "
    "these tasks.",
    "The empty quotes \"\" in the RSA groups and CyberArk notes "
    "(where the user's name was clearly meant) replaced with "
    "{full_name} ({username}), which the planner fills in.",
    "Task-row review_notes dropped only where a Review item already "
    "covers the same task; any other review_notes become Review items.",
    "Review record_id values naming several records (e.g. "
    "'ONB-002 / OFF-002') split into one Review row per record. "
    "TOOL-* ids go to tool_id; 'Workbook' becomes a workbook-wide item. "
    "Status copied unchanged; nothing was closed.",
    "assignee_login, applicability left blank: the reference does not "
    "supply them. Person-assigned tasks stay blocked until logins are "
    "entered and the TMS:Task person fields are live-validated.",
]


def _text(value) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _norm(value) -> str:
    return re.sub(r"[^0-9a-z]+", "_", str(value or "").strip().lower()).strip("_")


def _rows_with_header(sheet) -> List[Dict[str, Optional[str]]]:
    """Rows as dicts keyed by the header row (the one with 'source_ref')."""

    rows = list(sheet.iter_rows(values_only=True))
    for index, cells in enumerate(rows):
        header = [_norm(c) for c in cells]
        if "source_ref" in header:
            result = []
            for number, row in enumerate(rows[index + 1:], start=index + 2):
                if not any(_text(c) for c in row):
                    continue
                record = {h: _text(v) for h, v in zip(header, row) if h}
                record["_row"] = number
                result.append(record)
            return result
    raise ValueError(f"No header row found on sheet {sheet.title!r}")


def _split_refs(record_id: str) -> List[str]:
    return [p.strip() for p in re.split(r"[/,;]", record_id or "") if p.strip()]


def convert(reference: Path, output: Path) -> List[str]:
    wb = load_workbook(reference, data_only=True)
    tasks = _rows_with_header(wb["Tasks"])
    review = _rows_with_header(wb["Review"])
    tools = _rows_with_header(wb["Tool Owners"])
    report: List[str] = []

    # ---- Review rows (split multi-record ids) -----------------------
    task_ids = {t["task_id"].upper() for t in tasks}
    review_out: List[List[Optional[str]]] = []
    reviewed_tasks = set()
    for item in review:
        refs = _split_refs(item.get("record_id") or "")
        targets = []
        for ref in refs:
            upper = ref.upper()
            if upper in task_ids:
                targets.append(("task", upper))
            elif upper.startswith("TOOL-"):
                targets.append(("tool", upper))
            elif upper == "WORKBOOK":
                targets.append(("workbook", None))
            else:
                raise ValueError(
                    f"Review row {item['_row']}: unknown record {ref!r}"
                )
        for kind, target in targets or [("workbook", None)]:
            if kind == "task":
                reviewed_tasks.add(target)
            review_out.append([
                target if kind == "task" else None,
                None,
                target if kind == "tool" else None,
                None,
                item.get("field"),
                item.get("issue"),
                item.get("current_value"),
                item.get("action"),
                item.get("review_status"),
                f"Reference Review!row {item['_row']}; "
                + (item.get("source_ref") or ""),
            ])

    # ---- Lifecycle rows ---------------------------------------------
    lifecycle_out: List[List] = []
    for task in tasks:
        task_id = task["task_id"].upper()
        lifecycle = LIFECYCLE_VALUES[task["lifecycle"].lower()]
        key = task["resource_key"].lower()
        if key not in RESOURCE_NAMES:
            raise ValueError(f"{task_id}: no display name for {key!r}")

        assignment = task.get("assignment_type")
        assignee = task.get("assignee_name")
        agency = task.get("responsible_agency")
        notes = task.get("notes") or ""

        if assignment and assignment.lower() == "tool list":
            assignment = "Unresolved"
            assignee = None if (assignee or "").lower() == "tool list" else assignee
            agency = None if (agency or "").lower() == "tool list" else agency
            notes = (notes + "\n" if notes else "") + (
                "Reference assignment: Tool list (see Tool Owners sheet)."
            )

        if EMPTY_NAME_PLACEHOLDER in notes:
            notes = notes.replace(EMPTY_NAME_PLACEHOLDER, NAME_TEMPLATE)
            report.append(f"{task_id}: \"\" in notes -> {NAME_TEMPLATE}")

        review_note = task.get("review_notes")
        if review_note and task_id not in reviewed_tasks:
            review_out.append([
                task_id, None, None, None, "review_notes", review_note,
                None, "Confirm and close.", "Open",
                f"Reference Tasks!row {task['_row']}",
            ])
            report.append(f"{task_id}: review_notes added as Review item")

        lifecycle_out.append([
            task_id,
            int(task_id.split("-")[1]),
            lifecycle,
            key,
            RESOURCE_NAMES[key],
            task["task_name"],
            notes or None,
            assignment,
            assignee,
            None,
            task.get("support_company"),
            task.get("assignee_organization"),
            task.get("assignee_group"),
            agency,
            None,
            "Yes",
            f"Reference Tasks!row {task['_row']}; " + (task.get("source_ref") or ""),
        ])

    tools_out = [
        [
            t["tool_id"], t.get("tool_name"), t.get("owner_type"),
            t.get("owner_name"), t.get("review_notes"),
            f"Reference Tool Owners!row {t['_row']}; " + (t.get("source_ref") or ""),
        ]
        for t in tools
    ]

    _write(output, reference, lifecycle_out, review_out, tools_out)
    report.insert(
        0,
        f"{len(lifecycle_out)} tasks, {len(review_out)} review rows, "
        f"{len(tools_out)} tools written to {output}",
    )
    return report


def _write(output, reference, lifecycle_rows, review_rows, tools_rows):
    wb = Workbook()
    about = wb.active
    about.title = "About"
    about.append(["MiSOC lifecycle matrix (canonical format)"])
    about["A1"].font = Font(bold=True, size=14)
    about.append([
        "Generated from the reference workbook "
        f"{reference.name} on {date.today().isoformat()} by "
        "scripts/convert_reference_matrix.py. Format: docs/MATRIX_SCHEMA.md."
    ])
    about.append([
        "Blank cells are unknown, not defaults. Close a Review row by "
        "setting status to Resolved after fixing or confirming it."
    ])
    about.append([])
    about.append(["Changes from the reference"])
    about["A5"].font = Font(bold=True)
    for change in CHANGES:
        about.append([f"- {change}"])
    about.column_dimensions["A"].width = 140
    for row in about.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    for title, header, rows in (
        ("Lifecycle", LIFECYCLE_HEADER, lifecycle_rows),
        ("Review", REVIEW_HEADER, review_rows),
        ("Tool Owners", TOOLS_HEADER, tools_rows),
    ):
        sheet = wb.create_sheet(title)
        sheet.append(header)
        for row in rows:
            sheet.append(row)
        for cell in sheet[1]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="DDE5F0")
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for index, name in enumerate(header, start=1):
            width = max(
                [len(name)] + [len(str(r[index - 1] or "")) for r in rows]
            )
            sheet.column_dimensions[get_column_letter(index)].width = min(
                max(width + 2, 10), 60
            )

    output.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    reference = Path(
        argv[0] if argv else "config/reference/MatrixMisoc_Tools_Normalized.xlsx"
    )
    output = Path(argv[1] if len(argv) > 1 else "config/misoc_lifecycle_matrix.xlsx")
    for line in convert(reference, output):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
