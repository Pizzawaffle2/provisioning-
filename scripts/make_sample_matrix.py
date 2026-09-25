"""
Write a SYNTHETIC matrix workbook for local UI/CLI development.

    python -m scripts.make_sample_matrix var/sample_matrix.xlsx

The rows are placeholders that follow docs/MATRIX_SCHEMA.md. They are
not MiSOC lifecycle data and must never be used for real requests.
Point MATRIX_PATH at the real normalized workbook for that.
"""

import sys
from pathlib import Path

from openpyxl import Workbook

DTMB = "Dept of Technology Management and Budget"

HEADER = [
    "Resource Key", "Resource", "Lifecycle", "Task", "Notes", "Sequence",
    "Assignment Type", "Assignee Name", "Assignee Login",
    "Support Company", "Support Organization", "Support Group",
    "Tool Owner", "Applicability", "Source Reference", "Enabled",
]

ROWS = [
    ["sample_directory", "SAMPLE Directory", "Onboard",
     "SAMPLE - create directory account for {full_name}",
     "Synthetic row.", 1, "Queue", "", "", DTMB, "CIP",
     "MCS Security Operations", "SAMPLE owner", "Always", "sample", "Yes"],
    ["sample_edr", "SAMPLE EDR Console", "Onboard",
     "SAMPLE - grant EDR console access to {username}",
     "Synthetic row.", 2, "Queue", "", "", DTMB, "CIP",
     "MCS Security Operations", "", "Selected", "sample", "Yes"],
    ["sample_siem", "SAMPLE SIEM", "Onboard",
     "SAMPLE - create SIEM analyst profile", "Synthetic row.", 3,
     "Queue", "", "", DTMB, "CIP", "TBD", "", "Selected", "sample", "Yes"],
    ["sample_directory", "SAMPLE Directory", "Offboard",
     "SAMPLE - disable directory account for {full_name}",
     "Synthetic row.", 1, "Queue", "", "", DTMB, "CIP",
     "MCS Security Operations", "SAMPLE owner", "Always", "sample", "Yes"],
    ["sample_edr", "SAMPLE EDR Console", "Offboard",
     "SAMPLE - revoke EDR console access", "Synthetic row.", 2,
     "Queue", "", "", DTMB, "CIP", "MCS Security Operations", "",
     "Selected", "sample", "Yes"],
]

REVIEW = [
    ["Resource Key", "Lifecycle", "Field", "Issue", "Status"],
    ["sample_siem", "Onboard", "Support Group",
     "SAMPLE - routing not yet confirmed", "Open"],
]

TOOLS = [
    ["Resource Key", "Tool", "Owner", "Notes"],
    ["sample_directory", "SAMPLE Directory", "SAMPLE owner", ""],
]


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    target = Path(argv[0] if argv else "var/sample_matrix.xlsx")
    target.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Lifecycle"
    sheet.append(HEADER)
    for row in ROWS:
        sheet.append(row)
    review = workbook.create_sheet("Review")
    for row in REVIEW:
        review.append(row)
    tools = workbook.create_sheet("Tools")
    for row in TOOLS:
        tools.append(row)
    workbook.save(target)
    print(f"Wrote SYNTHETIC sample matrix to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
