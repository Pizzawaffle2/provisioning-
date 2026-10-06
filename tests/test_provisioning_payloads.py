"""Payload builders must keep the production-proven field names."""

import pytest

from app.models.user_request import UserRequest
from app.models.provisioning_task import PersonAssignment, QueueAssignment
from app.services import provisioning
from app.services.provisioning import (
    PersonAssignmentFields,
    PersonAssignmentNotConfigured,
    build_change_payload,
    build_task_payload,
)

DTMB = "Dept of Technology Management and Budget"


def test_change_payload_matches_proven_contract(user_request):
    payload = build_change_payload(user_request, submitter="ircma")

    expected_fixed = {
        "Customer First Name": "Application",
        "Customer Last Name": "Ircm",
        "Customer Company": DTMB,
        "Customer Person ID": "PPL000000228542",
        "First Name": "Application",
        "Last Name": "Ircm",
        "z1D_Action": "CREATE",
        "Impact": "4-Minor/Localized",
        "Urgency": "4-Low",
        "Risk Level": "Risk Level 3",
        "Status": "Draft",
        "Company": DTMB,
        "Location Company": DTMB,
        "Change Type": "Project",
        "Change Timing": "Standard",
        # Change Manager
        "Company3": DTMB,
        "Support Organization": "CIP",
        "Support Group Name": "MCS Security Operations",
        "CAB Manager ( Change Co-ord )": "Thomas Nevai",
        "CAB_Manager_Login": "nevait",
        # Change Coordinator
        "ASCPY": DTMB,
        "ASORG": "CIP",
        "ASGRP": "MCS Security Operations",
        "ASCHG": "Nathaniel Belonga",
        "ASLOGID": "belongan",
    }
    for field_name, value in expected_fixed.items():
        assert payload[field_name] == value, field_name

    assert set(payload) == set(expected_fixed) | {
        "Description",
        "Detailed Description",
    }


def test_cab_manager_field_keeps_inner_spaces(user_request):
    payload = build_change_payload(user_request, submitter="ircma")
    assert "CAB Manager ( Change Co-ord )" in payload
    assert "CAB Manager (Change Co-ord)" not in payload


def test_change_description_content(user_request):
    payload = build_change_payload(user_request, submitter="ircma")
    assert payload["Description"] == "MiSOC onboard - Jane Doe"
    assert "Username: doej" in payload["Detailed Description"]
    assert "Manager: John Smith" in payload["Detailed Description"]


def test_change_description_truncated_to_100_characters():
    user = UserRequest(
        first_name="A" * 80,
        last_name="B" * 80,
        username="x",
        email="x@michigan.gov",
        manager_name="m",
    )
    payload = build_change_payload(user, submitter="ircma")
    assert len(payload["Description"]) == 100
    assert payload["Description"].startswith("MiSOC onboard - AAAA")


def test_request_notes_go_to_detailed_description(user_request):
    user_request.notes = "Starts Monday"
    payload = build_change_payload(user_request, submitter="ircma")
    assert payload["Detailed Description"].endswith("Notes: Starts Monday")


def test_default_task_payload_is_exactly_the_proven_payload():
    payload = build_task_payload(
        parent_number="CRQ000001220383",
        parent_instance_id="AGGGGMP0CNHMJATLXQXRTLXQXRDV2F",
        parent_form_name="CHG:Infrastructure Change",
        task_name="Task",
        notes="Notes",
        submitter="ircma",
        sequence=1,
    )
    assert payload == {
        "values": {
            "TaskName": "Task",
            "Summary": "Task",
            "TaskType": "Manual",
            "RootRequestID": "CRQ000001220383",
            "RootRequestInstanceID": "AGGGGMP0CNHMJATLXQXRTLXQXRDV2F",
            "RootRequestName": "CRQ000001220383",
            "RootRequestMode": "0",
            "RootRequestFormName": "CHG:Infrastructure Change",
            "Submitter": "ircma",
            "Notes": "Notes",
            "Location Company": DTMB,
            "Support Company": DTMB,
            "Assignee Organization": "CIP",
            "Assignee Group": "MCS Security Operations",
            "Status": "Staged",
            "Sequence": "1",
        }
    }


def test_task_payload_uses_queue_assignment():
    payload = build_task_payload(
        "CRQ1", "INST", provisioning.CHANGE_FORM_NAME, "T", "N", "ircma", 7,
        assignment=QueueAssignment("Co", "Org", "Group"),
    )
    values = payload["values"]
    assert values["Support Company"] == "Co"
    assert values["Assignee Organization"] == "Org"
    assert values["Assignee Group"] == "Group"
    assert values["Sequence"] == "7"
    # Location Company stays the proven fixed value.
    assert values["Location Company"] == DTMB


def test_person_assignment_requires_configured_fields():
    person = PersonAssignment("Pat Analyst", "analystp", DTMB, "CIP", "G")
    with pytest.raises(PersonAssignmentNotConfigured):
        build_task_payload(
            "CRQ1", "INST", provisioning.CHANGE_FORM_NAME, "T", "N",
            "ircma", 1, assignment=person,
        )


def test_person_assignment_uses_configured_field_names():
    person = PersonAssignment("Pat Analyst", "analystp", DTMB, "CIP", "G")
    payload = build_task_payload(
        "CRQ1", "INST", provisioning.CHANGE_FORM_NAME, "T", "N", "ircma", 1,
        assignment=person,
        person_fields=PersonAssignmentFields("NameField", "LoginField"),
    )
    values = payload["values"]
    assert values["NameField"] == "Pat Analyst"
    assert values["LoginField"] == "analystp"
    assert values["Assignee Group"] == "G"
