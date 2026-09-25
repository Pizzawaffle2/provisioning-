"""
helix.py behaviour with requests mocked out. No network access.
"""

import pytest

from app.helix import helix
from app.helix.client import (
    FakeHelixClient,
    RealHelixClient,
    extract_instance_id,
    extract_task_id,
)
from tests.conftest import load_fixture


class FakeResponse:
    def __init__(self, status=200, json_data=None, text="", headers=None,
                 url="https://helix.example/api"):
        self.status_code = status
        self._json = json_data
        self.text = text
        self.headers = headers or {}
        self.url = url

    @property
    def ok(self):
        return 200 <= self.status_code < 400

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(helix.time, "sleep", lambda _s: None)


def test_extract_change_number_accepts_interface_capitalization():
    values = load_fixture("change_created.json")["values"]
    assert helix._extract_change_number(values) == "CRQ000001220383"
    assert helix._extract_change_number(
        {"Infrastructure Change ID": "CRQ2"}
    ) == "CRQ2"
    assert helix._extract_change_number(
        {"infrastructure change id": " CRQ3 "}
    ) == "CRQ3"
    assert helix._extract_change_number({"Other": "x"}) is None
    assert helix._extract_change_number(None) is None


def test_extract_ids_from_fixtures():
    assert (
        extract_instance_id(load_fixture("change_record.json"))
        == "AGGGGMP0CNHMJATLXQXRTLXQXRDV2F"
    )
    assert extract_task_id(load_fixture("task_created.json")) == "TAS000008805165"
    assert extract_task_id({"values": {}}) is None


def test_create_change_posts_to_interface_and_polls_location(monkeypatch):
    posted = {}
    pending = {"values": {"Infrastructure Change Id": None}}
    ready = load_fixture("change_created.json")
    gets = [pending, pending, ready]

    def fake_post(url, headers, json, verify, timeout):
        posted.update(url=url, json=json, headers=headers)
        return FakeResponse(201, headers={"Location": "https://h/entry/1"})

    def fake_get(url, headers, verify, timeout):
        assert url == "https://h/entry/1"
        return FakeResponse(200, json_data=gets.pop(0))

    monkeypatch.setattr(helix.requests, "post", fake_post)
    monkeypatch.setattr(helix.requests, "get", fake_get)

    number = helix.create_change("https://h/", "TOKEN", {"A": "b"})

    assert number == "CRQ000001220383"
    assert posted["url"] == (
        "https://h/api/arsys/v1/entry/CHG:ChangeInterface_Create"
    )
    assert posted["json"] == {"values": {"A": "b"}}
    assert posted["headers"]["Authorization"] == "AR-JWT TOKEN"
    assert gets == []


def test_create_change_raises_when_crq_never_populated(monkeypatch):
    monkeypatch.setattr(
        helix.requests, "post",
        lambda *a, **k: FakeResponse(201, headers={"Location": "L"}),
    )
    monkeypatch.setattr(
        helix.requests, "get",
        lambda *a, **k: FakeResponse(200, json_data={"values": {}}),
    )
    with pytest.raises(RuntimeError, match="not populated"):
        helix.create_change("https://h", "T", {})


def test_create_change_http_error(monkeypatch):
    monkeypatch.setattr(
        helix.requests, "post",
        lambda *a, **k: FakeResponse(400, text="bad field"),
    )
    with pytest.raises(RuntimeError, match="HTTP Status: 400"):
        helix.create_change("https://h", "T", {})


def test_get_change_falls_back_to_alternate_capitalization(monkeypatch):
    queries = []
    record = load_fixture("change_record.json")

    def fake_get(url, headers, params, verify, timeout):
        queries.append(params["q"])
        if "Change ID'" in params["q"]:
            return FakeResponse(200, json_data={"entries": []})
        return FakeResponse(200, json_data={"entries": [record]})

    monkeypatch.setattr(helix.requests, "get", fake_get)
    entry = helix.get_change("https://h", "T", "CRQ000001220383")

    assert entry is record
    assert queries[0] == "'Infrastructure Change ID' = \"CRQ000001220383\""
    assert queries[1] == "'Infrastructure Change Id' = \"CRQ000001220383\""


def test_create_task_sends_values_wrapper_and_reads_location(monkeypatch):
    sent = {}
    record = load_fixture("task_created.json")

    def fake_post(url, headers, json, verify, timeout):
        sent.update(url=url, json=json)
        return FakeResponse(201, headers={"Location": "https://h/task/1"})

    monkeypatch.setattr(helix.requests, "post", fake_post)
    monkeypatch.setattr(
        helix.requests, "get",
        lambda *a, **k: FakeResponse(200, json_data=record),
    )

    result = helix.create_task("https://h", "T", {"values": {"TaskName": "x"}})

    assert sent["url"] == "https://h/api/arsys/v1/entry/TMS:Task"
    assert sent["json"] == {"values": {"TaskName": "x"}}
    assert result is record


# ---------------------------------------------------------------------
# RealHelixClient delegates to helix.py
# ---------------------------------------------------------------------

def test_real_client_login_delegation_and_logout(monkeypatch):
    calls = []
    record = load_fixture("change_record.json")
    entries = [{"values": {}}, record]

    monkeypatch.setattr(
        helix, "get_jwt_token",
        lambda base_url, username, password, verify_ssl: calls.append(
            ("login", username)
        ) or "JWT",
    )
    monkeypatch.setattr(
        helix, "create_change",
        lambda base_url, token, change_payload, verify_ssl: "CRQ9",
    )
    monkeypatch.setattr(
        helix, "get_change",
        lambda base_url, token, change_number, verify_ssl: entries.pop(0),
    )
    monkeypatch.setattr(
        helix, "logout",
        lambda base_url, token, verify_ssl: calls.append(("logout", token)),
    )

    client = RealHelixClient("https://h", "ircma", "pw", sleep=lambda s: None)
    assert client.create_change({}) == "CRQ9"
    # First read has no InstanceId, second does.
    assert client.get_change("CRQ9") is record
    client.close()
    client.close()

    assert calls == [("login", "ircma"), ("logout", "JWT")]
    with pytest.raises(RuntimeError):
        client.create_change({})


def test_real_client_rejects_empty_password():
    with pytest.raises(ValueError):
        RealHelixClient("https://h", "ircma", "")


def test_real_client_swallows_logout_failure(monkeypatch):
    monkeypatch.setattr(helix, "get_jwt_token", lambda **k: "JWT")

    def boom(**k):
        raise RuntimeError("logout failed")

    monkeypatch.setattr(helix, "logout", boom)
    RealHelixClient("https://h", "ircma", "pw").close()


def test_fake_client_mimics_helix_normalization():
    client = FakeHelixClient()
    crq = client.create_change({"CAB_Manager_Login": "nevait"})
    entry = client.get_change(crq)
    assert crq.startswith("CRQ")
    assert extract_instance_id(entry)
    task = client.create_task({"values": {
        "Sequence": "1", "RootRequestMode": "0",
        "Assignee Group": "MCS Security Operations",
    }})
    assert task["values"]["RootRequestMode"] == "Real"
    assert task["values"]["Sequence"] == 1
    assert extract_task_id(task).startswith("TAS")
