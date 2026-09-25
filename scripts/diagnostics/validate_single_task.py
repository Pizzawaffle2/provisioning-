# =====================================================================
# FILE: scripts/diagnostics/validate_single_task.py
# =====================================================================

import getpass
import json

from app.helix.helix import (
    get_jwt_token,
    get_change,
    create_task,
    logout,
)

from app.services.provisioning import (
    build_task_payload,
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
# EXISTING TEST CRQ
#
# This CRQ was successfully created by the MiSOC provisioning
# integration with validated routing:
#
#     Change Manager:
#         Thomas Nevai / nevait
#
#     Change Coordinator:
#         Nathaniel Belonga / belongan
#
#     Group:
#         MCS Security Operations
#
# Do NOT create another CRQ for this test.
# =====================================================================

CHANGE_NUMBER = (
    "CRQ000001220383"
)


# =====================================================================
# TEST TASK
#
# This is intentionally obvious and harmless.
#
# The task exists only to validate:
#
#     CRQ -> TAS relationship
#     RootRequestID
#     RootRequestInstanceID
#     RootRequestFormName
#     assignment group
#     task sequencing
# =====================================================================

TEST_TASK_NAME = (
    "TEST - DO NOT IMPLEMENT - MiSOC Provisioning TAS Validation"
)

TEST_TASK_NOTES = (
    "TEST ONLY - DO NOT IMPLEMENT.\n\n"
    "This child task was intentionally created by the MiSOC "
    "Provisioning API validation process.\n\n"
    "Purpose:\n"
    "- Validate CRQ to TAS parent/child linkage\n"
    "- Validate TMS:Task creation\n"
    "- Validate MCS Security Operations assignment\n"
    "- Validate RootRequest fields\n\n"
    f"Parent CRQ: {CHANGE_NUMBER}"
)

TEST_SEQUENCE = (
    1
)


# =====================================================================
# DISPLAY TASK VALUES
# =====================================================================

def print_task_values(
    task_record: dict,
):
    """
    Print useful fields from the returned TMS:Task record without
    dumping unnecessary fields.
    """

    values = task_record.get(
        "values",
        {},
    )

    print()
    print("Created Task")
    print("============")

    useful_fields = [
        "Request ID",
        "Task ID",
        "TaskName",
        "Summary",
        "TaskType",
        "Status",
        "Sequence",

        "RootRequestID",
        "RootRequestName",
        "RootRequestInstanceID",
        "RootRequestFormName",
        "RootRequestMode",

        "Support Company",
        "Assignee Organization",
        "Assignee Group",
        "Assignee Group ID",

        "Assignee",
        "Assignee Login",
        "Submitter",

        "Location Company",
        "Notes",

        "InstanceId",
    ]

    found = False

    for field_name in useful_fields:

        if field_name not in values:
            continue

        found = True

        print(
            f"{field_name}: "
            f"{repr(values.get(field_name))}"
        )

    if not found:

        print(
            "No expected task fields were found."
        )

        print()
        print(
            json.dumps(
                task_record,
                indent=2,
                default=str,
            )
        )


# =====================================================================
# VALIDATE TASK LINKAGE
# =====================================================================

def validate_task(
    task_record: dict,
    parent_instance_id: str,
):
    """
    Validate the most important CRQ -> TAS relationship fields.
    """

    values = task_record.get(
        "values",
        {},
    )

    print()
    print("Task Validation")
    print("===============")

    checks = []

    # -----------------------------------------------------------------
    # ROOT REQUEST ID
    # -----------------------------------------------------------------

    actual_root_id = values.get(
        "RootRequestID"
    )

    root_id_ok = (
        actual_root_id
        == CHANGE_NUMBER
    )

    checks.append(
        root_id_ok
    )

    print(
        "RootRequestID: "
        + (
            "PASS"
            if root_id_ok
            else "FAIL"
        )
    )

    print(
        f"  Expected: {repr(CHANGE_NUMBER)}"
    )

    print(
        f"  Actual:   {repr(actual_root_id)}"
    )

    # -----------------------------------------------------------------
    # ROOT REQUEST INSTANCE ID
    # -----------------------------------------------------------------

    actual_root_instance = values.get(
        "RootRequestInstanceID"
    )

    root_instance_ok = (
        actual_root_instance
        == parent_instance_id
    )

    checks.append(
        root_instance_ok
    )

    print()
    print(
        "RootRequestInstanceID: "
        + (
            "PASS"
            if root_instance_ok
            else "FAIL"
        )
    )

    print(
        f"  Expected: {repr(parent_instance_id)}"
    )

    print(
        f"  Actual:   {repr(actual_root_instance)}"
    )

    # -----------------------------------------------------------------
    # ROOT REQUEST FORM
    # -----------------------------------------------------------------

    expected_form = (
        "CHG:Infrastructure Change"
    )

    actual_form = values.get(
        "RootRequestFormName"
    )

    form_ok = (
        actual_form
        == expected_form
    )

    checks.append(
        form_ok
    )

    print()
    print(
        "RootRequestFormName: "
        + (
            "PASS"
            if form_ok
            else "FAIL"
        )
    )

    print(
        f"  Expected: {repr(expected_form)}"
    )

    print(
        f"  Actual:   {repr(actual_form)}"
    )

    # -----------------------------------------------------------------
    # ASSIGNEE GROUP
    # -----------------------------------------------------------------

    expected_group = (
        "MCS Security Operations"
    )

    actual_group = values.get(
        "Assignee Group"
    )

    group_ok = (
        actual_group
        == expected_group
    )

    checks.append(
        group_ok
    )

    print()
    print(
        "Assignee Group: "
        + (
            "PASS"
            if group_ok
            else "FAIL"
        )
    )

    print(
        f"  Expected: {repr(expected_group)}"
    )

    print(
        f"  Actual:   {repr(actual_group)}"
    )

    # -----------------------------------------------------------------
    # TASK NAME
    # -----------------------------------------------------------------

    actual_task_name = values.get(
        "TaskName"
    )

    task_name_ok = (
        actual_task_name
        == TEST_TASK_NAME
    )

    checks.append(
        task_name_ok
    )

    print()
    print(
        "Task Name: "
        + (
            "PASS"
            if task_name_ok
            else "FAIL"
        )
    )

    print(
        f"  Expected: {repr(TEST_TASK_NAME)}"
    )

    print(
        f"  Actual:   {repr(actual_task_name)}"
    )

    # -----------------------------------------------------------------
    # OVERALL
    # -----------------------------------------------------------------

    overall = all(
        checks
    )

    print()
    print(
        "Overall TAS Validation: "
        + (
            "PASS"
            if overall
            else "FAIL"
        )
    )

    return overall


# =====================================================================
# MAIN
# =====================================================================

def main():

    print()
    print("MiSOC Provisioning")
    print("Single TAS Child Validation")
    print("===========================")
    print()

    print(
        "PRODUCTION TEST"
    )

    print()

    print(
        "This test will use the EXISTING CRQ:"
    )

    print()

    print(
        f"    {CHANGE_NUMBER}"
    )

    print()

    print(
        "It will create exactly ONE real child TMS:Task."
    )

    print()

    print(
        "It will NOT create another CRQ."
    )

    print(
        "It will NOT create the full onboarding task set."
    )

    print()

    print(
        f"Helix endpoint: {BASE_URL}"
    )

    print(
        f"Authentication account: {HELIX_USERNAME}"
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
        # GET EXISTING CRQ
        # =============================================================

        print()
        print(
            f"Retrieving parent {CHANGE_NUMBER}..."
        )

        change_entry = get_change(
            base_url=BASE_URL,
            token=token,
            change_number=CHANGE_NUMBER,
            verify_ssl=VERIFY_SSL,
        )

        change_values = change_entry.get(
            "values",
            {},
        )

        parent_instance_id = (
            change_values.get(
                "InstanceId"
            )
        )

        if not parent_instance_id:

            raise RuntimeError(
                "Parent CRQ was found, but InstanceId "
                "was not populated."
            )

        print(
            "Parent CRQ retrieved successfully."
        )

        print()
        print("Parent CRQ")
        print("==========")

        print(
            f"CRQ: "
            f"{CHANGE_NUMBER}"
        )

        print(
            f"InstanceId: "
            f"{parent_instance_id}"
        )

        print(
            f"Description: "
            f"{repr(change_values.get('Description'))}"
        )

        # =============================================================
        # BUILD TASK PAYLOAD
        # =============================================================

        task_payload = build_task_payload(
            parent_number=CHANGE_NUMBER,
            parent_instance_id=parent_instance_id,
            parent_form_name=(
                "CHG:Infrastructure Change"
            ),
            task_name=TEST_TASK_NAME,
            notes=TEST_TASK_NOTES,
            submitter=HELIX_USERNAME,
            sequence=TEST_SEQUENCE,
        )

        print()
        print("TMS:Task Payload")
        print("================")

        print(
            json.dumps(
                task_payload,
                indent=2,
                default=str,
            )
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
            "TMS:Task in production."
        )

        print()

        print(
            f"Parent CRQ: {CHANGE_NUMBER}"
        )

        print()

        print(
            "Task:"
        )

        print(
            f"    {TEST_TASK_NAME}"
        )

        print()

        confirmation = input(
            "Type CREATE-TASK-PROD exactly to continue: "
        )

        if confirmation != "CREATE-TASK-PROD":

            print()
            print(
                "Task creation cancelled."
            )

            return

        # =============================================================
        # CREATE TASK
        # =============================================================

        print()
        print(
            "Creating production TMS:Task..."
        )

        task_record = create_task(
            base_url=BASE_URL,
            token=token,
            task_payload=task_payload,
            verify_ssl=VERIFY_SSL,
        )

        print()
        print(
            "TMS:Task created successfully."
        )

        # =============================================================
        # DISPLAY RESULT
        # =============================================================

        print_task_values(
            task_record
        )

        # =============================================================
        # VALIDATE RESULT
        # =============================================================

        validate_task(
            task_record=task_record,
            parent_instance_id=parent_instance_id,
        )

        # =============================================================
        # COMPLETE
        # =============================================================

        print()
        print("Validation Complete")
        print("===================")
        print()

        print(
            f"Parent CRQ: {CHANGE_NUMBER}"
        )

        print()

        print(
            "Exactly one test TAS task was created."
        )

        print()

        print(
            "If the validation passes and the task appears "
            "under the CRQ in Smart IT, the CRQ -> TAS "
            "integration is proven."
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