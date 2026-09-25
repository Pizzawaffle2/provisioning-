# =====================================================================
# FILE: scripts/diagnostics/inspect_known_good_change_interface.py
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
    "CHG:ChangeInterface_Create"
)


# =====================================================================
# KNOWN-GOOD CRQ
#
# Existing CHG:Infrastructure Change inspection showed:
#
#     CRQ000001219610
#
#     CAB Manager Login:
#         nevait
#
#     ASCHG:
#         Nathaniel Belonga
#
#     ASLOGID:
#         belongan
#
#     ASGRP:
#         MCS Security Operations
#
# We now want to see what the corresponding
# CHG:ChangeInterface_Create record contains.
# =====================================================================

KNOWN_GOOD_CRQ = (
    "CRQ000001219610"
)


# =====================================================================
# INTERESTING FIELDS
# =====================================================================

INTERESTING_FIELDS = [
    # Change identity
    "Infrastructure Change Id",
    "Infrastructure Change ID",
    "Change_Entry_ID",
    "InstanceId",

    # Change Manager
    "CAB Manager ( Change Co-ord )",
    "CAB Manager (Change Co-ord)",
    "CAB_Manager_Login",
    "CAB Manager Login",

    # Change Manager group
    "Company3",
    "Support Organization",
    "Support Group Name",
    "Support Group ID",

    # Alternate manager/requester group fields
    "Support Organization2",
    "Support Group Name2",
    "Support Group ID 2",

    # Change Coordinator
    "ASCPY",
    "ASORG",
    "ASGRP",
    "ASGRPID",
    "ASCHG",
    "ASLOGID",

    # Customer
    "Customer First Name",
    "Customer Last Name",
    "Customer Company",
    "Customer Person ID",

    # Requester
    "First Name",
    "Last Name",
    "RequesterLoginID",
    "Requestor ID",

    # Other useful context
    "Description",
    "Status",
    "Submitter",
]


# =====================================================================
# GET KNOWN-GOOD INTERFACE ENTRY
# =====================================================================

def get_known_good_interface_entry(
    headers: dict,
):
    """
    Retrieve the CHG:ChangeInterface_Create entry associated with the
    known-good CRQ.

    READ-ONLY.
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

    # -----------------------------------------------------------------
    # Production has already shown that the create interface returns:
    #
    #     Infrastructure Change Id
    #
    # with lowercase "d" in Id.
    # -----------------------------------------------------------------

    qualification = (
        "'Infrastructure Change Id' = "
        f"\"{KNOWN_GOOD_CRQ}\""
    )

    response = requests.get(
        url,
        headers=headers,
        params={
            "q":
                qualification,

            "limit":
                10,
        },
        verify=VERIFY_SSL,
        timeout=60,
    )

    if not response.ok:

        raise RuntimeError(
            "Known-good Change interface lookup failed.\n"
            f"HTTP Status: {response.status_code}\n"
            f"URL: {response.url}\n"
            f"Response: {response.text}"
        )

    try:

        return response.json()

    except ValueError as exc:

        raise RuntimeError(
            "Change interface lookup returned invalid JSON.\n"
            f"Response: {response.text}"
        ) from exc


# =====================================================================
# DISPLAY ENTRY
# =====================================================================

def print_entry(
    index: int,
    entry: dict,
):
    """
    Print only routing-related fields from the interface entry.
    """

    values = entry.get(
        "values",
        {},
    )

    print()
    print(
        f"Interface Record {index}"
    )

    print(
        "=" * (
            len(str(index))
            + 17
        )
    )

    # -----------------------------------------------------------------
    # Explicit known fields first.
    # -----------------------------------------------------------------

    printed = set()

    for field_name in INTERESTING_FIELDS:

        if field_name not in values:
            continue

        printed.add(
            field_name
        )

        print(
            f"{field_name}: "
            f"{repr(values.get(field_name))}"
        )

    # -----------------------------------------------------------------
    # Discover any other populated field whose name looks related to
    # CAB / manager / coordinator routing.
    # -----------------------------------------------------------------

    keywords = [
        "cab",
        "manager",
        "coord",
        "asch",
        "aslog",
        "support group",
        "support organization",
    ]

    extra_fields = []

    for field_name, value in values.items():

        if field_name in printed:
            continue

        if value in (
            None,
            "",
        ):
            continue

        normalized_name = (
            str(field_name)
            .strip()
            .lower()
        )

        if any(
            keyword in normalized_name
            for keyword in keywords
        ):

            extra_fields.append(
                (
                    field_name,
                    value,
                )
            )

    extra_fields.sort(
        key=lambda item:
            item[0].lower()
    )

    if extra_fields:

        print()
        print(
            "Other Populated Routing Fields"
        )

        print(
            "------------------------------"
        )

        for field_name, value in extra_fields:

            print(
                f"{field_name}: "
                f"{repr(value)}"
            )


# =====================================================================
# MAIN
# =====================================================================

def main():

    print()
    print("MiSOC Provisioning")
    print("Known-Good Change Interface Inspection")
    print("======================================")
    print()

    print(
        "READ-ONLY OPERATION"
    )

    print()

    print(
        "This script retrieves the existing "
        "CHG:ChangeInterface_Create record associated with:"
    )

    print()

    print(
        f"    {KNOWN_GOOD_CRQ}"
    )

    print()

    print(
        "It does NOT create, update, or delete any Helix record."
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
            f"Retrieving interface record for "
            f"{KNOWN_GOOD_CRQ}..."
        )

        data = get_known_good_interface_entry(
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

        if not entries:

            print()
            print(
                "No matching CHG:ChangeInterface_Create "
                "record was found."
            )

            return

        # =============================================================
        # DISPLAY
        # =============================================================

        for index, entry in enumerate(
            entries,
            start=1,
        ):

            print_entry(
                index=index,
                entry=entry,
            )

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