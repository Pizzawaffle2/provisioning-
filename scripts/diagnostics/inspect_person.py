# =====================================================================
# FILE: scripts/diagnostics/inspect_person.py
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

BASE_URL = "https://somremedy-restapi.fed.onbmc.com"

VERIFY_SSL = True

HELIX_USERNAME = "ircma"

ITSM_API_PATH = (
    "/api/com.bmc.dsm.itsm.itsm-rest-api"
)


# =====================================================================
# PERSON IDS TO TEST
#
# These lookups establish the exact canonical Helix Person records,
# Person IDs, and support-group memberships that the provisioning
# application will use.
#
# Important routing requirements:
#
#     Change Manager:
#         Tom Nevai
#
#     Change Coordinator:
#         Nathaniel Belonga
#
# The ircma lookup is also important because the API credential is
# associated with the Helix customer "Application ircm".
# =====================================================================

PERSON_IDS_TO_TEST = [
    "ircma",
    "Makidonb1",
    "Nevait",
    "Belongan",
    "rearickm",
    "Larmorj",
    "Mckissackc",
]


# =====================================================================
# PERSON LOOKUP
# =====================================================================

def get_person(
    headers: dict,
    person_id: str,
):
    """
    Retrieve a Helix Person record.

    Endpoint:

        GET
        /api/com.bmc.dsm.itsm.itsm-rest-api/v2/person/{id}

    fetchSupportGroups=Y is included so we also receive the person's
    support-group memberships and group IDs.
    """

    encoded_person_id = quote(
        person_id,
        safe="",
    )

    url = (
        f"{BASE_URL}"
        f"{ITSM_API_PATH}"
        f"/v2/person/"
        f"{encoded_person_id}"
    )

    response = requests.get(
        url,
        headers=headers,
        params={
            "fetchSupportGroups": "Y",
        },
        verify=VERIFY_SSL,
        timeout=30,
    )

    return response


# =====================================================================
# DISPLAY
# =====================================================================

def print_response(
    person_id: str,
    response: requests.Response,
):
    """
    Display the complete response without hiding useful Helix details.
    """

    print()
    print(
        f"Person lookup: {person_id}"
    )

    print(
        "=" * (
            len(person_id)
            + 15
        )
    )

    print(
        f"HTTP Status: {response.status_code}"
    )

    print(
        f"URL: {response.url}"
    )

    print()

    try:

        data = response.json()

        print(
            json.dumps(
                data,
                indent=2,
                default=str,
            )
        )

    except ValueError:

        print(
            response.text
        )


# =====================================================================
# MAIN
# =====================================================================

def main():

    print()
    print("MiSOC Provisioning")
    print("Helix Person Inspection")
    print("=======================")
    print()

    print(
        "READ-ONLY OPERATION"
    )

    print()

    print(
        "This script only retrieves Person records."
    )

    print(
        "It will not create or modify any Helix ticket."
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
        # AUTHENTICATION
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
        # LOOK UP PERSON IDS
        # =============================================================

        for person_id in PERSON_IDS_TO_TEST:

            response = get_person(
                headers=headers,
                person_id=person_id,
            )

            print_response(
                person_id=person_id,
                response=response,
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