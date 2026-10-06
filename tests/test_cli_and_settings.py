import pytest

from app.cli.plan import main
from app.logging_utils import log_event
from config.settings import PROJECT_ROOT, Settings
from tests.conftest import standard_rows, task_row, write_workbook

ARGS = [
    "--lifecycle", "onboard", "--first", "Jane", "--last", "Doe",
    "--username", "doej", "--email", "doej@michigan.gov",
    "--manager", "John Smith",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("MATRIX_PATH", "HELIX_ENABLED", "TMS_ASSIGNEE_NAME_FIELD",
                 "TMS_ASSIGNEE_LOGIN_FIELD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("app.cli.plan.load_dotenv_if_present", lambda: None)


def test_cli_dry_run_pass(tmp_path, capsys):
    path = write_workbook(tmp_path / "m.xlsx", standard_rows(), review_rows=[])
    assert main(["--matrix", str(path)] + ARGS) == 0
    out = capsys.readouterr().out
    assert "MiSOC Provisioning Plan" in out
    assert "001 | Alpha Tool [alpha_tool]" in out
    assert "Validation:\n  PASS" in out


def test_cli_dry_run_fail(tmp_path, capsys):
    rows = [task_row("alpha_tool", assignment="TBD")]
    path = write_workbook(tmp_path / "m.xlsx", rows)
    assert main(["--matrix", str(path)] + ARGS) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out
    assert "assignment_type is marked unresolved" in out


def test_cli_execute_fake(tmp_path, capsys):
    path = write_workbook(tmp_path / "m.xlsx", standard_rows(), review_rows=[])
    assert main(["--matrix", str(path), "--tools", "bravo_tool",
                 "--execute-fake"] + ARGS) == 0
    out = capsys.readouterr().out
    assert "FAKE EXECUTION" in out
    assert "Tasks Created: 1 / 1" in out


def test_cli_missing_matrix(tmp_path, capsys):
    assert main(ARGS) == 2
    assert main(["--matrix", str(tmp_path / "none.xlsx")] + ARGS) == 2


def test_settings_defaults():
    settings = Settings.from_env({})
    assert settings.helix_enabled is False
    assert settings.helix_username == "ircma"
    assert settings.helix_verify_ssl is True
    assert settings.matrix_path is None
    assert not settings.person_assignment_supported
    assert settings.authorized_operators == frozenset()
    assert "helix_password" not in repr(settings)


def test_settings_parsing():
    settings = Settings.from_env({
        "HELIX_ENABLED": "TRUE",
        "HELIX_VERIFY_SSL": "false",
        "MATRIX_PATH": "config/m.xlsx",
        "TMS_ASSIGNEE_NAME_FIELD": "A",
        "TMS_ASSIGNEE_LOGIN_FIELD": "B",
        "HELIX_PASSWORD": "pw-value-123",
        "SECRET_KEY": "sk-value-456",
        "AUTHORIZED_OPERATORS": " Alice , bob,,",
        "OPERATOR_IDENTITY_HEADER": "X-Forwarded-User",
    })
    assert settings.authorized_operators == frozenset({"alice", "bob"})
    assert settings.operator_identity_header == "X-Forwarded-User"
    assert settings.helix_enabled
    assert not settings.helix_verify_ssl
    assert settings.matrix_path == PROJECT_ROOT / "config" / "m.xlsx"
    assert settings.person_assignment_supported
    assert "pw-value-123" not in repr(settings)
    assert "sk-value-456" not in repr(settings)


def test_production_requires_secret_key():
    with pytest.raises(RuntimeError):
        Settings.from_env({"APP_ENV": "production"})
    assert Settings.from_env(
        {"APP_ENV": "production", "SECRET_KEY": "x"}
    ).is_production


def test_log_event_redacts_sensitive_fields(caplog):
    import logging

    logger = logging.getLogger("test")
    with caplog.at_level(logging.INFO):
        log_event(logger, "thing", password="pw", token="jwt", crq="CRQ1",
                  note="two words")
    message = caplog.records[0].getMessage()
    assert "pw" not in message.replace("password", "")
    assert "jwt" not in message
    assert "crq=CRQ1" in message
    assert 'note="two words"' in message


def test_settings_trusted_proxies_and_person_fields():
    settings = Settings.from_env({
        "TRUSTED_PROXY_IPS": "10.0.0.1, 10.0.0.2,",
        "TMS_ASSIGNEE_NAME_FIELD": "Assignee",
        "TMS_ASSIGNEE_LOGIN_FIELD": "Assigned To",
        "HELIX_BASE_URL": "https://helix.example/",
    })
    assert settings.trusted_proxy_ips == frozenset({"10.0.0.1", "10.0.0.2"})
    assert settings.person_assignment_fields.name_field == "Assignee"
    assert settings.person_assignment_fields.login_field == "Assigned To"
    assert settings.helix_base_url == "https://helix.example"
    assert Settings.from_env({}).person_assignment_fields is None
    assert Settings.from_env({}).mode_label == "offline"


def test_production_refuses_unsafe_configuration():
    base = {"APP_ENV": "production", "SECRET_KEY": "x"}
    with pytest.raises(RuntimeError, match="FLASK_DEBUG"):
        Settings.from_env(dict(base, FLASK_DEBUG="1"))
    with pytest.raises(RuntimeError, match="HELIX_VERIFY_SSL"):
        Settings.from_env(
            dict(base, HELIX_ENABLED="true", HELIX_VERIFY_SSL="false")
        )
    # Disabled TLS verification is tolerated only when Helix is off.
    assert not Settings.from_env(
        dict(base, HELIX_VERIFY_SSL="false")
    ).helix_verify_ssl
