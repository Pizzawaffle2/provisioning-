# =====================================================================
# FILE: scripts/diagnostics/inspect_existing_crq_routing.py
# =====================================================================

import getpass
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

HELIX_USERNAME = (
    "ircma"
)

FORM_NAME = (
    "CHG:Infrastructure Change"
)


# =====================================================================
# FIELDS TO RETRIEVE
#
# IMPORTANT:
#
# Do NOT include:
#
#     CAB Manager ( Change Co-ord )
#
# inside fields=values(...)
#
# The parentheses in the field name are interpreted by AR System as
# nested parentheses in the field expression and cause:
#
#     Wrong query format cannot have nestedparanthesis
#
# We can still identify the manager using the login/ID fields below.
# =====================================================================

FIELDS = [
    # -------------------------------------------------------------
    # CHANGE IDENTITY
    # -------------------------------------------------------------
    "Infrastructure Change ID",
    "Description",
    "InstanceId",

    # -------------------------------------------------------------
    # CHANGE STATUS
    # -------------------------------------------------------------
    "ChangeRequestStatusString",

    # -------------------------------------------------------------
    # CHANGE MANAGER
    # -------------------------------------------------------------
    "CAB Manager Login",
    "z1D CAB Manager Login ID",
    "Assignee Id_Manager",
    "Assignee Manager Login",

    # -------------------------------------------------------------
    # CHANGE COORDINATOR
    # -------------------------------------------------------------
    "ASCPY",
    "ASORG",
    "ASGRP",
    "ASGRPID",
    "ASCHG",
    "ASLOGID",

    "z1D_ChgCoord_FirstName",
    "z1D_ChgCoord_LastName",
    "z1D_ChgCoord_GrpName",

    "z1D Change Assignee Login ID",

    # -------------------------------------------------------------
    # CHANGE MANAGER GROUP
    # -------------------------------------------------------------
    "Company3",
    "Support Organization",
    "Support Group Name",
    "Support Group ID",

    # -------------------------------------------------------------
    # ASSIGNMENT
    # -------------------------------------------------------------
    "Enable Assignment Engine",
]


# =====================================================================
# GET EXISTING MISOC CRQS
# =====================================================================

def get_existing_misoc_changes(
    headers: dict,
):
    """
    Retrieve existing CHG:Infrastructure Change records assigned to:

        MCS Security Operations

    This is a READ-ONLY operation.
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

    qualification = (
        "'ASGRP' = "
        "\"MCS Security Operations\""
    )

    response = requests.get(
        url,
        headers=headers,
        params={
            "q":
                qualification,

            "fields":
                field_expression,

            "limit":
                200,
        },
        verify=VERIFY_SSL,
        timeout=60,
    )

    if not response.ok:

        raise RuntimeError(
            "Existing Change retrieval failed.\n"
            f"HTTP Status: {response.status_code}\n"
            f"URL: {response.url}\n"
            f"Response: {response.text}"
        )

    try:

        return response.json()

    except ValueError as exc:

        raise RuntimeError(
            "Existing Change retrieval returned "
            "invalid JSON.\n"
            f"Response: {response.text}"
        ) from exc


# =====================================================================
# PERSON ASSIGNMENT DETECTION
# =====================================================================

def has_person_assignment(
    values: dict,
) -> bool:
    """
    Return True when the CRQ contains any populated person-level
    Change Manager or Change Coordinator field.
    """

    person_fields = [
        # Manager
        "CAB Manager Login",
        "z1D CAB Manager Login ID",
        "Assignee Id_Manager",
        "Assignee Manager Login",

        # Coordinator
        "ASCHG",
        "ASLOGID",
        "z1D_ChgCoord_FirstName",
        "z1D_ChgCoord_LastName",
        "z1D Change Assignee Login ID",
    ]

    for field_name in person_fields:

        value = values.get(
            field_name
        )

        if value not in (
            None,
            "",
        ):

            return True

    return False


# =====================================================================
# TARGET PERSON DETECTION
# =====================================================================

def references_target_people(
    values: dict,
) -> bool:
    """
    Return True when the record appears to reference either of the
    fixed MiSOC routing people we ultimately need:

        Thomas Nevai
        Nathaniel Belonga

    This is only for highlighting interesting records.
    """

    targets = [
        "nevait",
        "thomas nevai",
        "tom nevai",
        "belongan",
        "nathaniel belonga",
    ]

    for value in values.values():

        if value is None:
            continue

        normalized_value = (
            str(value)
            .strip()
            .lower()
        )

        for target in targets:

            if target in normalized_value:

                return True

    return False


# =====================================================================
# DISPLAY RECORD
# =====================================================================

def print_change(
    index: int,
    values: dict,
):
    """
    Print a compact routing summary for one existing CRQ.
    """

    print()
    print(
        f"Record {index}"
    )
    print(
        "=" * (
            len(str(index))
            + 7
        )
    )

    display_fields = [
        # Change
        "Infrastructure Change ID",
        "Description",
        "ChangeRequestStatusString",

        # Manager
        "CAB Manager Login",
        "z1D CAB Manager Login ID",
        "Assignee Id_Manager",
        "Assignee Manager Login",

        # Coordinator
        "ASCHG",
        "ASLOGID",
        "z1D_ChgCoord_FirstName",
        "z1D_ChgCoord_LastName",
        "z1D_ChgCoord_GrpName",
        "z1D Change Assignee Login ID",

        # Coordinator group
        "ASCPY",
        "ASORG",
        "ASGRP",
        "ASGRPID",

        # Manager group
        "Company3",
        "Support Organization",
        "Support Group Name",
        "Support Group ID",

        # Assignment behavior
        "Enable Assignment Engine",

        # Identity
        "InstanceId",
    ]

    for field_name in display_fields:

        if field_name not in values:
            continue

        print(
            f"{field_name}: "
            f"{repr(values.get(field_name))}"
        )


# =====================================================================
# DISTINCT VALUES
# =====================================================================

def print_distinct_person_values(
    entries: list,
):
    """
    Print the distinct values actually stored in person-routing fields.

    This is the part that tells us whether Helix stores:

        login IDs
        display names
        internal IDs
        routing codes

    for the manager/coordinator.
    """

    person_fields = [
        "CAB Manager Login",
        "z1D CAB Manager Login ID",
        "Assignee Id_Manager",
        "Assignee Manager Login",

        "ASCHG",
        "ASLOGID",
        "z1D_ChgCoord_FirstName",
        "z1D_ChgCoord_LastName",
        "z1D Change Assignee Login ID",
    ]

    print()
    print("DISTINCT PERSON ROUTING VALUES")
    print("==============================")

    for field_name in person_fields:

        values_found = set()

        for entry in entries:

            values = entry.get(
                "values",
                {},
            )

            value = values.get(
                field_name
            )

            if value in (
                None,
                "",
            ):
                continue

            values_found.add(
                str(value)
            )

        print()
        print(
            f"{field_name}:"
        )

        if not values_found:

            print(
                "  <none>"
            )

            continue

        for value in sorted(
            values_found
        ):

            print(
                f"  {value}"
            )


# =====================================================================
# GROUP ROUTING SUMMARY
# =====================================================================

def print_group_summary(
    entries: list,
):
    """
    Confirm what routing groups exist in the returned sample.
    """

    combinations = set()

    for entry in entries:

        values = entry.get(
            "values",
            {},
        )

        combination = (
            values.get(
                "ASCPY"
            ),
            values.get(
                "ASORG"
            ),
            values.get(
                "ASGRP"
            ),
            values.get(
                "ASGRPID"
            ),
        )

        combinations.add(
            combination
        )

    print()
    print("COORDINATOR GROUP ROUTING")
    print("=========================")

    for combination in sorted(
        combinations,
        key=lambda item:
            str(item),
    ):

        print()
        print(
            f"Company:      {repr(combination[0])}"
        )

        print(
            f"Organization: {repr(combination[1])}"
        )

        print(
            f"Group:        {repr(combination[2])}"
        )

        print(
            f"Group ID:     {repr(combination[3])}"
        )


# =====================================================================
# MAIN
# =====================================================================

def main():

    print()
    print("MiSOC Provisioning")
    print("Existing CRQ Routing Inspection")
    print("===============================")
    print()

    print(
        "READ-ONLY OPERATION"
    )

    print()

    print(
        "This script retrieves existing "
        "CHG:Infrastructure Change records."
    )

    print(
        "It will NOT create, update, or delete anything."
    )

    print()

    print(
        "Filter:"
    )

    print(
        "    ASGRP = MCS Security Operations"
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
        # RETRIEVE
        # =============================================================

        print()
        print(
            "Retrieving existing MiSOC CRQs..."
        )

        data = get_existing_misoc_changes(
            headers=headers
        )

        entries = data.get(
            "entries",
            [],
        )

        print(
            f"Records returned: "
            f"{len(entries)}"
        )

        # =============================================================
        # PERSON-ASSIGNED RECORDS
        # =============================================================

        assigned_entries = []

        target_entries = []

        for entry in entries:

            values = entry.get(
                "values",
                {},
            )

            if has_person_assignment(
                values
            ):

                assigned_entries.append(
                    entry
                )

            if references_target_people(
                values
            ):

                target_entries.append(
                    entry
                )

        print(
            "Records with populated manager/"
            "coordinator person fields: "
            f"{len(assigned_entries)}"
        )

        print(
            "Records referencing Tom Nevai or "
            "Nathaniel Belonga: "
            f"{len(target_entries)}"
        )

        # =============================================================
        # TARGET PEOPLE FIRST
        # =============================================================

        if target_entries:

            print()
            print(
                "TARGET PERSON RECORDS"
            )
            print(
                "====================="
            )

            for index, entry in enumerate(
                target_entries,
                start=1,
            ):

                print_change(
                    index=index,
                    values=entry.get(
                        "values",
                        {},
                    ),
                )

        # =============================================================
        # ALL ASSIGNED RECORDS
        #
        # Limit terminal output to 20 records.
        # =============================================================

        print()
        print(
            "SAMPLE OF POPULATED ROUTING RECORDS"
        )
        print(
            "==================================="
        )

        if not assigned_entries:

            print()
            print(
                "No populated person-routing fields "
                "were found in the returned sample."
            )

        else:

            for index, entry in enumerate(
                assigned_entries[:20],
                start=1,
            ):

                print_change(
                    index=index,
                    values=entry.get(
                        "values",
                        {},
                    ),
                )

            if len(
                assigned_entries
            ) > 20:

                print()
                print(
                    f"... {len(assigned_entries) - 20} "
                    "additional populated records omitted "
                    "from terminal output."
                )

        # =============================================================
        # DISTINCT PERSON FORMATS
        # =============================================================

        print_distinct_person_values(
            assigned_entries
        )

        # =============================================================
        # GROUP SUMMARY
        # =============================================================

        print_group_summary(
            entries
        )

        # =============================================================
        # DONE
        # =============================================================

        print()
        print(
            "Inspection complete."
        )

        print(
            "No records were modified."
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
                    f"{type(exc).__name__}: "
                    f"{exc}"
                )

        helix_password = None
        token = None


if __name__ == "__main__":
    main()