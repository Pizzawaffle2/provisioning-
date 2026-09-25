# =====================================================================
# FILE: scripts/diagnostics/inspect_change_metadata.py
# =====================================================================

import getpass
import json

from app.helix.helix import (
    get_jwt_token,
    build_headers,
    get_change_metadata,
    logout,
)


# =====================================================================
# CONFIGURATION
# =====================================================================

BASE_URL = "https://somremedy-restapi.fed.onbmc.com"

VERIFY_SSL = True

HELIX_USERNAME = "ircma"


# =====================================================================
# FIELDS WE CARE ABOUT
# =====================================================================

INTERESTING_FIELDS = [
    "summary",
    "description",
    "locationCompany",
    "type",
    "class",
    "status",
    "statusReason",
    "priority",
    "impact",
    "urgency",
    "requestedFor",
    "coordinator",
    "coordinatorGroupId",
    "coordinatorGroup",
    "coordinatorGroupOrganization",
    "coordinatorGroupCompany",
    "changeManager",
    "changeManagerGroupId",
    "changeManagerGroup",
    "changeManagerGroupOrganization",
    "changeManagerGroupCompany",
]


# =====================================================================
# DISPLAY HELPERS
# =====================================================================

def print_json(
    title: str,
    data,
) -> None:
    """
    Print a formatted section of JSON.
    """

    print()
    print(title)
    print("=" * len(title))

    print(
        json.dumps(
            data,
            indent=2,
            default=str,
        )
    )


def print_change_metadata(
    metadata: dict,
) -> None:
    """
    Print the portions of Change metadata relevant to building
    a valid POST /v2/change payload.
    """

    # -----------------------------------------------------------------
    # REQUIRED FIELDS
    # -----------------------------------------------------------------

    required_fields = metadata.get(
        "requiredFields",
        [],
    )

    print_json(
        "Required Change Fields",
        required_fields,
    )

    # -----------------------------------------------------------------
    # STATUS MAPPINGS
    #
    # These should tell us the integer values corresponding to statuses
    # such as Draft, Request For Authorization, Scheduled, etc.
    # -----------------------------------------------------------------

    status_mappings = metadata.get(
        "statusMappings",
        [],
    )

    print_json(
        "Change Status Mappings",
        status_mappings,
    )

    # -----------------------------------------------------------------
    # FIELD METADATA
    #
    # FieldMeta may contain:
    #
    #     fieldMenuItems
    #     selectionValues
    #
    # We only print the fields relevant to the CRQ payload.
    # -----------------------------------------------------------------

    fields = metadata.get(
        "fields",
        {},
    )

    print()
    print("Relevant Change Fields")
    print("======================")

    if not isinstance(
        fields,
        dict,
    ):
        print(
            "Metadata 'fields' value was not a dictionary."
        )

        print_json(
            "Raw Fields Metadata",
            fields,
        )

        return

    found_any = False

    for field_name in INTERESTING_FIELDS:

        if field_name not in fields:
            continue

        found_any = True

        print()
        print(
            f"{field_name}"
        )

        print(
            "-" * len(field_name)
        )

        print(
            json.dumps(
                fields[field_name],
                indent=2,
                default=str,
            )
        )

    if not found_any:

        print()
        print(
            "None of the expected field names were found."
        )

        print()
        print(
            "Available metadata field names:"
        )

        for field_name in sorted(
            fields.keys()
        ):
            print(
                f"  {field_name}"
            )


# =====================================================================
# MAIN
# =====================================================================

def main():

    print()
    print("MiSOC Provisioning")
    print("Helix Change Metadata Inspection")
    print("================================")
    print()

    print(
        "READ-ONLY OPERATION"
    )

    print()
    print(
        "This script retrieves production Change metadata."
    )

    print(
        "It does NOT create or modify any Helix tickets."
    )

    print()
    print(
        f"Endpoint: {BASE_URL}"
    )

    print(
        f"Helix username: {HELIX_USERNAME}"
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
        # GET CHANGE METADATA
        # =============================================================

        print()
        print(
            "Retrieving Change metadata..."
        )

        metadata = get_change_metadata(
            base_url=BASE_URL,
            headers=headers,
            include_required_fields=True,
            verify_ssl=VERIFY_SSL,
        )

        print(
            "Metadata retrieval successful."
        )

        # =============================================================
        # DISPLAY USEFUL PORTIONS
        # =============================================================

        print_change_metadata(
            metadata
        )

        # =============================================================
        # ALSO PRINT RAW RESPONSE
        #
        # If BMC's response differs from what the Swagger suggests,
        # having the raw document will let us adjust without guessing.
        # =============================================================

        print_json(
            "Complete Raw Change Metadata",
            metadata,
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