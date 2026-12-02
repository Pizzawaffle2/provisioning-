# =====================================================================
# FILE: tests/test_console.py
# =====================================================================
"""
The interactive console, driven end to end with scripted input.

All workbooks are the synthetic ones from conftest; no terminal, no
network, no color (color=False keeps assertions plain-text).
"""

import io
from typing import List, Optional

import pytest

from app.cli.console import Console, Palette, PromptCancelled
from app.helix.client import FakeHelixClient
from config.settings import Settings
from tests.conftest import standard_rows, write_workbook


class ScriptedInput:
    """Feed canned answers; raise if the console asks more than given."""

    def __init__(self, answers: List[str]) -> None:
        self.answers = list(answers)
        self.prompts: List[str] = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.answers:
            raise AssertionError(f"Unexpected prompt: {prompt!r}")
        answer = self.answers.pop(0)
        if answer is KeyboardInterrupt:
            raise KeyboardInterrupt()
        return answer


def make_console(
    tmp_path,
    answers: List[str],
    helix_enabled: bool = False,
    authorized: str = "",
    operator: str = "tester",
    client_factory=None,
    helix_password: Optional[str] = None,
    getpass_answers: Optional[List[str]] = None,
):
    matrix = write_workbook(tmp_path / "matrix.xlsx", standard_rows())
    settings = Settings(
        matrix_path=matrix,
        helix_enabled=helix_enabled,
        helix_password=helix_password,
        execution_store_dir=tmp_path / "records",
        authorized_operators=frozenset(
            a.strip().lower() for a in authorized.split(",") if a.strip()
        ),
        tms_assignee_name_field="Assignee",
        tms_assignee_login_field="Assigned To",
    )
    out = io.StringIO()
    scripted = ScriptedInput(answers)
    passwords = list(getpass_answers or [])
    console = Console(
        settings,
        input_fn=scripted,
        getpass_fn=lambda prompt: passwords.pop(0),
        out=out,
        operator=operator,
        client_factory=client_factory,
        color=False,
    )
    return console, out, scripted


ONBOARD_ANSWERS = [
    "Jane", "Doe", "doej", "doej@michigan.gov", "John Smith",
    "",  # resources: blank = all applicable
    "",  # notes
]


def test_offline_provision_creates_simulated_record(tmp_path):
    console, out, _ = make_console(
        tmp_path, ONBOARD_ANSWERS + ["y"]
    )
    console.dispatch("onboard", "")
    text = out.getvalue()
    assert "MiSOC Provisioning Plan" in text
    assert "Provisioning successful" in text
    assert "CRQ000000000001" in text
    records = console.store.list_recent()
    assert len(records) == 1
    assert records[0].backend == "fake"
    assert records[0].operator == "tester"
    assert len(records[0].succeeded) == 3


def test_offline_declined_confirmation_creates_nothing(tmp_path):
    console, out, _ = make_console(tmp_path, ONBOARD_ANSWERS + ["n"])
    console.dispatch("onboard", "")
    assert "Not confirmed" in out.getvalue()
    assert console.store.list_recent() == []


def test_invalid_field_values_reprompt(tmp_path):
    answers = [
        "Jane", "Doe",
        "do ej",  # rejected: space in username
        "doej",
        "not-an-email",  # rejected
        "doej@michigan.gov",
        "John Smith",
        "99",  # rejected: not a listed resource number
        "1, alpha_tool",  # number + duplicate key collapse to one
        "",
        "y",
    ]
    console, out, _ = make_console(tmp_path, answers)
    console.dispatch("onboard", "")
    text = out.getvalue()
    assert "Username must not contain spaces." in text
    assert "is not a valid address" in text
    assert "Not in the list: 99" in text
    records = console.store.list_recent()
    assert len(records) == 1
    assert [t.resource_key for t in records[0].tasks] == ["alpha_tool"]


def test_ctrl_c_at_prompt_cancels_without_execution(tmp_path):
    console, out, _ = make_console(tmp_path, ["Jane", KeyboardInterrupt])
    with pytest.raises(PromptCancelled):
        console.dispatch("onboard", "")
    assert console.store.list_recent() == []


def test_live_requires_authorized_operator(tmp_path):
    console, out, _ = make_console(
        tmp_path,
        ONBOARD_ANSWERS,
        helix_enabled=True,
        authorized="someoneelse",
        operator="tester",
    )
    console.dispatch("onboard", "")
    assert "not authorized" in out.getvalue()
    assert console.store.list_recent() == []


def test_live_requires_exact_confirmation_phrase(tmp_path):
    console, out, _ = make_console(
        tmp_path,
        ONBOARD_ANSWERS + ["create-prod"],  # wrong case
        helix_enabled=True,
        authorized="tester",
        client_factory=lambda s, p: FakeHelixClient(),
    )
    console.dispatch("onboard", "")
    assert "Confirmation did not match" in out.getvalue()
    assert console.store.list_recent() == []


def test_live_prompts_for_password_and_executes(tmp_path):
    seen = {}

    def factory(settings, password):
        seen["password"] = password
        return FakeHelixClient()

    console, out, _ = make_console(
        tmp_path,
        ONBOARD_ANSWERS + ["CREATE-PROD"],
        helix_enabled=True,
        authorized="tester",
        client_factory=factory,
        getpass_answers=["s3cret"],
    )
    console.dispatch("onboard", "")
    assert seen["password"] == "s3cret"
    assert "s3cret" not in out.getvalue()
    records = console.store.list_recent()
    assert len(records) == 1
    assert records[0].operator == "tester"


def test_live_configured_password_skips_prompt(tmp_path):
    seen = {}

    def factory(settings, password):
        seen["password"] = password
        return FakeHelixClient()

    console, out, _ = make_console(
        tmp_path,
        ONBOARD_ANSWERS + ["CREATE-PROD"],
        helix_enabled=True,
        authorized="tester",
        client_factory=factory,
        helix_password="configured",
    )
    console.dispatch("onboard", "")
    # Factory receives None; the default factory falls back to
    # settings.helix_password.
    assert seen["password"] is None
    assert len(console.store.list_recent()) == 1


def test_failed_login_creates_nothing(tmp_path):
    def factory(settings, password):
        raise RuntimeError("Login failed.\nHTTP Status: 401")

    console, out, _ = make_console(
        tmp_path,
        ONBOARD_ANSWERS + ["CREATE-PROD"],
        helix_enabled=True,
        authorized="tester",
        client_factory=factory,
        helix_password="configured",
    )
    console.dispatch("onboard", "")
    assert "did not accept the sign-in" in out.getvalue()
    assert console.store.list_recent() == []


def test_partial_failure_is_recorded_and_warned(tmp_path):
    console, out, _ = make_console(
        tmp_path,
        ONBOARD_ANSWERS + ["y"],
        client_factory=lambda s, p: FakeHelixClient(fail_task_sequences=[2]),
    )
    console.dispatch("onboard", "")
    text = out.getvalue()
    assert "PARTIALLY completed" in text
    assert "Do NOT re-run this request" in text
    record = console.store.list_recent()[0]
    assert record.status.value == "partial"
    assert len(record.succeeded) == 1


def test_history_and_show(tmp_path):
    console, out, _ = make_console(
        tmp_path, ONBOARD_ANSWERS + ["y"]
    )
    console.dispatch("onboard", "")
    record = console.store.list_recent()[0]

    console.dispatch("history", "")
    assert record.execution_id in out.getvalue()

    console.dispatch("show", record.execution_id)
    assert "Provisioning successful" in out.getvalue()

    console.dispatch("show", "doesnotexist")
    assert "No record" in out.getvalue()


def test_matrix_and_status_commands(tmp_path):
    console, out, _ = make_console(tmp_path, [])
    console.dispatch("matrix", "")
    console.dispatch("status", "")
    text = out.getvalue()
    assert "Matrix loaded" in text
    assert "onboard" in text and "offboard" in text
    assert "OFFLINE :: SIMULATION" in text


def test_invalid_plan_is_refused_before_confirmation(tmp_path):
    # A person-assigned row without a login makes the plan invalid.
    rows = standard_rows() + [
        ["delta_tool", "Delta Tool", "Onboard", "Delta task", "", 4,
         "Person", "Named Person", "",  # no login
         "Dept of Technology Management and Budget", "CIP",
         "MCS Security Operations", "", "", "", ""],
    ]
    matrix = write_workbook(tmp_path / "matrix.xlsx", rows)
    settings = Settings(
        matrix_path=matrix,
        execution_store_dir=tmp_path / "records",
        tms_assignee_name_field="Assignee",
        tms_assignee_login_field="Assigned To",
    )
    out = io.StringIO()
    console = Console(
        settings,
        input_fn=ScriptedInput(list(ONBOARD_ANSWERS)),
        getpass_fn=lambda p: "",
        out=out,
        operator="tester",
        color=False,
    )
    console.dispatch("onboard", "")
    assert "validation errors" in out.getvalue()
    assert console.store.list_recent() == []


def test_run_loop_banner_help_unknown_and_exit(tmp_path):
    console, out, _ = make_console(tmp_path, ["help", "bogus", "exit"])
    assert console.run() == 0
    text = out.getvalue()
    assert "MiSOC PROVISIONING CONSOLE" in text
    assert text.count("Commands") >= 2
    assert "Unknown command: bogus" in text
    assert "Session closed." in text


def test_run_loop_eof_exits(tmp_path):
    class EOFInput:
        def __call__(self, prompt):
            raise EOFError()

    matrix = write_workbook(tmp_path / "matrix.xlsx", standard_rows())
    settings = Settings(
        matrix_path=matrix, execution_store_dir=tmp_path / "records"
    )
    out = io.StringIO()
    console = Console(
        settings, input_fn=EOFInput(), getpass_fn=lambda p: "",
        out=out, operator="tester", color=False,
    )
    assert console.run() == 0
    assert "Session closed." in out.getvalue()


def test_palette_disabled_emits_plain_text():
    palette = Palette(False)
    assert palette.paint("hello", "bold", "red") == "hello"
    enabled = Palette(True)
    assert enabled.paint("hello", "red") == "\x1b[91mhello\x1b[0m"
