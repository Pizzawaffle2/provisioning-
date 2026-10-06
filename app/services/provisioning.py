# =====================================================================
# FILE: app/services/provisioning.py
# =====================================================================

from dataclasses import dataclass
from typing import Optional

from app.models.user_request import UserRequest
from app.models.provisioning_task import (
    Assignment,
    PersonAssignment,
    QueueAssignment,
)


# =====================================================================
# HELIX FOUNDATION DATA
# =====================================================================

DTMB_COMPANY = (
    "Dept of Technology Management and Budget"
)

MISOC_SUPPORT_ORGANIZATION = (
    "CIP"
)

MISOC_SUPPORT_GROUP = (
    "MCS Security Operations"
)

MISOC_SUPPORT_GROUP_ID = (
    "SGP000000012217"
)


# =====================================================================
# API CUSTOMER
# =====================================================================

API_CUSTOMER_LOGIN_ID = (
    "ircma"
)

API_CUSTOMER_FIRST_NAME = (
    "Application"
)

API_CUSTOMER_LAST_NAME = (
    "Ircm"
)

API_CUSTOMER_FULL_NAME = (
    "Application Ircm"
)

API_CUSTOMER_PERSON_ID = (
    "PPL000000228542"
)


# =====================================================================
# CHANGE MANAGER
#
# Fixed MiSOC provisioning requirement:
#
#     Thomas Nevai
#
# Confirmed Helix Person:
#
#     loginId:
#         nevait
#
#     personId:
#         PPL000000037734
#
#     support group:
#         MCS Security Operations
#
# Confirmed actual CHG:Infrastructure Change records use:
#
#     CAB Manager Login = nevait
#
# Confirmed CHG:ChangeInterface_Create fields:
#
#     CAB Manager ( Change Co-ord )
#     CAB_Manager_Login
#
# NOTE:
#
# The spaces inside:
#
#     ( Change Co-ord )
#
# are significant. The version without those spaces is NOT a valid
# field on this production interface.
# =====================================================================

CHANGE_MANAGER_LOGIN_ID = (
    "nevait"
)

CHANGE_MANAGER_FULL_NAME = (
    "Thomas Nevai"
)

CHANGE_MANAGER_PERSON_ID = (
    "PPL000000037734"
)


# =====================================================================
# CHANGE COORDINATOR
#
# Fixed MiSOC provisioning requirement:
#
#     Nathaniel Belonga
#
# Confirmed Helix Person:
#
#     loginId:
#         belongan
#
#     personId:
#         PPL000000055158
#
#     support group:
#         MCS Security Operations
#
# Existing production CRQs show:
#
#     ASCHG   = Nathaniel Belonga
#     ASLOGID = belongan
#
# Therefore BOTH values are supplied.
# =====================================================================

CHANGE_COORDINATOR_LOGIN_ID = (
    "belongan"
)

CHANGE_COORDINATOR_FULL_NAME = (
    "Nathaniel Belonga"
)

CHANGE_COORDINATOR_PERSON_ID = (
    "PPL000000055158"
)


# =====================================================================
# CHANGE REQUEST PAYLOAD
# =====================================================================

def build_change_payload(
    user: UserRequest,
    submitter: str,
) -> dict:
    """
    Build a Change Request payload for:

        CHG:ChangeInterface_Create

    Fixed routing:

        Customer:
            Application Ircm
            ircma

        Change Manager:
            Thomas Nevai
            nevait

        Change Coordinator:
            Nathaniel Belonga
            belongan

        Support Group:
            Dept of Technology Management and Budget
            CIP
            MCS Security Operations

    The user being provisioned is the subject of the Change and child
    TAS tasks, not the Change Customer, Manager, or Coordinator.
    """

    # -----------------------------------------------------------------
    # DESCRIPTION
    #
    # Production testing confirmed a maximum length of 100 characters.
    # -----------------------------------------------------------------

    description = (
        f"MiSOC {user.request_type} - "
        f"{user.full_name}"
    )

    description = (
        description[:100]
    )

    # -----------------------------------------------------------------
    # DETAILED DESCRIPTION
    # -----------------------------------------------------------------

    detailed_description = (
        f"Requested User: {user.full_name}\n"
        f"Username: {user.username}\n"
        f"Email: {user.email}\n"
        f"Manager: {user.manager_name}\n"
        f"Request Type: {user.request_type}"
    )

    if user.notes:

        detailed_description += (
            f"\nNotes: {user.notes}"
        )

    # -----------------------------------------------------------------
    # PAYLOAD
    # -----------------------------------------------------------------

    return {

        # =============================================================
        # CUSTOMER
        # =============================================================

        "Customer First Name":
            API_CUSTOMER_FIRST_NAME,

        "Customer Last Name":
            API_CUSTOMER_LAST_NAME,

        "Customer Company":
            DTMB_COMPANY,

        "Customer Person ID":
            API_CUSTOMER_PERSON_ID,

        # =============================================================
        # REQUESTER / CUSTOMER PERSON
        # =============================================================

        "First Name":
            API_CUSTOMER_FIRST_NAME,

        "Last Name":
            API_CUSTOMER_LAST_NAME,

        # =============================================================
        # CREATE ACTION
        # =============================================================

        "z1D_Action":
            "CREATE",

        # =============================================================
        # CHANGE DETAILS
        # =============================================================

        "Description":
            description,

        "Detailed Description":
            detailed_description,

        # =============================================================
        # IMPACT / URGENCY / RISK
        # =============================================================

        "Impact":
            "4-Minor/Localized",

        "Urgency":
            "4-Low",

        "Risk Level":
            "Risk Level 3",

        # =============================================================
        # INITIAL STATUS
        # =============================================================

        "Status":
            "Draft",

        # =============================================================
        # COMPANY / LOCATION
        # =============================================================

        "Company":
            DTMB_COMPANY,

        "Location Company":
            DTMB_COMPANY,

        # =============================================================
        # CHANGE CLASSIFICATION
        # =============================================================

        "Change Type":
            "Project",

        "Change Timing":
            "Standard",

        # =============================================================
        # CHANGE MANAGER
        #
        # These exact interface field names were observed directly on
        # CHG:ChangeInterface_Create.
        # =============================================================

        "Company3":
            DTMB_COMPANY,

        "Support Organization":
            MISOC_SUPPORT_ORGANIZATION,

        "Support Group Name":
            MISOC_SUPPORT_GROUP,

        "CAB Manager ( Change Co-ord )":
            CHANGE_MANAGER_FULL_NAME,

        "CAB_Manager_Login":
            CHANGE_MANAGER_LOGIN_ID,

        # =============================================================
        # CHANGE COORDINATOR
        #
        # Existing real CRQs demonstrate that:
        #
        #     ASCHG   = display name
        #     ASLOGID = login ID
        #
        # Both must be supplied.
        # =============================================================

        "ASCPY":
            DTMB_COMPANY,

        "ASORG":
            MISOC_SUPPORT_ORGANIZATION,

        "ASGRP":
            MISOC_SUPPORT_GROUP,

        "ASCHG":
            CHANGE_COORDINATOR_FULL_NAME,

        "ASLOGID":
            CHANGE_COORDINATOR_LOGIN_ID,
    }


# =====================================================================
# TASK PAYLOAD
# =====================================================================

CHANGE_FORM_NAME = (
    "CHG:Infrastructure Change"
)

# The proven default TAS routing: the MiSOC queue.
MISOC_QUEUE_ASSIGNMENT = QueueAssignment(
    support_company=DTMB_COMPANY,
    support_organization=MISOC_SUPPORT_ORGANIZATION,
    support_group=MISOC_SUPPORT_GROUP,
)


class PersonAssignmentNotConfigured(RuntimeError):
    """
    Raised when a person-assigned task is built but the TMS:Task
    individual-assignee field names have not been configured.
    """


@dataclass(frozen=True)
class PersonAssignmentFields:
    """
    TMS:Task field names for an individual assignee.

    These are NOT yet production-proven. Only group routing
    (Support Company / Assignee Organization / Assignee Group) has
    been validated live. Until a controlled live test confirms the
    individual-assignee fields, no names are assumed here and they
    must be supplied through configuration
    (TMS_ASSIGNEE_NAME_FIELD / TMS_ASSIGNEE_LOGIN_FIELD).
    """

    name_field: str
    login_field: str


def build_task_payload(
    parent_number: str,
    parent_instance_id: str,
    parent_form_name: str,
    task_name: str,
    notes: str,
    submitter: str,
    sequence: int,
    assignment: Optional[Assignment] = None,
    person_fields: Optional[PersonAssignmentFields] = None,
) -> dict:
    """
    Build a direct TMS:Task payload.

    With no assignment the task routes to the proven MiSOC queue,
    exactly as validated in production. Matrix-driven tasks pass the
    assignment resolved by the planner.
    """

    if assignment is None:
        assignment = MISOC_QUEUE_ASSIGNMENT

    payload = {
        "values": {

            "TaskName":
                task_name,

            "Summary":
                task_name,

            "TaskType":
                "Manual",

            "RootRequestID":
                parent_number,

            "Submitter":
                submitter,

            "Notes":
                notes,

            "Location Company":
                DTMB_COMPANY,

            "RootRequestInstanceID":
                parent_instance_id,

            "RootRequestName":
                parent_number,

            "RootRequestMode":
                "0",

            "RootRequestFormName":
                parent_form_name,

            "Support Company":
                assignment.support_company,

            "Assignee Organization":
                assignment.support_organization,

            "Assignee Group":
                assignment.support_group,

            "Status":
                "Staged",

            "Sequence":
                str(sequence),
        }
    }

    if isinstance(assignment, PersonAssignment):

        if person_fields is None:

            raise PersonAssignmentNotConfigured(
                "Task is assigned to an individual "
                f"({assignment.login}) but the TMS:Task individual "
                "assignee fields are not configured."
            )

        payload["values"][person_fields.name_field] = assignment.name
        payload["values"][person_fields.login_field] = assignment.login

    return payload