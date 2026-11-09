"""
Launcher mode: a one-sitting server on the operator's workstation.
"""

import threading
import time
import urllib.request

from flask.sessions import SecureCookieSessionInterface
from werkzeug.test import Client

import launch
from app.helix.client import FakeHelixClient
from app.webapp import create_app
from config.settings import Settings
from tests.conftest import standard_rows, write_workbook
from tests.test_webapp import FORM, csrf, hidden_fields


class BufferedClient(Client):
    """
    Reads and closes every response like a real WSGI server does, so
    the launcher's request counter is decremented after each call.
    """

    def open(self, *args, **kwargs):
        kwargs.setdefault("buffered", True)
        return super().open(*args, **kwargs)


def launcher(tmp_path, token="secret-token", **settings_kw):
    """A werkzeug Client talking through the launcher's WSGI wrapper."""

    matrix = tmp_path / "m.xlsx"
    if not matrix.exists():
        write_workbook(matrix, standard_rows(), review_rows=[])
    settings = Settings(
        secret_key="t", matrix_path=matrix,
        execution_store_dir=tmp_path / "ex", **settings_kw,
    )
    stop = threading.Event()
    wsgi, state = launch.build_wsgi(
        settings, operator="desk.user", launch_token=token,
        stop=stop, client_factory=lambda s, p: FakeHelixClient(),
    )
    state["app"].config["TESTING"] = True
    return BufferedClient(wsgi), stop, state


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


def test_cookie_from_an_earlier_sitting_does_not_pass(tmp_path):
    first, _, _ = launcher(tmp_path, token="first-sitting")
    first.get("/launch/first-sitting")
    assert first.get("/").status_code == 200
    cookie = first.get_cookie("misoc_provisioning")

    # Same SECRET_KEY, new launcher instance with a new token.
    second, _, _ = launcher(tmp_path, token="second-sitting")
    second.set_cookie("misoc_provisioning", cookie.value)
    assert second.get("/").status_code == 403
    second.get("/launch/second-sitting")
    assert second.get("/").status_code == 200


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
    # The response has been fully delivered: nothing is in flight.
    assert state["tracker"].active == 0


def test_requests_are_counted_and_idle_clock_resets(tmp_path):
    client, _, state = launcher(tmp_path)
    tracker = state["tracker"]
    time.sleep(0.05)
    assert tracker.idle_for() > 0
    client.get("/healthz")
    assert tracker.active == 0
    assert tracker.idle_for() < 0.05


def test_exit_waits_for_an_in_flight_request():
    tracker = launch.ActivityTracker()
    stop = threading.Event()
    tracker.begin()                      # a long execution is running
    stop.set()                           # operator closed from another tab

    finished = {}

    def run():
        finished["reason"] = launch.wait_for_exit(stop, tracker, idle_limit=0, poll=0.01)

    worker = threading.Thread(target=run)
    worker.start()
    worker.join(timeout=0.3)
    assert worker.is_alive()             # still waiting for the request
    tracker.end()
    worker.join(timeout=2)
    assert not worker.is_alive()
    assert finished["reason"] == "stopped"


def test_idle_limit_ignores_time_spent_inside_a_request():
    tracker = launch.ActivityTracker()
    stop = threading.Event()
    tracker.begin()
    started = time.monotonic()

    def finish_later():
        time.sleep(0.3)
        tracker.end()

    threading.Thread(target=finish_later).start()
    reason = launch.wait_for_exit(stop, tracker, idle_limit=0.05, poll=0.01)
    assert reason == "idle"
    # Did not fire while the request was active.
    assert time.monotonic() - started >= 0.3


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
    for _ in range(50):
        if "port" in seen:
            break
        time.sleep(0.1)
    health = urllib.request.urlopen(
        f"http://127.0.0.1:{seen['port']}/healthz", timeout=5
    )
    assert health.status == 200
    runner.join(timeout=20)
    assert not runner.is_alive()
    assert result["code"] == 0
