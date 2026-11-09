"""
End-to-end tests of the Flask UI with the fake Helix client. Every
workbook is synthetic; no network access.
"""

import json
import re

import pytest
from werkzeug.datastructures import MultiDict

from app.helix.client import FakeHelixClient
from app.webapp import create_app
from config.settings import Settings
from tests.conftest import standard_rows, task_row, write_workbook


FORM = {
    "lifecycle": "onboard",
    "scope": "all",
    "first_name": "Jane",
    "last_name": "Doe",
    "username": "doej",
    "email": "doej@michigan.gov",
    "manager_name": "John Smith",
    "notes": "",
}


def make_app(tmp_path, rows=None, **settings_kw):
    matrix = write_workbook(
        tmp_path / "matrix.xlsx", rows or standard_rows(), review_rows=[]
    )
    fake = FakeHelixClient()
    factory_calls = []

    def factory(settings, password):
        factory_calls.append(password)
        return fake

    settings = Settings(
        secret_key="test",
        matrix_path=matrix,
        execution_store_dir=tmp_path / "executions",
        **settings_kw,
    )
    app = create_app(settings, client_factory=factory)
    app.config["TESTING"] = True
    return app, fake, factory_calls


def csrf(client):
    client.get("/provision")
    with client.session_transaction() as session:
        return session["csrf"]


def hidden_fields(html):
    return dict(
        re.findall(r'type="hidden" name="([a-z_]+)" value="([^"]*)"', html)
    )


def preview(client, **overrides):
    data = dict(FORM, csrf=csrf(client), **overrides)
    return client.post("/preview", data=data)


def run_to_result(client, fake=None, **overrides):
    """Preview, confirm (offline), follow the redirect, return the page."""

    fields = hidden_fields(preview(client, **overrides).get_data(as_text=True))
    fields["confirm"] = "yes"
    response = client.post("/execute", data=fields)
    assert response.status_code == 302, response.get_data(as_text=True)
    return client.get(response.headers["Location"]).get_data(as_text=True)


# ---------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------

def test_home_form_history_and_health(tmp_path):
    app, _, _ = make_app(tmp_path)
    client = app.test_client()

    home = client.get("/").get_data(as_text=True)
    assert "Offline &middot; Simulation" in home
    assert "Offline mode." in home
    assert "No executions yet" in home
    assert "Onboarding</dt>" in home and "Offboarding</dt>" in home

    form = client.get("/provision").get_data(as_text=True)
    assert 'value="alpha_tool"' in form
    assert 'data-lifecycles="onboard offboard"' in form
    assert 'data-lifecycles="onboard"' in form  # charlie_tool
    assert 'maxlength="60"' in form

    history = client.get("/history").get_data(as_text=True)
    assert "No executions recorded yet" in history

    assert client.get("/healthz").get_json() == {"status": "ok", "mode": "offline"}


def test_security_headers_and_no_store(tmp_path):
    app, _, _ = make_app(tmp_path)
    response = app.test_client().get("/")
    assert response.headers["Content-Security-Policy"].startswith(
        "default-src 'self'"
    )
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Cache-Control"] == "no-store"
    cookie = response.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie


def test_matrix_not_configured(tmp_path):
    app = create_app(Settings(secret_key="t", execution_store_dir=tmp_path))
    client = app.test_client()
    assert "MATRIX_PATH is not configured" in client.get("/").get_data(as_text=True)
    token = csrf(client)
    response = client.post("/preview", data=dict(FORM, csrf=token))
    assert response.status_code == 503
    assert "Lifecycle matrix unavailable" in response.get_data(as_text=True)


def test_malformed_workbook_is_reported_not_crashed(tmp_path):
    (tmp_path / "broken.xlsx").write_bytes(b"not a workbook")
    app = create_app(Settings(
        secret_key="t",
        matrix_path=tmp_path / "broken.xlsx",
        execution_store_dir=tmp_path,
    ))
    page = app.test_client().get("/").get_data(as_text=True)
    assert "Unavailable" in page
    assert "Could not open matrix workbook" in page


def test_not_found_renders_error_page(tmp_path):
    app, _, _ = make_app(tmp_path)
    response = app.test_client().get("/nowhere")
    assert response.status_code == 404
    assert "does not exist" in response.get_data(as_text=True)


def test_unexpected_error_shows_generic_page_without_details(tmp_path):
    app, _, _ = make_app(tmp_path)
    app.config["TESTING"] = False

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret internal detail")

    response = app.test_client().get("/boom")
    page = response.get_data(as_text=True)
    assert response.status_code == 500
    assert "Something went wrong" in page
    assert "secret internal detail" not in page


def test_debug_mode_is_refused_in_production(tmp_path):
    app, _, _ = make_app(tmp_path, app_env="production")
    app.debug = True
    assert app.test_client().get("/").status_code == 500
    app.debug = False
    assert app.test_client().get("/").status_code == 200


# ---------------------------------------------------------------------
# Form and preview
# ---------------------------------------------------------------------

def test_post_without_csrf_rejected(tmp_path):
    app, _, _ = make_app(tmp_path)
    response = app.test_client().post("/preview", data=FORM)
    assert response.status_code == 400
    assert "form session expired" in response.get_data(as_text=True)


def test_form_errors_are_shown_inline(tmp_path):
    app, fake, _ = make_app(tmp_path)
    client = app.test_client()
    response = preview(client, first_name="", email="nope", username="a b")
    page = response.get_data(as_text=True)
    assert response.status_code == 400
    assert "First name is required." in page
    assert "not a valid address" in page
    assert "Username must not contain spaces." in page
    # The form is re-rendered with the operator's other values kept.
    assert 'value="Doe"' in page
    assert 'action="/execute"' not in page
    assert fake.calls == []


def test_overlong_input_is_rejected(tmp_path):
    app, _, _ = make_app(tmp_path)
    response = preview(app.test_client(), notes="x" * 2001)
    assert response.status_code == 400
    assert "Notes must be 2000 characters or fewer" in response.get_data(
        as_text=True
    )


def test_selected_scope_requires_a_resource(tmp_path):
    app, _, _ = make_app(tmp_path)
    response = preview(app.test_client(), scope="selected")
    assert response.status_code == 400
    assert "Select at least one resource" in response.get_data(as_text=True)


def test_scope_all_ignores_stray_selections(tmp_path):
    app, _, _ = make_app(tmp_path)
    client = app.test_client()
    data = dict(FORM, csrf=csrf(client), scope="all")
    page = client.post(
        "/preview", data=MultiDict([*data.items(), ("tools", "bravo_tool")])
    ).get_data(as_text=True)
    assert "All applicable tasks" in page
    assert "Tasks (3)" in page


def test_preview_valid_plan(tmp_path):
    app, fake, _ = make_app(tmp_path)
    page = preview(app.test_client()).get_data(as_text=True)
    assert "Ready to execute" in page
    assert "Thomas Nevai (nevait)" in page
    assert "Nathaniel Belonga (belongan)" in page
    assert "Create account for Jane Doe" in page
    assert 'action="/execute"' in page
    assert "Run simulation" in page
    assert "Create in production" not in page
    assert fake.calls == []


def test_preview_selected_resources(tmp_path):
    app, _, _ = make_app(tmp_path)
    client = app.test_client()
    data = dict(FORM, csrf=csrf(client), scope="selected")
    page = client.post(
        "/preview", data=MultiDict([*data.items(), ("tools", "bravo_tool")])
    ).get_data(as_text=True)
    assert "Tasks (1)" in page
    assert "Selected: bravo_tool" in page
    assert 'type="hidden" name="tools" value="bravo_tool"' in page


def test_preview_invalid_plan_has_no_execute(tmp_path):
    rows = standard_rows() + [task_row("delta_tool", group="TBD")]
    app, _, _ = make_app(tmp_path, rows=rows)
    page = preview(app.test_client()).get_data(as_text=True)
    assert "Blocked: 1 error" in page
    assert "support_group is marked unresolved" in page
    assert 'action="/execute"' not in page


def test_edit_request_repopulates_form(tmp_path):
    app, _, _ = make_app(tmp_path)
    client = app.test_client()
    fields = hidden_fields(preview(client, notes="Starts Monday").get_data(as_text=True))
    page = client.post("/provision", data=fields).get_data(as_text=True)
    assert 'value="Jane"' in page
    assert ">Starts Monday</textarea>" in page


# ---------------------------------------------------------------------
# Execution (offline)
# ---------------------------------------------------------------------

def test_execute_flow_double_submit_and_history(tmp_path):
    app, fake, _ = make_app(tmp_path)
    client = app.test_client()
    fields = hidden_fields(preview(client).get_data(as_text=True))
    assert "fingerprint" not in fields  # kept server-side in the session

    missing_confirm = client.post("/execute", data=fields)
    assert missing_confirm.status_code == 400
    assert fake.calls == []

    fields["confirm"] = "yes"
    response = client.post("/execute", data=fields)
    assert response.status_code == 302
    location = response.headers["Location"]

    page = client.get(location).get_data(as_text=True)
    assert "Provisioning completed" in page
    assert "CRQ000000000001" in page
    assert "3 of 3 tasks created" in page
    assert "Offline simulation." in page
    assert "Plain-text summary" in page

    # A double-click or re-post returns the same result, no second CRQ.
    again = client.post("/execute", data=fields)
    assert again.headers["Location"] == location
    assert len(fake.changes) == 1

    history = client.get("/history").get_data(as_text=True)
    assert "CRQ000000000001" in history
    assert "Jane Doe" in history
    assert location in history
    home = client.get("/").get_data(as_text=True)
    assert "CRQ000000000001" in home


def test_execute_rejects_changed_request(tmp_path):
    app, fake, _ = make_app(tmp_path)
    client = app.test_client()
    fields = hidden_fields(preview(client).get_data(as_text=True))
    fields["confirm"] = "yes"
    fields["username"] = "someoneelse"
    response = client.post("/execute", data=fields)
    assert response.status_code == 409
    assert "changed since it was previewed" in response.get_data(as_text=True)
    assert fake.calls == []


def test_execute_rejects_changed_matrix(tmp_path):
    app, fake, _ = make_app(tmp_path)
    client = app.test_client()
    fields = hidden_fields(preview(client).get_data(as_text=True))
    fields["confirm"] = "yes"

    # The workbook changes between preview and execute.
    import os, time
    path = tmp_path / "matrix.xlsx"
    write_workbook(path, standard_rows() + [task_row("new_tool", sequence=9)],
                   review_rows=[])
    os.utime(path, (time.time() + 5, time.time() + 5))

    response = client.post("/execute", data=fields)
    assert response.status_code == 409
    assert fake.calls == []


def test_execute_requires_preview_from_same_session(tmp_path):
    app, fake, _ = make_app(tmp_path)
    first = app.test_client()
    fields = hidden_fields(preview(first).get_data(as_text=True))
    fields["confirm"] = "yes"

    other = app.test_client()
    fields["csrf"] = csrf(other)
    response = other.post("/execute", data=fields)
    assert response.status_code == 409
    assert "no longer valid" in response.get_data(as_text=True)
    assert fake.calls == []


def test_execute_rejects_invalid_plan(tmp_path):
    rows = [task_row("alpha_tool", group="")]
    app, fake, _ = make_app(tmp_path, rows=rows)
    client = app.test_client()
    data = dict(FORM, csrf=csrf(client), confirm="yes",
                submission_token="a" * 32)
    assert client.post("/execute", data=data).status_code == 400
    assert fake.calls == []


def test_partial_failure_result_page(tmp_path):
    app, fake, _ = make_app(tmp_path)
    fake.fail_task_sequences = {2}
    page = run_to_result(app.test_client())
    assert "Provisioning partially completed" in page
    assert "Do not resubmit" in page
    assert "TAS000000000001" in page
    assert "Not attempted" in page
    assert "Task creation failed" in page
    # Enough to recreate the remaining tasks by hand, from this page alone.
    assert "Routed to: Dept of Technology Management and Budget / Other Org / Other Group" in page
    assert "Task notes for manual creation" in page
    assert "Tasks to complete by hand" in page


def test_crq_failure_result_page(tmp_path):
    app, fake, _ = make_app(tmp_path)
    fake.fail_change = True
    page = run_to_result(app.test_client())
    assert "Provisioning failed" in page
    assert "No Change Request was created" in page


def test_person_assignment_executes_when_configured(tmp_path):
    rows = [
        task_row("alpha_tool", sequence=1),
        task_row("bravo_tool", sequence=2, assignment="Person",
                 assignee_name="Pat Analyst", assignee_login="analystp"),
    ]
    app, fake, _ = make_app(
        tmp_path, rows=rows,
        tms_assignee_name_field="Assignee",
        tms_assignee_login_field="Assigned To",
    )
    page = run_to_result(app.test_client())
    assert "Provisioning completed" in page
    assert fake.tasks[1]["values"]["Assigned To"] == "analystp"
    assert fake.tasks[1]["values"]["Assignee"] == "Pat Analyst"


def test_person_assignment_blocked_when_not_configured(tmp_path):
    rows = [task_row("bravo_tool", assignment="Person",
                     assignee_name="Pat Analyst", assignee_login="analystp")]
    app, fake, _ = make_app(tmp_path, rows=rows)
    page = preview(app.test_client()).get_data(as_text=True)
    assert "Blocked" in page
    assert "live-validated" in page
    assert 'action="/execute"' not in page


# ---------------------------------------------------------------------
# Live mode
# ---------------------------------------------------------------------

def test_live_mode_requires_phrase_and_passes_password(tmp_path):
    app, fake, factory_calls = make_app(
        tmp_path, helix_enabled=True,
        authorized_operators=frozenset({"analyst1"}),
    )
    client = app.test_client()
    client.environ_base["HTTP_X_REMOTE_USER"] = "Analyst1"
    page = preview(client).get_data(as_text=True)
    assert "Live &middot; Production Helix" in page
    assert "Create in production Helix" in page
    assert 'name="helix_password"' in page
    assert "Executing as <strong>Analyst1</strong>" in page
    fields = hidden_fields(page)

    fields["confirmation"] = "yes"
    assert client.post("/execute", data=fields).status_code == 400
    assert factory_calls == []

    fields["confirmation"] = "CREATE-PROD"
    fields["helix_password"] = "pw"
    assert client.post("/execute", data=fields).status_code == 302
    assert factory_calls == ["pw"]
    assert len(fake.changes) == 1
    record = client.get(
        client.post("/execute", data=fields).headers["Location"]
    ).get_data(as_text=True)
    assert "Operator</dt><dd>Analyst1" in record


def test_live_mode_with_env_password_has_no_password_field(tmp_path):
    app, _, _ = make_app(
        tmp_path, helix_enabled=True, helix_password="env",
        authorized_operators=frozenset({"analyst1"}),
    )
    client = app.test_client()
    client.environ_base["REMOTE_USER"] = "analyst1"
    page = preview(client).get_data(as_text=True)
    assert 'name="helix_password"' not in page
    assert 'action="/execute"' in page


@pytest.mark.parametrize(
    "operators, identity, expected",
    [
        (frozenset(), "analyst1", "no AUTHORIZED_OPERATORS"),
        (frozenset({"analyst1"}), None, "identified operator"),
        (frozenset({"analyst1"}), "intruder", "not authorized"),
    ],
)
def test_live_execution_requires_authorized_operator(
    tmp_path, operators, identity, expected
):
    app, fake, factory_calls = make_app(
        tmp_path, helix_enabled=True, helix_password="env-pw",
        authorized_operators=operators,
    )
    client = app.test_client()
    if identity:
        client.environ_base["HTTP_X_REMOTE_USER"] = identity
    assert expected in client.get("/").get_data(as_text=True)
    page = preview(client).get_data(as_text=True)
    assert expected in page
    assert 'action="/execute"' not in page

    token = csrf(client)
    data = dict(FORM, csrf=token, confirmation="CREATE-PROD",
                submission_token="b" * 32)
    response = client.post("/execute", data=data)
    assert response.status_code == 403
    assert factory_calls == []
    assert fake.calls == []


def test_identity_header_ignored_from_untrusted_address(tmp_path):
    app, _, _ = make_app(
        tmp_path, helix_enabled=True, helix_password="env-pw",
        authorized_operators=frozenset({"analyst1"}),
        trusted_proxy_ips=frozenset({"10.1.2.3"}),
    )
    client = app.test_client()
    client.environ_base["HTTP_X_REMOTE_USER"] = "analyst1"
    assert "identified operator" in client.get("/").get_data(as_text=True)

    client.environ_base["REMOTE_ADDR"] = "10.1.2.3"
    assert "identified operator" not in client.get("/").get_data(as_text=True)

    # REMOTE_USER from the WSGI server is always trusted.
    del client.environ_base["REMOTE_ADDR"]
    client.environ_base["REMOTE_USER"] = "analyst1"
    assert "identified operator" not in client.get("/").get_data(as_text=True)


def test_fake_mode_needs_no_operator(tmp_path):
    app, fake, _ = make_app(tmp_path)
    client = app.test_client()
    fields = hidden_fields(preview(client).get_data(as_text=True))
    fields["confirm"] = "yes"
    assert client.post("/execute", data=fields).status_code == 302


# ---------------------------------------------------------------------
# Failure handling around execution
# ---------------------------------------------------------------------

class CrashingClient(FakeHelixClient):
    def create_task(self, task_payload):
        if int(task_payload["values"]["Sequence"]) == 2:
            raise KeyboardInterrupt("worker killed")
        return super().create_task(task_payload)


def test_record_survives_crash_mid_run(tmp_path):
    crashing = CrashingClient()
    app, _, _ = make_app(tmp_path)
    app2 = create_app(
        app.config["SETTINGS"], client_factory=lambda s, p: crashing
    )
    app2.config["TESTING"] = True
    client = app2.test_client()
    fields = hidden_fields(preview(client).get_data(as_text=True))
    fields["confirm"] = "yes"
    with pytest.raises(KeyboardInterrupt):
        client.post("/execute", data=fields)

    # Resubmitting finds the checkpointed record instead of a 404 or a
    # second CRQ.
    response = client.post("/execute", data=fields)
    assert response.status_code == 302
    page = client.get(response.headers["Location"]).get_data(as_text=True)
    assert "did not finish" in page
    assert "CRQ000000000001" in page
    assert "TAS000000000001" in page
    assert len(crashing.changes) == 1

    # The unfinished record is also visible in history.
    assert "Did not finish" in client.get("/history").get_data(as_text=True)


def test_login_failure_releases_token_and_keeps_preview(tmp_path):
    app, _, _ = make_app(tmp_path)
    calls = []

    def failing_factory(settings, password):
        calls.append(1)
        raise RuntimeError("Helix authentication failed.\nHTTP Status: 401")

    app2 = create_app(app.config["SETTINGS"], client_factory=failing_factory)
    app2.config["TESTING"] = True
    client = app2.test_client()
    fields = hidden_fields(preview(client).get_data(as_text=True))
    fields["confirm"] = "yes"
    first = client.post("/execute", data=fields)
    page = first.get_data(as_text=True)
    assert first.status_code == 502
    assert "Nothing was created" in page
    assert "HTTP Status: 401" in page  # technical details for troubleshooting
    # Token and preview were kept so the operator can simply retry.
    assert client.post("/execute", data=fields).status_code == 502
    assert len(calls) == 2


def test_unknown_result(tmp_path):
    app, _, _ = make_app(tmp_path)
    client = app.test_client()
    assert client.get("/result/" + "f" * 32).status_code == 404
    assert client.get("/result/../../etc").status_code == 404


def test_history_skips_unreadable_records(tmp_path):
    app, _, _ = make_app(tmp_path)
    client = app.test_client()
    run_to_result(client)
    store_dir = tmp_path / "executions"
    (store_dir / ("0" * 32 + ".json")).write_text("{not json", encoding="utf-8")
    (store_dir / "notes.txt").write_text("ignored", encoding="utf-8")
    page = client.get("/history").get_data(as_text=True)
    assert page.count("CRQ000000000001") == 1
    assert "1 most recent execution" in page


def test_execution_record_contains_no_secrets(tmp_path):
    app, _, _ = make_app(
        tmp_path, helix_enabled=True,
        authorized_operators=frozenset({"analyst1"}),
    )
    client = app.test_client()
    client.environ_base["REMOTE_USER"] = "analyst1"
    fields = hidden_fields(preview(client).get_data(as_text=True))
    fields.update(confirmation="CREATE-PROD", helix_password="s3cret-pw")
    client.post("/execute", data=fields)
    records = list((tmp_path / "executions").glob("*.json"))
    assert len(records) == 1
    text = records[0].read_text(encoding="utf-8")
    assert "s3cret-pw" not in text
    data = json.loads(text)
    assert data["operator"] == "analyst1"
    assert data["backend"] == "fake"
