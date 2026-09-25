# =====================================================================
# FILE: app/helix/helix.py
# =====================================================================

import json
import time
from urllib.parse import quote

import requests


# =====================================================================
# AUTHENTICATION
# =====================================================================

def get_jwt_token(
    base_url: str,
    username: str,
    password: str,
    verify_ssl: bool = True,
) -> str:
    """
    Authenticate with BMC Helix and return a JWT token.
    """

    url = (
        f"{base_url.rstrip('/')}"
        "/api/jwt/login"
    )

    response = requests.post(
        url,
        data={
            "username": username,
            "password": password,
        },
        headers={
            "Content-Type":
                "application/x-www-form-urlencoded",
        },
        verify=verify_ssl,
        timeout=30,
    )

    if not response.ok:

        raise RuntimeError(
            "Helix authentication failed.\n"
            f"HTTP Status: {response.status_code}\n"
            f"URL: {response.url}\n"
            f"Response: {response.text}"
        )

    token = response.text.strip()

    if not token:

        raise RuntimeError(
            "Helix authentication succeeded but "
            "no JWT token was returned."
        )

    return token


# =====================================================================
# HEADERS
# =====================================================================

def build_headers(
    token: str,
) -> dict:
    """
    Build standard Helix REST headers.
    """

    return {
        "Authorization":
            f"AR-JWT {token}",

        "Content-Type":
            "application/json",

        "Accept":
            "application/json",
    }


# =====================================================================
# LOGOUT
# =====================================================================

def logout(
    base_url: str,
    token: str,
    verify_ssl: bool = True,
) -> None:
    """
    Logout of Helix.
    """

    url = (
        f"{base_url.rstrip('/')}"
        "/api/jwt/logout"
    )

    response = requests.post(
        url,
        headers=build_headers(
            token
        ),
        verify=verify_ssl,
        timeout=30,
    )

    if not response.ok:

        raise RuntimeError(
            "Helix logout failed.\n"
            f"HTTP Status: {response.status_code}\n"
            f"URL: {response.url}\n"
            f"Response: {response.text}"
        )


# =====================================================================
# CHANGE NUMBER EXTRACTION
# =====================================================================

def _extract_change_number(
    values: dict,
):
    """
    Extract the CRQ number from a CHG:ChangeInterface_Create record.

    Production has been observed returning:

        Infrastructure Change Id

    rather than:

        Infrastructure Change ID

    Treat field-name capitalization as non-semantic.

    Examples accepted:

        Infrastructure Change ID
        Infrastructure Change Id
        infrastructure change id
    """

    if not isinstance(
        values,
        dict,
    ):
        return None

    for field_name, value in values.items():

        normalized_name = (
            str(field_name)
            .strip()
            .lower()
        )

        if (
            normalized_name
            == "infrastructure change id"
            and value
        ):

            return str(
                value
            ).strip()

    return None


# =====================================================================
# CREATE CHANGE REQUEST
# =====================================================================

def create_change(
    base_url: str,
    token: str,
    change_payload: dict,
    verify_ssl: bool = True,
) -> str:
    """
    Create a Change Request through:

        CHG:ChangeInterface_Create

    Returns:

        CRQxxxxxxxxxxxx

    Production behavior:

    1. POST to CHG:ChangeInterface_Create.
    2. AR returns the interface entry in the Location header.
    3. Retrieve that interface record.
    4. Wait for workflow to populate the Infrastructure Change Id.
    """

    form_name = (
        "CHG:ChangeInterface_Create"
    )

    encoded_form_name = quote(
        form_name,
        safe=":",
    )

    url = (
        f"{base_url.rstrip('/')}"
        f"/api/arsys/v1/entry/"
        f"{encoded_form_name}"
    )

    response = requests.post(
        url,
        headers=build_headers(
            token
        ),
        json={
            "values":
                change_payload,
        },
        verify=verify_ssl,
        timeout=60,
    )

    if not response.ok:

        raise RuntimeError(
            "Change Request creation failed.\n"
            f"HTTP Status: {response.status_code}\n"
            f"URL: {response.url}\n"
            f"Response: {response.text}\n"
            "Payload:\n"
            f"{json.dumps(change_payload, indent=2)}"
        )

    # =================================================================
    # GET INTERFACE ENTRY LOCATION
    # =================================================================

    location = response.headers.get(
        "Location"
    )

    if not location:

        # Some AR configurations return the entry directly.
        try:

            response_data = response.json()

            values = response_data.get(
                "values",
                {},
            )

            change_number = (
                _extract_change_number(
                    values
                )
            )

            if change_number:

                return change_number

        except ValueError:
            pass

        raise RuntimeError(
            "Change interface entry was created, "
            "but Helix did not return a Location header."
        )

    # =================================================================
    # RETRIEVE INTERFACE RECORD
    #
    # Workflow can populate the CRQ number asynchronously, so retry
    # briefly before treating it as a failure.
    # =================================================================

    last_record = None

    for attempt in range(
        10
    ):

        interface_response = requests.get(
            location,
            headers=build_headers(
                token
            ),
            verify=verify_ssl,
            timeout=30,
        )

        if not interface_response.ok:

            raise RuntimeError(
                "The Change interface entry was created, "
                "but retrieving the interface record failed.\n"
                f"HTTP Status: "
                f"{interface_response.status_code}\n"
                f"URL: {interface_response.url}\n"
                f"Response: {interface_response.text}"
            )

        try:

            last_record = (
                interface_response.json()
            )

        except ValueError as exc:

            raise RuntimeError(
                "The Change interface entry was created, "
                "but its response was not valid JSON.\n"
                f"Response: "
                f"{interface_response.text}"
            ) from exc

        values = last_record.get(
            "values",
            {},
        )

        change_number = (
            _extract_change_number(
                values
            )
        )

        if change_number:

            return change_number

        if attempt < 9:

            time.sleep(
                1
            )

    # =================================================================
    # NO CRQ NUMBER FOUND
    # =================================================================

    raise RuntimeError(
        "The Change interface entry was created, "
        "but an Infrastructure Change ID was not populated.\n"
        "Returned interface record:\n"
        f"{json.dumps(last_record, indent=2, default=str)}"
    )


# =====================================================================
# GET CHANGE REQUEST
# =====================================================================

def get_change(
    base_url: str,
    token: str,
    change_number: str,
    verify_ssl: bool = True,
) -> dict:
    """
    Retrieve the actual:

        CHG:Infrastructure Change

    record for a CRQ number.

    Returns the complete AR entry.

    This operation is READ-ONLY.
    """

    form_name = (
        "CHG:Infrastructure Change"
    )

    encoded_form_name = quote(
        form_name,
        safe=":",
    )

    url = (
        f"{base_url.rstrip('/')}"
        f"/api/arsys/v1/entry/"
        f"{encoded_form_name}"
    )

    # -----------------------------------------------------------------
    # Normal field name used by CHG:Infrastructure Change.
    # -----------------------------------------------------------------

    qualifications = [
        (
            "'Infrastructure Change ID' = "
            f"\"{change_number}\""
        ),
        (
            "'Infrastructure Change Id' = "
            f"\"{change_number}\""
        ),
    ]

    last_response = None

    for qualification in qualifications:

        response = requests.get(
            url,
            headers=build_headers(
                token
            ),
            params={
                "q":
                    qualification,

                "limit":
                    1,
            },
            verify=verify_ssl,
            timeout=60,
        )

        last_response = response

        if not response.ok:

            # Try alternate capitalization before failing.
            continue

        try:

            data = response.json()

        except ValueError as exc:

            raise RuntimeError(
                "Change retrieval returned invalid JSON.\n"
                f"HTTP Status: {response.status_code}\n"
                f"URL: {response.url}\n"
                f"Response: {response.text}"
            ) from exc

        entries = data.get(
            "entries",
            [],
        )

        if entries:

            return entries[0]

    if (
        last_response is not None
        and not last_response.ok
    ):

        raise RuntimeError(
            "Change Request lookup failed.\n"
            f"HTTP Status: {last_response.status_code}\n"
            f"URL: {last_response.url}\n"
            f"Response: {last_response.text}"
        )

    raise RuntimeError(
        "Change Request was not found.\n"
        f"CRQ: {change_number}"
    )


# =====================================================================
# CREATE INCIDENT
# =====================================================================

def create_incident(
    base_url: str,
    token: str,
    incident_payload: dict,
    verify_ssl: bool = True,
) -> dict:
    """
    Create an incident through:

        HPD:IncidentInterface_Create
    """

    form_name = (
        "HPD:IncidentInterface_Create"
    )

    encoded_form_name = quote(
        form_name,
        safe=":",
    )

    url = (
        f"{base_url.rstrip('/')}"
        f"/api/arsys/v1/entry/"
        f"{encoded_form_name}"
    )

    response = requests.post(
        url,
        headers=build_headers(
            token
        ),
        json={
            "values":
                incident_payload,
        },
        verify=verify_ssl,
        timeout=60,
    )

    if not response.ok:

        raise RuntimeError(
            "Incident creation failed.\n"
            f"HTTP Status: {response.status_code}\n"
            f"URL: {response.url}\n"
            f"Response: {response.text}"
        )

    location = response.headers.get(
        "Location"
    )

    if not location:

        try:

            return response.json()

        except ValueError:

            return {
                "response":
                    response.text,
            }

    entry_response = requests.get(
        location,
        headers=build_headers(
            token
        ),
        verify=verify_ssl,
        timeout=30,
    )

    if not entry_response.ok:

        raise RuntimeError(
            "Incident was created, but retrieving "
            "the interface entry failed.\n"
            f"HTTP Status: "
            f"{entry_response.status_code}\n"
            f"URL: {entry_response.url}\n"
            f"Response: {entry_response.text}"
        )

    return entry_response.json()


# =====================================================================
# CREATE TASK
# =====================================================================

def create_task(
    base_url: str,
    token: str,
    task_payload: dict,
    verify_ssl: bool = True,
) -> dict:
    """
    Create a task directly through:

        TMS:Task

    task_payload should already contain the outer:

        {
            "values": {
                ...
            }
        }

    structure.
    """

    form_name = (
        "TMS:Task"
    )

    encoded_form_name = quote(
        form_name,
        safe=":",
    )

    url = (
        f"{base_url.rstrip('/')}"
        f"/api/arsys/v1/entry/"
        f"{encoded_form_name}"
    )

    response = requests.post(
        url,
        headers=build_headers(
            token
        ),
        json=task_payload,
        verify=verify_ssl,
        timeout=60,
    )

    if not response.ok:

        raise RuntimeError(
            "Task creation failed.\n"
            f"HTTP Status: {response.status_code}\n"
            f"URL: {response.url}\n"
            f"Response: {response.text}\n"
            "Payload:\n"
            f"{json.dumps(task_payload, indent=2)}"
        )

    location = response.headers.get(
        "Location"
    )

    if not location:

        try:

            return response.json()

        except ValueError:

            return {
                "response":
                    response.text,
            }

    task_response = requests.get(
        location,
        headers=build_headers(
            token
        ),
        verify=verify_ssl,
        timeout=30,
    )

    if not task_response.ok:

        raise RuntimeError(
            "Task was created, but retrieving "
            "the Task record failed.\n"
            f"HTTP Status: "
            f"{task_response.status_code}\n"
            f"URL: {task_response.url}\n"
            f"Response: {task_response.text}"
        )

    return task_response.json()


# =====================================================================
# ATTACH FILE
# =====================================================================

def attach_file(
    base_url: str,
    token: str,
    form_name: str,
    entry_id: str,
    field_name: str,
    file_path: str,
    verify_ssl: bool = True,
) -> requests.Response:
    """
    Attach a file to an attachment field on an AR System record.

    This helper is retained for the existing MiSOC incident/task
    workflow.

    The caller is responsible for supplying the correct target form,
    entry ID, and attachment field name.
    """

    encoded_form_name = quote(
        form_name,
        safe=":",
    )

    encoded_entry_id = quote(
        entry_id,
        safe="",
    )

    url = (
        f"{base_url.rstrip('/')}"
        f"/api/arsys/v1/entry/"
        f"{encoded_form_name}/"
        f"{encoded_entry_id}"
    )

    headers = {
        "Authorization":
            f"AR-JWT {token}",
    }

    with open(
        file_path,
        "rb",
    ) as file_handle:

        files = {
            "attach":
                file_handle,
        }

        values = {
            "values":
                json.dumps({
                    field_name:
                        file_path,
                })
        }

        response = requests.put(
            url,
            headers=headers,
            data=values,
            files=files,
            verify=verify_ssl,
            timeout=120,
        )

    if not response.ok:

        raise RuntimeError(
            "File attachment failed.\n"
            f"HTTP Status: {response.status_code}\n"
            f"URL: {response.url}\n"
            f"Response: {response.text}"
        )

    return response