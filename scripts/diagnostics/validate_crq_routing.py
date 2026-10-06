# =====================================================================
# FILE: scripts/diagnostics/validate_crq_routing.py
# =====================================================================

import getpass
import json
import time

from app.helix.helix import (
    get_jwt_token,
    create_change,
    get_change,
    logout,
)

from app.models.user_request import (
    UserRequest,
)

from app.services.provisioning import (
    build_change_payload,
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


# =====================================================================
# EXPECTED FIXED ROUTING
# =====================================================================

EXPECTED_CHANGE_MANAGER_NAME = (
    "Thomas Nevai"
)

EXPECTED_CHANGE_MANAGER_LOGIN = (
    "nevait"
)

EXPECTED_CHANGE_COORDINATOR_NAME = (
    "Nathaniel Belonga"
)

EXPECTED_CHANGE_COORDINATOR_LOGIN = (
    "belongan"
)

EXPECTED_SUPPORT_GROUP = (
    "MCS Security Operations"
)

EXPECTED_SUPPORT_GROUP_ID = (
    "SGP000000012217"
)


# =====================================================================
# TEST USER
#
# This is only the provisioning target.
#
# The Change Customer remains:
#
#     Application Ircm
#
# The Change Manager remains:
#
#     Thomas Nevai
#
# The Change Coordinator remains:
#
#     Nathaniel Belonga
# =====================================================================

TEST_USER = UserRequest(
    first_name="Brendan",
    last_name="Makidon",
    username="Makidonb1",
    email="Makidonb1@michigan.gov",
    manager_name="Production API Diagnostic",
    request_type="onboard",
    requested_tools=[],
    notes=(
        "TEST ONLY - MiSOC Provisioning API production validation. "
        "DO NOT IMPLEMENT."
    ),
)


# =====================================================================
# BUILD TEST PAYLOAD
# =====================================================================

def build_test_payload() -> dict:
    """
    Build the normal production Change payload and then add obvious
    TEST / DO NOT IMPLEMENT language for this validation CRQ.
    """

    payload = build_change_payload(
        user=TEST_USER,
        submitter=HELIX_USERNAME,
    )

    # -----------------------------------------------------------------
    # Description is limited to 100 characters.
    # -----------------------------------------------------------------

    payload[
        "Description"
    ] = (
        "TEST - DO NOT IMPLEMENT | "
        "MiSOC onboarding - Brendan Makidon"
    )[:100]

    # -----------------------------------------------------------------
    # Keep diagnostic context visible in Detailed Description.
    # -----------------------------------------------------------------

    payload[
        "Detailed Description"
    ] = (
        "TEST - MiSOC Provisioning API Validation - "
        "DO NOT IMPLEMENT\n\n"
        "This CRQ was intentionally created in production "
        "to validate CHG:ChangeInterface_Create and fixed "
        "Change Manager / Change Coordinator routing.\n\n"
        f"Requested User: {TEST_USER.full_name}\n"
        f"Username: {TEST_USER.username}\n"
        f"Email: {TEST_USER.email}\n"
        f"Manager: {TEST_USER.manager_name}\n"
        f"Request Type: {TEST_USER.request_type}\n"
        f"Notes: {TEST_USER.notes}"
    )

    # -----------------------------------------------------------------
    # Ensure this remains a Draft test.
    # -----------------------------------------------------------------

    payload[
        "Status"
    ] = (
        "Draft"
    )

    return payload


# =====================================================================
# VALUE DISPLAY
# =====================================================================

def display_value(
    values: dict,
    field_name: str,
):
    """
    Print a single field consistently.
    """

    print(
        f"{field_name}: "
        f"{repr(values.get(field_name))}"
    )


# =====================================================================
# PRINT ROUTING
# =====================================================================

def print_routing(
    values: dict,
):
    """
    Print only the fields needed to verify the resulting CRQ.
    """

    print()
    print("CRQ Routing")
    print("===========")

    # -----------------------------------------------------------------
    # IDENTITY
    # -----------------------------------------------------------------

    display_value(
        values,
        "Infrastructure Change ID",
    )

    display_value(
        values,
        "InstanceId",
    )

    display_value(
        values,
        "Description",
    )

    display_value(
        values,
        "ChangeRequestStatusString",
    )

    # -----------------------------------------------------------------
    # CHANGE MANAGER
    # -----------------------------------------------------------------

    print()
    print("Change Manager")
    print("--------------")

    display_value(
        values,
        "CAB Manager ( Change Co-ord )",
    )

    display_value(
        values,
        "CAB Manager Login",
    )

    display_value(
        values,
        "z1D CAB Manager Login ID",
    )

    # -----------------------------------------------------------------
    # CHANGE MANAGER GROUP
    # -----------------------------------------------------------------

    print()
    print("Change Manager Group")
    print("--------------------")

    display_value(
        values,
        "Company3",
    )

    display_value(
        values,
        "Support Organization",
    )

    display_value(
        values,
        "Support Group Name",
    )

    display_value(
        values,
        "Support Group ID",
    )

    # -----------------------------------------------------------------
    # CHANGE COORDINATOR
    # -----------------------------------------------------------------

    print()
    print("Change Coordinator")
    print("------------------")

    display_value(
        values,
        "ASCHG",
    )

    display_value(
        values,
        "ASLOGID",
    )

    # -----------------------------------------------------------------
    # CHANGE COORDINATOR GROUP
    # -----------------------------------------------------------------

    print()
    print("Change Coordinator Group")
    print("------------------------")

    display_value(
        values,
        "ASCPY",
    )

    display_value(
        values,
        "ASORG",
    )

    display_value(
        values,
        "ASGRP",
    )

    display_value(
        values,
        "ASGRPID",
    )

    # -----------------------------------------------------------------
    # CUSTOMER
    # -----------------------------------------------------------------

    print()
    print("Customer")
    print("--------")

    display_value(
        values,
        "Customer First Name",
    )

    display_value(
        values,
        "Customer Last Name",
    )

    display_value(
        values,
        "Customer Person ID",
    )

    display_value(
        values,
        "Customer Company",
    )


# =====================================================================
# VALIDATE ROUTING
# =====================================================================

def validate_routing(
    values: dict,
):
    """
    Compare the resulting CRQ routing against the fixed MiSOC
    requirements.
    """

    actual_manager_login = (
        values.get(
            "CAB Manager Login"
        )
    )

    actual_manager_name = (
        values.get(
            "CAB Manager ( Change Co-ord )"
        )
    )

    actual_coordinator_name = (
        values.get(
            "ASCHG"
        )
    )

    actual_coordinator_login = (
        values.get(
            "ASLOGID"
        )
    )

    actual_group = (
        values.get(
            "ASGRP"
        )
    )

    actual_group_id = (
        values.get(
            "ASGRPID"
        )
    )

    print()
    print("Routing Validation")
    print("==================")

    # -----------------------------------------------------------------
    # MANAGER LOGIN
    # -----------------------------------------------------------------

    manager_login_ok = (
        actual_manager_login
        == EXPECTED_CHANGE_MANAGER_LOGIN
    )

    print(
        "Change Manager Login: "
        + (
            "PASS"
            if manager_login_ok
            else "FAIL"
        )
    )

    print(
        f"  Expected: "
        f"{repr(EXPECTED_CHANGE_MANAGER_LOGIN)}"
    )

    print(
        f"  Actual:   "
        f"{repr(actual_manager_login)}"
    )

    # -----------------------------------------------------------------
    # MANAGER NAME
    #
    # Some existing CRQs use CAB Manager Login while the display-name
    # field may not always be populated. Display this result separately
    # rather than treating a null name as failure if the login is right.
    # -----------------------------------------------------------------

    print()
    print(
        "Change Manager Display Name:"
    )

    print(
        f"  Expected: "
        f"{repr(EXPECTED_CHANGE_MANAGER_NAME)}"
    )

    print(
        f"  Actual:   "
        f"{repr(actual_manager_name)}"
    )

    # -----------------------------------------------------------------
    # COORDINATOR NAME
    # -----------------------------------------------------------------

    coordinator_name_ok = (
        actual_coordinator_name
        == EXPECTED_CHANGE_COORDINATOR_NAME
    )

    print()
    print(
        "Change Coordinator Name: "
        + (
            "PASS"
            if coordinator_name_ok
            else "FAIL"
        )
    )

    print(
        f"  Expected: "
        f"{repr(EXPECTED_CHANGE_COORDINATOR_NAME)}"
    )

    print(
        f"  Actual:   "
        f"{repr(actual_coordinator_name)}"
    )

    # -----------------------------------------------------------------
    # COORDINATOR LOGIN
    # -----------------------------------------------------------------

    coordinator_login_ok = (
        actual_coordinator_login
        == EXPECTED_CHANGE_COORDINATOR_LOGIN
    )

    print()
    print(
        "Change Coordinator Login: "
        + (
            "PASS"
            if coordinator_login_ok
            else "FAIL"
        )
    )

    print(
        f"  Expected: "
        f"{repr(EXPECTED_CHANGE_COORDINATOR_LOGIN)}"
    )

    print(
        f"  Actual:   "
        f"{repr(actual_coordinator_login)}"
    )

    # -----------------------------------------------------------------
    # GROUP
    # -----------------------------------------------------------------

    group_ok = (
        actual_group
        == EXPECTED_SUPPORT_GROUP
    )

    group_id_ok = (
        actual_group_id
        == EXPECTED_SUPPORT_GROUP_ID
    )

    print()
    print(
        "Coordinator Group: "
        + (
            "PASS"
            if group_ok
            else "FAIL"
        )
    )

    print(
        f"  Expected: "
        f"{repr(EXPECTED_SUPPORT_GROUP)}"
    )

    print(
        f"  Actual:   "
        f"{repr(actual_group)}"
    )

    print()
    print(
        "Coordinator Group ID: "
        + (
            "PASS"
            if group_id_ok
            else "FAIL"
        )
    )

    print(
        f"  Expected: "
        f"{repr(EXPECTED_SUPPORT_GROUP_ID)}"
    )

    print(
        f"  Actual:   "
        f"{repr(actual_group_id)}"
    )

    # -----------------------------------------------------------------
    # OVERALL
    # -----------------------------------------------------------------

    routing_ok = all(
        [
            manager_login_ok,
            coordinator_name_ok,
            coordinator_login_ok,
            group_ok,
            group_id_ok,
        ]
    )

    print()
    print(
        "Overall Routing: "
        + (
            "PASS"
            if routing_ok
            else "FAIL"
        )
    )

    return routing_ok


# =====================================================================
# RETRIEVE CRQ WITH SHORT RETRIES
# =====================================================================

def retrieve_created_change(
    token: str,
    change_number: str,
) -> dict:
    """
    Retrieve the newly created CRQ.

    Give Helix a few seconds to finish assignment workflow before
    evaluating the person-routing fields.
    """

    last_entry = None

    for attempt in range(
        1,
        7,
    ):

        last_entry = get_change(
            base_url=BASE_URL,
            token=token,
            change_number=change_number,
            verify_ssl=VERIFY_SSL,
        )

        values = last_entry.get(
            "values",
            {},
        )

        manager_login = (
            values.get(
                "CAB Manager Login"
            )
        )

        coordinator_login = (
            values.get(
                "ASLOGID"
            )
        )

        if (
            manager_login
            and coordinator_login
        ):

            return last_entry

        if attempt < 6:

            print(
                f"Routing not fully populated yet "
                f"(attempt {attempt}/6). "
                f"Waiting 2 seconds..."
            )

            time.sleep(
                2
            )

    return last_entry


# =====================================================================
# MAIN
# =====================================================================

def main():

    print()
    print("MiSOC Provisioning")
    print("Production CRQ Routing Validation")
    print("=================================")
    print()

    print(
        "THIS TEST USES:"
    )

    print()

    print(
        "    CHG:ChangeInterface_Create"
    )

    print()

    print(
        "This test WILL create one real Draft CRQ "
        "in production."
    )

    print()

    print(
        "It will NOT create any TAS tasks."
    )

    print(
        "It will NOT modify any existing CRQ."
    )

    print()

    print(
        f"Helix endpoint: {BASE_URL}"
    )

    print()

    print("Provisioning Target")
    print("===================")

    print(
        f"Name: {TEST_USER.full_name}"
    )

    print(
        f"Username: {TEST_USER.username}"
    )

    print(
        f"Email: {TEST_USER.email}"
    )

    print()

    print("Expected Routing")
    print("================")

    print(
        "Change Manager:"
    )

    print(
        f"  {EXPECTED_CHANGE_MANAGER_NAME}"
    )

    print(
        f"  {EXPECTED_CHANGE_MANAGER_LOGIN}"
    )

    print()

    print(
        "Change Coordinator:"
    )

    print(
        f"  {EXPECTED_CHANGE_COORDINATOR_NAME}"
    )

    print(
        f"  {EXPECTED_CHANGE_COORDINATOR_LOGIN}"
    )

    print()

    print(
        "Support Group:"
    )

    print(
        f"  {EXPECTED_SUPPORT_GROUP}"
    )

    print(
        f"  {EXPECTED_SUPPORT_GROUP_ID}"
    )

    print()

    # =================================================================
    # PASSWORD
    # =================================================================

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
            "Authenticating to PRODUCTION Helix..."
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

        # =============================================================
        # PAYLOAD
        # =============================================================

        payload = build_test_payload()

        print()
        print("CRQ Payload")
        print("===========")

        print(
            json.dumps(
                payload,
                indent=2,
                default=str,
            )
        )

        print()

        print(
            "Description length: "
            f"{len(payload['Description'])}/100"
        )

        # =============================================================
        # SAFETY CONFIRMATION
        # =============================================================

        print()
        print("PRODUCTION WRITE CONFIRMATION")
        print("=============================")

        print()

        print(
            "The next operation will create ONE real "
            "Draft CRQ in production."
        )

        print()

        print(
            "NO TAS tasks will be created."
        )

        print()

        confirmation = input(
            "Type CREATE-PROD exactly to continue: "
        )

        if confirmation != "CREATE-PROD":

            print()
            print(
                "Production create cancelled."
            )

            return

        # =============================================================
        # CREATE
        # =============================================================

        print()
        print(
            "Creating production CRQ..."
        )

        change_number = create_change(
            base_url=BASE_URL,
            token=token,
            change_payload=payload,
            verify_ssl=VERIFY_SSL,
        )

        print()
        print(
            "CRQ created successfully."
        )

        print(
            f"CRQ: {change_number}"
        )

        # =============================================================
        # RETRIEVE ACTUAL CHANGE RECORD
        # =============================================================

        print()
        print(
            "Retrieving resulting "
            "CHG:Infrastructure Change record..."
        )

        change_entry = retrieve_created_change(
            token=token,
            change_number=change_number,
        )

        values = change_entry.get(
            "values",
            {},
        )

        print()
        print(
            "CRQ retrieval successful."
        )

        # =============================================================
        # DISPLAY / VALIDATE
        # =============================================================

        print_routing(
            values
        )

        validate_routing(
            values
        )

        # =============================================================
        # NEXT STEP
        # =============================================================

        print()
        print("Validation Complete")
        print("===================")

        print()
        print(
            f"Created CRQ: {change_number}"
        )

        print()
        print(
            "No TAS tasks were created."
        )

        print()
        print(
            "If routing passes, the next development step "
            "is validating one child TMS:Task against this CRQ."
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