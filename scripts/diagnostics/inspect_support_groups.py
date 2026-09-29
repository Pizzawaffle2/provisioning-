# =====================================================================
# FILE: scripts/diagnostics/inspect_support_groups.py
# =====================================================================
"""
READ-ONLY check of every support group the matrix routes tasks to.

Live test checklist item 2 asks whether Helix accepts each
company / organization / group used in the matrix. Creating a live
task per group would drop tickets into other teams' queues, so this
script looks each combination up on CTM:Support Group instead and
reports whether exactly one enabled group matches, with its Support
Group ID (SGP...). A group that is not found is searched by name
alone, to show the company / organization Helix actually has it
under. Nothing is created or modified.

    python -m scripts.diagnostics.inspect_support_groups
    python -m scripts.diagnostics.inspect_support_groups --matrix PATH

Exit status: 0 when every group resolves to exactly one Enabled record, 1
otherwise, 2 when the matrix cannot be loaded.
"""

import argparse
import getpass
import sys
from collections import OrderedDict
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote

import requests

from app.helix.helix import build_headers, get_jwt_token, logout
from app.services.matrix_loader import MatrixData, MatrixLoadError, load_matrix
from config.settings import Settings, load_dotenv_if_present


# =====================================================================
# CONFIGURATION
#
# Standard ITSM field names on CTM:Support Group. If Helix rejects the
# qualification, the error names the bad field; adjust here.
# =====================================================================

FORM_NAME = "CTM:Support Group"

COMPANY_FIELD = "Company"
ORGANIZATION_FIELD = "Support Organization"
GROUP_FIELD = "Support Group Name"

# Printed for each match when present.
REPORT_FIELDS = (
    "Support Group ID",
    "Request ID",
    "Status",
    COMPANY_FIELD,
    ORGANIZATION_FIELD,
    GROUP_FIELD,
)

GroupKey = Tuple[str, str, str]


# =====================================================================
# MATRIX
# =====================================================================

def collect_groups(matrix: MatrixData) -> "OrderedDict[GroupKey, List[str]]":
    """
    Distinct (company, organization, group) triples in the matrix, in
    first-seen order, each with the task ids that route to it. Rows
    missing any of the three are skipped; the planner already reports
    them.
    """

    groups: "OrderedDict[GroupKey, List[str]]" = OrderedDict()

    for definition in matrix.definitions:

        key = (
            definition.support_company,
            definition.support_organization,
            definition.support_group,
        )

        if not all(key):
            continue

        label = definition.task_id or definition.source_location
        groups.setdefault(key, []).append(label)

    return groups


# =====================================================================
# HELIX
# =====================================================================

def _quote_value(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def build_qualification(company: str, organization: str, group: str) -> str:
    return (
        f"'{COMPANY_FIELD}' = {_quote_value(company)}"
        f" AND '{ORGANIZATION_FIELD}' = {_quote_value(organization)}"
        f" AND '{GROUP_FIELD}' = {_quote_value(group)}"
    )


def _query(
    base_url: str,
    token: str,
    qualification: str,
    verify_ssl: bool,
) -> List[Dict]:
    """GET CTM:Support Group entries matching a qualification. Read-only."""

    url = (
        f"{base_url.rstrip('/')}/api/arsys/v1/entry/"
        f"{quote(FORM_NAME, safe=':')}"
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


def lookup_group(
    base_url: str,
    token: str,
    key: GroupKey,
    verify_ssl: bool,
) -> List[Dict]:
    """Exact company / organization / group match. Read-only."""

    return _query(base_url, token, build_qualification(*key), verify_ssl)


def similar_name_qualifications(group: str) -> List[str]:
    """
    Group-name-only searches used when the exact triple is not found:
    the full name, then its last word, anywhere in the name and in any
    company or organization.
    """

    terms = [group.strip()]
    words = group.split()
    if len(words) > 1 and len(words[-1]) > 2:
        terms.append(words[-1])

    return [
        f"'{GROUP_FIELD}' LIKE {_quote_value('%' + term + '%')}"
        for term in terms
    ]


def find_similar_groups(
    base_url: str,
    token: str,
    group: str,
    verify_ssl: bool,
) -> List[Dict]:
    """Candidates for a group that did not match exactly. Read-only."""

    seen = set()
    candidates = []

    for qualification in similar_name_qualifications(group):
        for values in _query(base_url, token, qualification, verify_ssl):
            ident = (
                values.get("Support Group ID")
                or values.get("Request ID")
                or describe_match(values)
            )
            if ident not in seen:
                seen.add(ident)
                candidates.append(values)

    return candidates


def describe_match(values: Dict) -> str:
    parts = [
        f"{name}={values[name]}"
        for name in REPORT_FIELDS
        if values.get(name) not in (None, "")
    ]
    return ", ".join(parts) or "(no report fields returned)"


def is_enabled(values: Dict) -> bool:
    """Status reads 'Enabled' (or the enum value 1)."""

    status = values.get("Status")
    return status == 1 or str(status).strip().lower() in ("enabled", "1")


def classify_matches(matches: List[Dict]) -> str:
    """
    OK only when exactly one matching record is enabled. Disabled
    records sharing the same names are ignored; if none is enabled the
    route cannot be used.
    """

    if not matches:
        return "NOT FOUND"

    enabled = [m for m in matches if is_enabled(m)]

    if len(enabled) == 1:
        return "OK"
    if not enabled:
        return "NOT ENABLED"
    return "MULTIPLE"


# =====================================================================
# MAIN
# =====================================================================

def main(argv: Optional[List[str]] = None) -> int:
    load_dotenv_if_present()
    settings = Settings.from_env()

    parser = argparse.ArgumentParser(
        description="Read-only lookup of matrix support groups in Helix."
    )
    parser.add_argument("--matrix", help="Defaults to MATRIX_PATH.")
    args = parser.parse_args(argv)

    matrix_path = args.matrix or settings.matrix_path
    if not matrix_path:
        print("No matrix given. Pass --matrix or set MATRIX_PATH.")
        return 2

    try:
        matrix = load_matrix(matrix_path)
    except MatrixLoadError as exc:
        print(f"Matrix could not be loaded: {exc}")
        return 2

    groups = collect_groups(matrix)

    print()
    print("MiSOC Provisioning")
    print("Support Group Inspection")
    print("========================")
    print()
    print("READ-ONLY OPERATION: only CTM:Support Group is queried.")
    print()
    print(f"Matrix: {matrix_path}")
    print(f"Distinct groups: {len(groups)}")
    print(f"Helix endpoint: {settings.helix_base_url}")
    print(f"Authentication account: {settings.helix_username}")
    print()

    password = settings.helix_password or getpass.getpass("Helix password: ")

    token = get_jwt_token(
        settings.helix_base_url,
        settings.helix_username,
        password,
        verify_ssl=settings.helix_verify_ssl,
    )

    failures = 0

    try:
        for key, task_ids in groups.items():

            print(" / ".join(key))
            print(f"  Used by: {', '.join(task_ids)}")

            try:
                matches = lookup_group(
                    settings.helix_base_url,
                    token,
                    key,
                    settings.helix_verify_ssl,
                )
            except RuntimeError as exc:
                failures += 1
                print(f"  ERROR    {exc}")
                print()
                continue

            outcome = classify_matches(matches)

            if outcome == "OK":
                enabled = next(m for m in matches if is_enabled(m))
                print(f"  OK       {describe_match(enabled)}")
                ignored = len(matches) - 1
                if ignored:
                    print(f"           ({ignored} non-enabled record(s) ignored)")
            elif outcome == "NOT FOUND":
                failures += 1
                print("  NOT FOUND  no CTM:Support Group record matches")
                try:
                    candidates = find_similar_groups(
                        settings.helix_base_url,
                        token,
                        key[2],
                        settings.helix_verify_ssl,
                    )
                except RuntimeError as exc:
                    print(f"             similar-name search failed: {exc}")
                else:
                    if candidates:
                        print("             Groups with a similar name:")
                        for values in candidates:
                            print(f"               {describe_match(values)}")
                    else:
                        print("             No group with a similar name.")
            else:
                failures += 1
                label = (
                    "no matching record is Enabled"
                    if outcome == "NOT ENABLED"
                    else "more than one Enabled record matches"
                )
                print(f"  {outcome}  {label}:")
                for values in matches:
                    print(f"             {describe_match(values)}")
            print()

    finally:
        logout(
            settings.helix_base_url,
            token,
            verify_ssl=settings.helix_verify_ssl,
        )

    print(
        f"{len(groups) - failures} of {len(groups)} groups resolved to "
        "exactly one Enabled record."
    )

    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
