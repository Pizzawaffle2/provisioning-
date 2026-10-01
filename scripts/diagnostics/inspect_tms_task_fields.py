# =====================================================================
# FILE: scripts/diagnostics/inspect_tms_task_fields.py
# =====================================================================
"""
READ-ONLY inspection of one existing TMS:Task record, to find the
individual-assignee field names (live test checklist item 3).

Assign a task to a person by hand in Smart IT first, then run:

    python -m scripts.diagnostics.inspect_tms_task_fields TAS000000123456 \\
        --login rearickm --name "Moniqua Rearick"

The script prints every non-empty field on that task, lists empty
fields with "assign" in the name (so their names show even on a
group-only task), and marks the
fields whose value equals the given login or name. Those are the
candidates for TMS_ASSIGNEE_LOGIN_FIELD and TMS_ASSIGNEE_NAME_FIELD.
Nothing is created or modified.
"""

import argparse
import getpass
import sys
from typing import Dict, List, Optional
from urllib.parse import quote

import requests

from app.helix.helix import build_headers, get_jwt_token, logout
from config.settings import Settings, load_dotenv_if_present


# =====================================================================
# CONFIGURATION
# =====================================================================

FORM_NAME = "TMS:Task"

TASK_ID_FIELD = "Task ID"


# =====================================================================
# HELPERS
# =====================================================================

def matching_fields(values: Dict, needle: Optional[str]) -> List[str]:
    """Field names whose value equals needle, ignoring case/whitespace."""

    if not needle:
        return []

    target = needle.strip().lower()

    return sorted(
        name
        for name, value in values.items()
        if isinstance(value, str) and value.strip().lower() == target
    )


def is_assignee_field(name: str) -> bool:
    return "assign" in name.lower()


def fetch_task(
    base_url: str,
    token: str,
    task_id: str,
    verify_ssl: bool,
) -> List[Dict]:
    """GET TMS:Task entries with the given Task ID. Read-only."""

    url = (
        f"{base_url.rstrip('/')}/api/arsys/v1/entry/"
        f"{quote(FORM_NAME, safe=':')}"
    )

    qualification = (
        f"'{TASK_ID_FIELD}' = \"" + task_id.replace('"', '""') + '"'
    )

    response = requests.get(
        url,
        headers=build_headers(token),
        params={"q": qualification},
        verify=verify_ssl,
        timeout=30,
    )

    if not response.ok:
        raise RuntimeError(
            f"HTTP {response.status_code}: {response.text[:500]}"
        )

    return [
        entry.get("values", {})
        for entry in response.json().get("entries", [])
    ]


# =====================================================================
# MAIN
# =====================================================================

def main(argv: Optional[List[str]] = None) -> int:
    load_dotenv_if_present()
    settings = Settings.from_env()

    parser = argparse.ArgumentParser(
        description="Read-only TMS:Task field inspection."
    )
    parser.add_argument("task_id", help="TAS number of an existing task.")
    parser.add_argument("--login", help="Assignee login set in Smart IT.")
    parser.add_argument("--name", help="Assignee full name set in Smart IT.")
    args = parser.parse_args(argv)

    print()
    print("MiSOC Provisioning")
    print("TMS:Task Field Inspection")
    print("=========================")
    print()
    print("READ-ONLY OPERATION: one TMS:Task record is retrieved.")
    print()

    password = settings.helix_password or getpass.getpass("Helix password: ")

    token = get_jwt_token(
        settings.helix_base_url,
        settings.helix_username,
        password,
        verify_ssl=settings.helix_verify_ssl,
    )

    try:
        entries = fetch_task(
            settings.helix_base_url,
            token,
            args.task_id,
            settings.helix_verify_ssl,
        )
    finally:
        logout(
            settings.helix_base_url,
            token,
            verify_ssl=settings.helix_verify_ssl,
        )

    if len(entries) != 1:
        print(f"Expected 1 task for {args.task_id}, found {len(entries)}.")
        return 1

    values = entries[0]
    login_fields = matching_fields(values, args.login)
    name_fields = matching_fields(values, args.name)

    print(f"Task {args.task_id}: non-empty fields, plus empty assignee fields")
    print("-" * 40)

    for name in sorted(values):
        value = values[name]
        empty = value in (None, "")
        if empty and not is_assignee_field(name):
            continue
        marks = []
        if name in login_fields:
            marks.append("LOGIN")
        if name in name_fields:
            marks.append("NAME")
        if is_assignee_field(name):
            marks.append("assign")
        flag = f"  <-- {', '.join(marks)}" if marks else ""
        shown = "(empty)" if empty else value
        print(f"{name}: {shown}{flag}")

    print()
    print(f"Fields equal to login {args.login!r}: {login_fields or 'none'}")
    print(f"Fields equal to name  {args.name!r}: {name_fields or 'none'}")
    print()
    print(
        "Pick the writable assignee fields (not audit fields such as "
        "Submitter or Last Modified By), set TMS_ASSIGNEE_LOGIN_FIELD and "
        "TMS_ASSIGNEE_NAME_FIELD in .env, then do one controlled "
        "person-assigned task."
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())
