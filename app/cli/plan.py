# =====================================================================
# FILE: app/cli/plan.py
# =====================================================================
"""
Dry-run a provisioning request from the command line. Never contacts
Helix. With --execute-fake the plan is also run against the in-memory
FakeHelixClient to show what the executor would do.

Example:

    python -m app.cli.plan --matrix config/Matrix.xlsx \\
        --lifecycle onboard --first Jane --last Doe --username doej \\
        --email doej@michigan.gov --manager "John Smith"

Exit status: 0 when validation passes, 1 when it fails, 2 when the
matrix cannot be loaded.
"""

import argparse
import sys
from typing import List, Optional

from app.helix.client import FakeHelixClient
from app.models.user_request import UserRequest
from app.services.executor import ProvisioningExecutor
from app.services.matrix_loader import MatrixLoadError, load_matrix
from app.services.planner import ProvisioningPlanner
from app.services.provisioning import PersonAssignmentFields
from app.services.reporting import format_execution, format_plan
from config.settings import Settings, load_dotenv_if_present


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="MiSOC provisioning dry run (no Helix access)."
    )
    parser.add_argument("--matrix", help="Path to the normalized workbook.")
    parser.add_argument("--sheet", help="Task sheet name override.")
    parser.add_argument(
        "--lifecycle", required=True, help="onboard or offboard"
    )
    parser.add_argument("--first", required=True, dest="first_name")
    parser.add_argument("--last", required=True, dest="last_name")
    parser.add_argument("--username", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--manager", required=True, dest="manager_name")
    parser.add_argument(
        "--tools",
        default="",
        help="Comma-separated resource keys. Omit for all resources.",
    )
    parser.add_argument("--notes", default="")
    parser.add_argument(
        "--execute-fake",
        action="store_true",
        help="Also run the plan against the offline FakeHelixClient.",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    load_dotenv_if_present()
    settings = Settings.from_env()
    args = build_parser().parse_args(argv)

    matrix_path = args.matrix or settings.matrix_path
    if not matrix_path:
        print("No matrix given. Pass --matrix or set MATRIX_PATH.")
        return 2

    try:
        matrix = load_matrix(matrix_path, task_sheet=args.sheet)
    except MatrixLoadError as exc:
        print(f"Matrix could not be loaded: {exc}")
        return 2

    request = UserRequest(
        first_name=args.first_name,
        last_name=args.last_name,
        username=args.username,
        email=args.email,
        manager_name=args.manager_name,
        request_type=args.lifecycle,
        requested_tools=[t.strip() for t in args.tools.split(",") if t.strip()],
        notes=args.notes,
    )

    plan = ProvisioningPlanner(
        matrix,
        person_assignment_supported=settings.person_assignment_supported,
    ).plan(request)
    print(format_plan(plan))

    if args.execute_fake and plan.is_valid:
        person_fields = None
        if settings.person_assignment_supported:
            person_fields = PersonAssignmentFields(
                settings.tms_assignee_name_field,
                settings.tms_assignee_login_field,
            )
        result = ProvisioningExecutor(
            FakeHelixClient(), person_fields=person_fields
        ).execute(plan)
        print()
        print("FAKE EXECUTION (no Helix calls were made)")
        print("=========================================")
        print(format_execution(result))

    return 0 if plan.is_valid else 1


if __name__ == "__main__":
    sys.exit(main())
