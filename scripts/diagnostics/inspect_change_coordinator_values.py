# =====================================================================
# FILE: scripts/diagnostics/inspect_change_coordinator_values.py
# =====================================================================

import getpass
import json
from urllib.parse import quote

import requests

from app.helix.helix import (
    get_jwt_token,
    build_headers,
    logout,
)


# =====================================================================
# CONFIGURATION
# =====================================================================

BASE_URL = (
    "https://somremedy-restapi.fed.onbmc.com"
)

VERIFY_SSL = True

HELIX_USERNAME = "ircma"

FORM_NAME = (
    "CHG:ChangeInterface_Create"
)


# =====================================================================
# QUERY CONFIGURATION
# =====================================================================

FIELDS = [
    "Description",
    "ASCPY",
    "ASORG",
    "ASGRP",
    "ASCHG",
    "Company3",
    "Support Organization",
    "Support Group Name",
    "Customer First Name",
    "Customer Last Name",
    "Submitter",
    "InstanceId",
]


# =====================================================================
# RETRIEVAL
# =====================================================================

def get_recent_change_interface_entries(
    headers: dict,
):
    """
    Retrieve recent CHG:ChangeInterface_Create entries.

    This is read-only.

    We specifically request the coordinator and manager-routing fields
    so we can observe the values used by existing valid records.
    """

    encoded_form_name = quote(
        FORM_NAME,
        safe=":",
    )

    url = (
        f"{BASE_URL.rstrip('/')}"
        f"/api/arsys/v1/entry/"
        f"{encoded_form_name}"
    )

    field_expression = (
        "values("
        + ",".join(FIELDS)
        + ")"
    )

    response = requests.get(
        url,
        headers=headers,
        params={
            "fields":
                field_expression,

            "limit":
                100,
        },
        verify=VERIFY_SSL,
        timeout=60,
    )

    if not response.ok:

        raise RuntimeError(
            "Change interface retrieval failed.\n"
            f"HTTP Status: {response.status_code}\n"
            f"URL: {response.url}\n"
            f"Response: {response.text}"
        )

    return response.json()


# =====================================================================
# ANALYSIS
# =====================================================================

def analyze_entries(
    data: dict,
):
    """
    Print records that contain useful Change Coordinator routing values.

    Priority is given to entries routed to MCS Security Operations.
    """

    entries = data.get(
        "entries",
        [],
    )

    print()
    print(
        f"Entries returned: {len(entries)}"
    )

    misoc_entries = []

    coordinator_entries = []

    for entry in entries:

        values = entry.get(
            "values",
            {},
        )

        asgrp = values.get(
            "ASGRP"
        )

        aschg = values.get(
            "ASCHG"
        )

        if aschg not in (
            None,
            "",
        ):

            coordinator_entries.append(
                values
            )

        if (
            asgrp
            == "MCS Security Operations"
        ):

            misoc_entries.append(
                values
            )

    # =================================================================
    # MISOC ENTRIES
    # =================================================================

    print()
    print("MCS Security Operations Entries")
    print("===============================")

    if not misoc_entries:

        print(
            "No MCS Security Operations records were found "
            "in the returned sample."
        )

    else:

        for index, values in enumerate(
            misoc_entries,
            start=1,
        ):

            print()
            print(
                f"Record {index}"
            )

            print(
                "--------"
            )

            print(
                json.dumps(
                    values,
                    indent=2,
                    default=str,
                )
            )

    # =================================================================
    # NON-EMPTY ASCHG VALUES
    # =================================================================

    print()
    print("Existing Non-Empty ASCHG Values")
    print("===============================")

    if not coordinator_entries:

        print(
            "No records with a populated ASCHG value were "
            "found in the returned sample."
        )

    else:

        seen = set()

        for values in coordinator_entries:

            aschg = values.get(
                "ASCHG"
            )

            if aschg in seen:
                continue

            seen.add(
                aschg
            )

            print()
            print(
                f"ASCHG: {repr(aschg)}"
            )

            print(
                f"ASGRP: {repr(values.get('ASGRP'))}"
            )

            print(
                f"ASORG: {repr(values.get('ASORG'))}"
            )

            print(
                f"ASCPY: {repr(values.get('ASCPY'))}"
            )

            print(
                f"Description: "
                f"{repr(values.get('Description'))}"
            )

    # =================================================================
    # ALL DISTINCT COORDINATOR VALUES
    # =================================================================

    distinct_values = sorted(
        {
            str(
                values.get("ASCHG")
            )
            for values in coordinator_entries
            if values.get("ASCHG")
            not in (
                None,
                "",
            )
        }
    )

    print()
    print("Distinct ASCHG Values")
    print("=====================")

    if distinct_values:

        for value in distinct_values:

            print(
                value
            )

    else:

        print(
            "None found."
        )


# =====================================================================
# MAIN
# =====================================================================

def main():

    print()
    print("MiSOC Provisioning")
    print("Change Coordinator Value Inspection")
    print("===================================")
    print()

    print(
        "READ-ONLY OPERATION"
    )

    print()

    print(
        "This script reads existing "
        "CHG:ChangeInterface_Create records."
    )

    print(
        "It does NOT create, modify, or delete any Helix record."
    )

    print()

    print(
        f"Helix endpoint: {BASE_URL}"
    )

    print(
        f"Authentication account: {HELIX_USERNAME}"
    )

    print()

    helix_password = getpass.getpass(
        "Helix password: "
    )

    if not helix_password:

        raise ValueError(
            "Helix password cannot be empty."
        )

    token = None

    try:

        # =============================================================
        # AUTHENTICATE
        # =============================================================

        print()
        print(
            "Authenticating to Helix..."
        )

        token = get_jwt_token(
            base_url=BASE_URL,
            username=HELIX_USERNAME,
            password=helix_password,
            verify_ssl=VERIFY_SSL,
        )

        print(
            "Authentication successful."
        )

        headers = build_headers(
            token
        )

        # =============================================================
        # RETRIEVE EXISTING RECORDS
        # =============================================================

        print()
        print(
            "Retrieving existing Change interface records..."
        )

        data = get_recent_change_interface_entries(
            headers=headers
        )

        print(
            "Retrieval successful."
        )

        # =============================================================
        # ANALYZE
        # =============================================================

        analyze_entries(
            data
        )

        print()
        print(
            "Inspection complete."
        )

    except KeyboardInterrupt:

        print()
        print()
        print(
            "Operation cancelled."
        )

    except Exception as exc:

        print()
        print("Operation failed.")
        print("=================")
        print()

        print(
            f"{type(exc).__name__}: {exc}"
        )

    finally:

        # =============================================================
        # LOGOUT
        # =============================================================

        if token:

            print()
            print(
                "Logging out of Helix..."
            )

            try:

                logout(
                    base_url=BASE_URL,
                    token=token,
                    verify_ssl=VERIFY_SSL,
                )

                print(
                    "Logout successful."
                )

            except Exception as exc:

                print(
                    "Warning: Helix logout failed."
                )

                print(
                    f"{type(exc).__name__}: {exc}"
                )

        helix_password = None
        token = None


if __name__ == "__main__":
    main()
