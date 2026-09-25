import re

import pytest

from app.helix.client import FakeHelixClient
from app.webapp import create_app
from config.settings import Settings
from tests.conftest import standard_rows, task_row, write_workbook


FORM = {
    "lifecycle": "onboard",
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


def test_index_and_form(tmp_path):
    app, _, _ = make_app(tmp_path)
    client = app.test_client()
    page = client.get("/").get_data(as_text=True)
    assert "OFFLINE / FAKE HELIX" in page
    assert "onboard" in page
    form = client.get("/provision").get_data(as_text=True)
    assert 'value="alpha_tool"' in form
    assert 'data-lifecycles="onboard offboard"' in form
    assert client.get("/healthz").get_json() == {"status": "ok"}


def test_matrix_not_configured(tmp_path):
    app = create_app(Settings(secret_key="t", execution_store_dir=tmp_path))
    client = app.test_client()
    assert "MATRIX_PATH is not configured" in client.get("/").get_data(as_text=True)
    token = csrf(client)
    response = client.post("/preview", data=dict(FORM, csrf=token))
    assert response.status_code == 503


def test_post_without_csrf_rejected(tmp_path):
    app, _, _ = make_app(tmp_path)
    assert app.test_client().post("/preview", data=FORM).status_code == 400


def test_preview_valid_plan(tmp_path):
    app, fake, _ = make_app(tmp_path)
    page = preview(app.test_client()).get_data(as_text=True)
    assert "PASS" in page
    assert "Thomas Nevai (nevait)" in page
    assert "Nathaniel Belonga (belongan)" in page
    assert "Create account for Jane Doe" in page
    assert 'action="/execute"' in page
    assert fake.calls == []


def test_preview_invalid_plan_has_no_execute(tmp_path):
    rows = standard_rows() + [task_row("delta_tool", group="TBD")]
    app, _, _ = make_app(tmp_path, rows=rows)
    page = preview(app.test_client()).get_data(as_text=True)
    assert "FAIL" in page
    assert "support_group is marked unresolved" in page
    assert 'action="/execute"' not in page


def test_execute_flow_and_double_submit(tmp_path):
    app, fake, _ = make_app(tmp_path)
    client = app.test_client()
    fields = hidden_fields(preview(client).get_data(as_text=True))

    missing_confirm = client.post("/execute", data=fields)
    assert missing_confirm.status_code == 400
    assert fake.calls == []

    fields["confirm"] = "yes"
    response = client.post("/execute", data=fields)
    assert response.status_code == 302
    location = response.headers["Location"]

    page = client.get(location).get_data(as_text=True)
    assert "Provisioning successful" in page
    assert "CRQ000000000001" in page
    assert "3 / 3" in page
    assert "Fake backend" in page

    again = client.post("/execute", data=fields)
    assert again.headers["Location"] == location
    assert len(fake.changes) == 1


def test_execute_rejects_changed_plan(tmp_path):
    app, fake, _ = make_app(tmp_path)
    client = app.test_client()
    fields = hidden_fields(preview(client).get_data(as_text=True))
    fields["confirm"] = "yes"
    fields["username"] = "someoneelse"
    response = client.post("/execute", data=fields)
    assert response.status_code == 409
    assert fake.calls == []


def test_execute_rejects_invalid_plan(tmp_path):
    rows = [task_row("alpha_tool", group="")]
    app, fake, _ = make_app(tmp_path, rows=rows)
    client = app.test_client()
    data = dict(FORM, csrf=csrf(client), confirm="yes",
                submission_token="a" * 32, fingerprint="x")
    assert client.post("/execute", data=data).status_code == 400
    assert fake.calls == []


def test_partial_failure_result_page(tmp_path):
    app, fake, _ = make_app(tmp_path)
    fake.fail_task_sequences = {2}
    client = app.test_client()
    fields = hidden_fields(preview(client).get_data(as_text=True))
    fields["confirm"] = "yes"
    page = client.get(
        client.post("/execute", data=fields).headers["Location"]
    ).get_data(as_text=True)
    assert "partially completed" in page
    assert "Do not resubmit" in page
    assert "TAS000000000001" in page


def test_live_mode_requires_phrase_and_passes_password(tmp_path):
    app, fake, factory_calls = make_app(
        tmp_path, helix_enabled=True,
        authorized_operators=frozenset({"analyst1"}),
    )
    client = app.test_client()
    client.environ_base["HTTP_X_REMOTE_USER"] = "Analyst1"
    page = preview(client).get_data(as_text=True)
    assert "LIVE HELIX" in page
    assert 'name="helix_password"' in page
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
    page = preview(client).get_data(as_text=True)
    assert expected in page
    assert 'action="/execute"' not in page

    token = csrf(client)
    data = dict(FORM, csrf=token, confirmation="CREATE-PROD",
                submission_token="b" * 32, fingerprint="x")
    response = client.post("/execute", data=data)
    assert response.status_code == 403
    assert factory_calls == []
    assert fake.calls == []


def test_fake_mode_needs_no_operator(tmp_path):
    app, fake, _ = make_app(tmp_path)
    client = app.test_client()
    fields = hidden_fields(preview(client).get_data(as_text=True))
    fields["confirm"] = "yes"
    assert client.post("/execute", data=fields).status_code == 302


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


def test_login_failure_releases_token(tmp_path):
    app, _, _ = make_app(tmp_path)
    calls = []

    def failing_factory(settings, password):
        calls.append(1)
        raise RuntimeError("Helix authentication failed.")

    app2 = create_app(app.config["SETTINGS"], client_factory=failing_factory)
    client = app2.test_client()
    fields = hidden_fields(preview(client).get_data(as_text=True))
    fields["confirm"] = "yes"
    first = client.post("/execute", data=fields)
    assert first.status_code == 502
    assert "Nothing was created" in first.get_data(as_text=True)
    # Token was released so the analyst can retry the same preview.
    assert client.post("/execute", data=fields).status_code == 502
    assert len(calls) == 2


def test_unknown_result(tmp_path):
    app, _, _ = make_app(tmp_path)
    client = app.test_client()
    assert client.get("/result/" + "f" * 32).status_code == 404
    assert client.get("/result/../../etc").status_code == 404
