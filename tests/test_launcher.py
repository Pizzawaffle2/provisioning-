"""
Launcher mode: a one-sitting server on the operator's workstation.
"""

import threading
import urllib.request

from flask.sessions import SecureCookieSessionInterface
from werkzeug.test import Client

import launch
from app.helix.client import FakeHelixClient
from app.webapp import create_app
from config.settings import Settings
from tests.conftest import standard_rows, write_workbook
from tests.test_webapp import FORM, csrf, hidden_fields


def launcher(tmp_path, **settings_kw):
    """A werkzeug Client talking through the launcher's WSGI wrapper."""

    matrix = write_workbook(tmp_path / "m.xlsx", standard_rows(), review_rows=[])
    settings = Settings(
        secret_key="t", matrix_path=matrix,
        execution_store_dir=tmp_path / "ex", **settings_kw,
    )
    stop = threading.Event()
    wsgi, state = launch.build_wsgi(
        settings, operator="desk.user", launch_token="secret-token",
        stop=stop, client_factory=lambda s, p: FakeHelixClient(),
    )
    state["app"].config["TESTING"] = True
    return Client(wsgi), stop, state


def session_csrf(client, app):
    cookie = client.get_cookie("misoc_provisioning")
    serializer = SecureCookieSessionInterface().get_signing_serializer(app)
    return serializer.loads(cookie.value)["csrf"]


def test_pages_require_the_launch_link(tmp_path):
    client, stop, _ = launcher(tmp_path)

    assert client.get("/healthz").status_code == 200
    refused = client.get("/")
    assert refused.status_code == 403
    assert "started for one sitting" in refused.text
    assert client.get("/launch/wrong-token").status_code == 403

    opened = client.get("/launch/secret-token")
    assert opened.status_code == 302
    assert opened.headers["Location"].endswith("/provision")
    assert client.get("/").status_code == 200
    assert not stop.is_set()


def test_workstation_login_is_the_operator_and_shutdown_stops(tmp_path):
    client, stop, state = launcher(
        tmp_path, helix_enabled=True, helix_password="pw",
        authorized_operators=frozenset({"desk.user"}),
    )
    app = state["app"]
    client.get("/launch/secret-token")
    assert "desk.user" in client.get("/").text

    # Live mode: the workstation user is an authorized operator.
    preview = client.post("/preview", data=dict(FORM, csrf=session_csrf(client, app)))
    assert "Create in production Helix" in preview.text
    fields = hidden_fields(preview.text)
    fields["confirmation"] = "CREATE-PROD"
    location = client.post("/execute", data=fields).headers["Location"]
    result = client.get(location).text
    assert "Operator</dt><dd>desk.user" in result
    assert "Finish and close the application" in result

    closed = client.post("/shutdown", data={"csrf": session_csrf(client, app)})
    assert closed.status_code == 200
    assert "Application closed" in closed.text
    assert stop.is_set()


def test_activity_refreshes_idle_clock(tmp_path):
    client, _, state = launcher(tmp_path)
    before = state["last_activity"]
    client.get("/healthz")
    assert state["last_activity"] >= before


def test_shutdown_route_absent_without_launcher(tmp_path):
    matrix = write_workbook(tmp_path / "m.xlsx", standard_rows(), review_rows=[])
    app = create_app(Settings(secret_key="t", matrix_path=matrix,
                              execution_store_dir=tmp_path / "ex"))
    app.config["TESTING"] = True
    client = app.test_client()
    assert client.get("/").status_code == 200  # no launch gate
    assert client.post("/shutdown", data={"csrf": csrf(client)}).status_code == 404
    assert "Finish and close" not in client.get("/").get_data(as_text=True)


def test_main_serves_then_stops_on_idle(tmp_path, monkeypatch):
    matrix = write_workbook(tmp_path / "m.xlsx", standard_rows(), review_rows=[])
    monkeypatch.setenv("MATRIX_PATH", str(matrix))
    monkeypatch.setenv("EXECUTION_STORE_DIR", str(tmp_path / "ex"))
    monkeypatch.setenv("HELIX_ENABLED", "false")
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setattr(launch, "load_dotenv_if_present", lambda: None)
    monkeypatch.setattr(launch.webbrowser, "open", lambda url: True)

    seen = {}
    real_make_server = launch.make_server

    def capture(host, port, app, **kw):
        server = real_make_server(host, port, app, **kw)
        seen["port"] = server.server_port
        return server

    monkeypatch.setattr(launch, "make_server", capture)

    result = {}
    runner = threading.Thread(
        target=lambda: result.setdefault(
            "code", launch.main(["--no-browser", "--idle-minutes", "0.05"])
        )
    )
    runner.start()
    ready = threading.Event()
    for _ in range(50):
        if "port" in seen:
            break
        ready.wait(0.1)
    health = urllib.request.urlopen(
        f"http://127.0.0.1:{seen['port']}/healthz", timeout=5
    )
    assert health.status == 200
    runner.join(timeout=20)
    assert not runner.is_alive()
    assert result["code"] == 0
