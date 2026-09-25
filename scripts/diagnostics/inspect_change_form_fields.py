# =====================================================================
# FILE: scripts/diagnostics/inspect_change_form_fields.py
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
# FIELD CANDIDATES
#
# We are now specifically trying to determine the exact fields used by
# this production form for:
#
#     Change Manager
#     Change Manager Group
#     Change Manager Organization
#     Change Manager Company
#
# and confirming the already-known Change Coordinator fields.
# =====================================================================

FIELD_CANDIDATES = [

    # =============================================================
    # CHANGE MANAGER PERSON
    # =============================================================

    "Change Manager",
    "Change Manager Name",
    "Change Manager Login",
    "Change Manager Login ID",
    "Change Manager Person ID",

    "Infrastructure Change Manager",
    "Infrastructure Change Manager Name",
    "Infrastructure Change Manager Login",
    "Infrastructure Change Manager Login ID",
    "Infrastructure Change Manager Person ID",

    "CAB Manager",
    "CAB Manager Name",
    "CAB Manager Login",
    "CAB Manager Login ID",
    "CAB Manager Person ID",

    "CAB Manager (Change Co-ord)",

    # =============================================================
    # CHANGE MANAGER GROUP
    # =============================================================

    "Change Manager Group",
    "Change Manager Group Name",
    "Change Manager Group ID",

    "Change Manager Support Group",
    "Change Manager Support Group Name",
    "Change Manager Support Group ID",

    "Infrastructure Change Manager Group",
    "Infrastructure Change Manager Group Name",
    "Infrastructure Change Manager Group ID",

    "CAB Manager Group",
    "CAB Manager Group Name",
    "CAB Manager Group ID",

    # =============================================================
    # CHANGE MANAGER ORGANIZATION
    # =============================================================

    "Change Manager Organization",
    "Change Manager Support Organization",

    "Infrastructure Change Manager Organization",
    "Infrastructure Change Manager Support Organization",

    "CAB Manager Organization",
    "CAB Manager Support Organization",

    # =============================================================
    # CHANGE MANAGER COMPANY
    # =============================================================

    "Change Manager Company",
    "Change Manager Support Company",

    "Infrastructure Change Manager Company",
    "Infrastructure Change Manager Support Company",

    "CAB Manager Company",
    "CAB Manager Support Company",

    # =============================================================
    # POSSIBLE GENERIC / LEGACY FIELDS
    # =============================================================

    "Company3",

    "Support Organization",

    "Support Group Name",

    "Support Group ID",

    "Support Company",

    "Assigned Support Company",

    "Assigned Support Organization",

    "Assigned Group",

    # =============================================================
    # CHANGE COORDINATOR
    #
    # These were already confirmed as valid, but probe them again so
    # the routing output is all in one place.
    # =============================================================

    "ASCPY",
    "ASORG",
    "ASGRP",
    "ASCHG",

    "Change Coordinator",
    "Change Coordinator Login",
    "Change Coordinator Login ID",
    "Change Coordinator Person ID",

    "Change Coordinator Group",
    "Change Coordinator Group Name",
    "Change Coordinator Group ID",

    "Change Coordinator Support Company",
    "Change Coordinator Support Organization",

    # =============================================================
    # CUSTOMER
    #
    # Retained as a sanity check because these are now confirmed
    # working fields.
    # =============================================================

    "Customer First Name",
    "Customer Last Name",
    "Customer Company",
    "Customer Person ID",

    # =============================================================
    # BASIC CHANGE FIELDS
    # =============================================================

    "First Name",
    "Last Name",

    "Company",
    "Location Company",

    "Description",
    "Detailed Description",

    "Impact",
    "Urgency",
    "Risk Level",

    "Status",

    "Change Type",
    "Change Timing",

    "z1D_Action",

    "InstanceId",
    "Submitter",
]


# =====================================================================
# FIELD PROBE
# =====================================================================

def probe_field(
    headers: dict,
    field_name: str,
) -> dict:
    """
    Test whether a field exists on CHG:ChangeInterface_Create.

    This is read-only.

    It performs:

        GET /api/arsys/v1/entry/CHG:ChangeInterface_Create

    with:

        fields=values(<field name>)
        limit=1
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

    response = requests.get(
        url,
        headers=headers,
        params={
            "fields":
                f"values({field_name})",

            "limit":
                1,
        },
        verify=VERIFY_SSL,
        timeout=30,
    )

    result = {
        "field":
            field_name,

        "status":
            response.status_code,

        "valid":
            response.ok,
    }

    if response.ok:

        try:

            data = response.json()

            entries = data.get(
                "entries",
                [],
            )

            if entries:

                values = entries[0].get(
                    "values",
                    {},
                )

                result[
                    "sample_value"
                ] = values.get(
                    field_name
                )

            else:

                result[
                    "sample_value"
                ] = None

        except ValueError:

            result[
                "response"
            ] = response.text

    else:

        try:

            result[
                "error"
            ] = response.json()

        except ValueError:

            result[
                "error"
            ] = response.text

    return result


# =====================================================================
# DISPLAY HELPERS
# =====================================================================

def print_result_section(
    title: str,
    results: list,
) -> None:
    """
    Print a filtered section of results.
    """

    print()
    print(title)
    print("=" * len(title))

    for result in results:

        if result["valid"]:

            print(
                f"[VALID]   "
                f"{result['field']}: "
                f"{repr(result.get('sample_value'))}"
            )

        else:

            print(
                f"[INVALID] "
                f"{result['field']}"
            )


# =====================================================================
# MAIN
# =====================================================================

def main():

    print()
    print("MiSOC Provisioning")
    print("Change Routing Field Probe")
    print("==========================")
    print()

    print(
        "READ-ONLY OPERATION"
    )

    print()

    print(
        "This script probes Change Manager and "
        "Change Coordinator routing fields on:"
    )

    print()

    print(
        f"    {FORM_NAME}"
    )

    print()

    print(
        "It does NOT create, update, or delete any record."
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
        # PROBE
        # =============================================================

        print()
        print(
            "Probing routing fields..."
        )

        print()

        results = []

        for field_name in FIELD_CANDIDATES:

            result = probe_field(
                headers=headers,
                field_name=field_name,
            )

            results.append(
                result
            )

            if result["valid"]:

                print(
                    f"[VALID]   {field_name}"
                )

            else:

                print(
                    f"[INVALID] {field_name}"
                )

        # =============================================================
        # MANAGER FIELDS
        # =============================================================

        manager_results = [
            result
            for result in results
            if (
                "manager"
                in result["field"].lower()
                or
                "cab"
                in result["field"].lower()
                or
                result["field"]
                in (
                    "Company3",
                    "Support Organization",
                    "Support Group Name",
                    "Support Group ID",
                    "Support Company",
                    "Assigned Support Company",
                    "Assigned Support Organization",
                    "Assigned Group",
                )
            )
        ]

        print_result_section(
            title="Change Manager Candidates",
            results=manager_results,
        )

        # =============================================================
        # COORDINATOR FIELDS
        # =============================================================

        coordinator_results = [
            result
            for result in results
            if (
                "coordinator"
                in result["field"].lower()
                or
                result["field"].startswith(
                    "AS"
                )
            )
        ]

        print_result_section(
            title="Change Coordinator Candidates",
            results=coordinator_results,
        )

        # =============================================================
        # VALID ROUTING FIELDS ONLY
        # =============================================================

        routing_results = [
            result
            for result in results
            if (
                (
                    "manager"
                    in result["field"].lower()
                )
                or
                (
                    "coordinator"
                    in result["field"].lower()
                )
                or
                (
                    "cab"
                    in result["field"].lower()
                )
                or
                result["field"].startswith(
                    "AS"
                )
                or
                result["field"]
                in (
                    "Company3",
                    "Support Organization",
                    "Support Group Name",
                    "Support Group ID",
                    "Support Company",
                    "Assigned Support Company",
                    "Assigned Support Organization",
                    "Assigned Group",
                )
            )
            and result["valid"]
        ]

        print()
        print("VALID ROUTING FIELDS")
        print("====================")

        if not routing_results:

            print(
                "No routing fields were recognized."
            )

        else:

            for result in routing_results:

                print(
                    f"{result['field']}: "
                    f"{repr(result.get('sample_value'))}"
                )

        # =============================================================
        # FULL VALID FIELD SUMMARY
        # =============================================================

        valid_fields = [
            result
            for result in results
            if result["valid"]
        ]

        print()
        print("ALL VALID FIELDS")
        print("================")

        for result in valid_fields:

            print(
                f"{result['field']}: "
                f"{repr(result.get('sample_value'))}"
            )

        # =============================================================
        # RAW ROUTING RESULT
        # =============================================================

        print()
        print("ROUTING PROBE JSON")
        print("==================")

        print(
            json.dumps(
                routing_results,
                indent=2,
                default=str,
            )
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
            f"{type(exc).__name__}: "
            f"{exc}"
        )

    finally:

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
                    f"{type(exc).__name__}: "
                    f"{exc}"
                )

        helix_password = None
        token = None


if __name__ == "__main__":
    main()