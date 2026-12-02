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


# ---------------------------------------------------------------------
# LIVE SWITCHES
# ---------------------------------------------------------------------

def test_set_lists_switches(tmp_path):
    console, out, _ = make_console(tmp_path, [])
    console.dispatch("set", "")
    text = out.getvalue()
    assert "mode" in text
    assert "verify-ssl" in text
    assert "offline" in text


def test_set_mode_flips_live_and_gates_apply_immediately(tmp_path):
    console, out, _ = make_console(tmp_path, ONBOARD_ANSWERS)
    console.dispatch("set", "mode live")
    assert console.settings.helix_enabled is True
    assert "LIVE :: PRODUCTION HELIX" in out.getvalue()
    assert "no AUTHORIZED_OPERATORS" in out.getvalue()
    console.dispatch("onboard", "")
    assert "Live execution is disabled" in out.getvalue()
    assert console.store.list_recent() == []
    # A bare key toggles back.
    console.dispatch("set", "mode")
    assert console.settings.helix_enabled is False
    assert "OFFLINE :: SIMULATION" in out.getvalue()


def test_offline_and_live_shortcuts(tmp_path):
    console, _, _ = make_console(tmp_path, [])
    console.dispatch("live", "")
    assert console.settings.helix_enabled is True
    console.dispatch("offline", "")
    assert console.settings.helix_enabled is False


def test_set_mode_live_refused_in_production_without_ssl(tmp_path):
    console, out, _ = make_console(tmp_path, [])
    console.settings.app_env = "production"
    console.settings.helix_verify_ssl = False
    console.dispatch("set", "mode live")
    assert console.settings.helix_enabled is False
    assert "Refused" in out.getvalue()


def test_set_verify_ssl_toggles_with_production_guard(tmp_path):
    console, out, _ = make_console(tmp_path, [])
    console.dispatch("set", "verify-ssl off")
    assert console.settings.helix_verify_ssl is False
    assert "TLS verification OFF" in out.getvalue()
    console.dispatch("set", "verify-ssl")  # bare key toggles back on
    assert console.settings.helix_verify_ssl is True
    console.settings.app_env = "production"
    console.settings.helix_enabled = True
    console.dispatch("set", "verify-ssl off")
    assert console.settings.helix_verify_ssl is True
    assert "Refused" in out.getvalue()


def test_set_color_toggles_palette(tmp_path):
    console, _, _ = make_console(tmp_path, [])
    assert console.palette.enabled is False
    console.dispatch("set", "color on")
    assert console.palette.enabled is True
    console.dispatch("set", "color")
    assert console.palette.enabled is False


def test_set_matrix_switches_workbook_live(tmp_path):
    from tests.conftest import task_row

    console, out, _ = make_console(tmp_path, [])
    other = write_workbook(
        tmp_path / "other.xlsx",
        [task_row("zeta_tool", "Onboard", "Zeta task")],
    )
    console.dispatch("set", f"matrix {other}")
    assert console.settings.matrix_path == other
    assert "Matrix now" in out.getvalue()
    console.dispatch("matrix", "")
    assert "other.xlsx" in out.getvalue()


def test_set_matrix_rejects_missing_file(tmp_path):
    console, out, _ = make_console(tmp_path, [])
    before = console.settings.matrix_path
    console.dispatch("set", f"matrix {tmp_path / 'nope.xlsx'}")
    assert console.settings.matrix_path == before
    assert "No such file" in out.getvalue()


def test_set_store_redirects_records(tmp_path):
    console, _, _ = make_console(tmp_path, ONBOARD_ANSWERS + ["y"])
    new_dir = tmp_path / "elsewhere"
    console.dispatch("set", f"store {new_dir}")
    console.dispatch("onboard", "")
    assert len(console.store.list_recent()) == 1
    assert console.store.directory == new_dir
    assert list(new_dir.glob("*.json"))


def test_set_unknown_switch_is_rejected(tmp_path):
    console, out, _ = make_console(tmp_path, [])
    console.dispatch("set", "bogus on")
    assert "Unknown switch: bogus" in out.getvalue()


# ---------------------------------------------------------------------
# IOS-STYLE ? HELP, COMPLETION AND COMMAND PREFIXES
# ---------------------------------------------------------------------

def test_question_mark_lists_commands(tmp_path):
    console, out, _ = make_console(tmp_path, ["?", "exit"])
    console.run()
    text = out.getvalue()
    assert "onboard" in text
    assert "offboard" in text
    assert "start an onboarding request" in text


def test_question_mark_is_context_sensitive(tmp_path):
    console, out, _ = make_console(
        tmp_path, ["se?", "set ?", "set mode ?", "exit"]
    )
    console.run()
    text = out.getvalue()
    assert "adjust a switch live" in text          # se? -> set
    assert "verify-ssl" in text                    # set ? -> switch keys
    assert "live" in text and "offline" in text    # set mode ? -> values


def test_unambiguous_prefix_runs_the_command(tmp_path):
    console, out, _ = make_console(tmp_path, ["hist", "exi"])
    assert console.run() == 0
    text = out.getvalue()
    assert "No executions recorded yet." in text   # hist -> history
    assert "Session closed." in text               # exi -> exit


def test_ambiguous_prefix_lists_matches(tmp_path):
    console, out, _ = make_console(tmp_path, ["off", "exit"])
    console.run()
    text = out.getvalue()
    assert "Ambiguous command: off" in text
    assert "offboard" in text and "offline" in text


def test_completion_candidates_for_edit(tmp_path):
    console, _, _ = make_console(tmp_path, [])
    names = [n for n, _ in console.completion_candidates("edit ")]
    assert "list" in names and "set" in names and "del" in names


# ---------------------------------------------------------------------
# MATRIX AS CSV: EXPORT AND EDIT
# ---------------------------------------------------------------------

def make_csv_console(tmp_path, answers):
    """A console whose matrix is already exported to CSV."""

    console, out, scripted = make_console(tmp_path, answers)
    target = tmp_path / "matrix.csv"
    console.dispatch("export", str(target))
    return console, out, target


def test_export_converts_workbook_and_switches(tmp_path):
    console, out, target = make_csv_console(tmp_path, [])
    text = out.getvalue()
    assert target.is_file()
    assert "Wrote 5 task rows" in text
    assert "Matrix now" in text and "5 tasks" in text
    assert console.settings.matrix_path == target
    header = target.read_text(encoding="utf-8").splitlines()[0]
    assert "Resource Key" in header and "Enabled" in header


def test_csv_matrix_loads_and_provisions(tmp_path):
    console, _, _ = make_csv_console(tmp_path, ONBOARD_ANSWERS + ["y"])
    console.dispatch("onboard", "")
    records = console.store.list_recent()
    assert len(records) == 1
    assert len(records[0].succeeded) == 3


def test_export_requires_csv_suffix_and_workbook_source(tmp_path):
    console, out, _ = make_console(tmp_path, [])
    console.dispatch("export", str(tmp_path / "m.txt"))
    assert "must end in .csv" in out.getvalue()
    console.dispatch("export", str(tmp_path / "m.csv"))
    console.dispatch("export", str(tmp_path / "again.csv"))
    assert "already a CSV" in out.getvalue()


def test_edit_requires_csv_matrix(tmp_path):
    console, out, _ = make_console(tmp_path, [])
    console.dispatch("edit", "list")
    assert "export <file.csv> first" in out.getvalue()


def test_edit_list_and_show(tmp_path):
    console, out, _ = make_csv_console(tmp_path, [])
    console.dispatch("edit", "list")
    text = out.getvalue()
    assert "alpha_tool" in text and "bravo_tool" in text
    console.dispatch("edit", "show 2")
    assert "Resource Key" in out.getvalue()


def test_edit_set_changes_a_cell_and_reloads(tmp_path):
    console, out, _ = make_csv_console(tmp_path, [])
    console.dispatch("edit", "set 2 task Brand new task text")
    assert "Saved" in out.getvalue()
    matrix = console.load_matrix()
    onboard = [d for d in matrix.definitions
               if d.resource_key == "alpha_tool"
               and d.lifecycle.value == "onboard"]
    assert onboard[0].task_name == "Brand new task text"


def test_edit_set_invalid_value_reports_rejected_row(tmp_path):
    console, out, _ = make_csv_console(tmp_path, [])
    console.dispatch("edit", "set 2 lifecycle sideways")
    assert "Row rejected" in out.getvalue()


def test_edit_disable_and_enable_row(tmp_path):
    console, _, _ = make_csv_console(tmp_path, [])
    console.dispatch("edit", "disable 2")
    matrix = console.load_matrix()
    alpha_on = [d for d in matrix.definitions
                if d.resource_key == "alpha_tool"
                and d.lifecycle.value == "onboard"]
    assert alpha_on[0].enabled is False
    console.dispatch("edit", "enable 2")
    matrix = console.load_matrix()
    alpha_on = [d for d in matrix.definitions
                if d.resource_key == "alpha_tool"
                and d.lifecycle.value == "onboard"]
    assert alpha_on[0].enabled is True


def test_edit_add_appends_a_row(tmp_path):
    answers = [
        "delta_tool", "Delta Tool", "Onboard", "Delta task", "", "9",
        "Queue", "", "", "Dept of Technology Management and Budget",
        "CIP", "MCS Security Operations", "", "", "", "",
    ]
    console, out, _ = make_csv_console(tmp_path, answers)
    console.dispatch("edit", "add")
    assert "Saved" in out.getvalue()
    matrix = console.load_matrix()
    assert any(d.resource_key == "delta_tool" for d in matrix.definitions)


def test_edit_delete_confirms_first(tmp_path):
    console, _, target = make_csv_console(tmp_path, ["n", "y"])
    lines_before = len(target.read_text(encoding="utf-8").splitlines())
    console.dispatch("edit", "del 2")        # answered n: kept
    assert len(
        target.read_text(encoding="utf-8").splitlines()
    ) == lines_before
    console.dispatch("edit", "del 2")        # answered y: removed
    assert len(
        target.read_text(encoding="utf-8").splitlines()
    ) == lines_before - 1


def test_edit_rejects_bad_line_numbers(tmp_path):
    console, out, _ = make_csv_console(tmp_path, [])
    console.dispatch("edit", "show 1")       # the header line
    console.dispatch("edit", "show 99")
    console.dispatch("edit", "set abc task x")
    assert out.getvalue().count("line number") >= 2


def test_palette_disabled_emits_plain_text():
    palette = Palette(False)
    assert palette.paint("hello", "bold", "red") == "hello"
    enabled = Palette(True)
    assert enabled.paint("hello", "red") == "\x1b[91mhello\x1b[0m"
