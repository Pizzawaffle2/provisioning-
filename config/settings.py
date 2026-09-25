# =====================================================================
# FILE: config/settings.py
# =====================================================================
"""
Environment-driven infrastructure settings.

Business content (lifecycle tasks, routing) lives in the normalized
matrix workbook, and the fixed, production-proven MiSOC CRQ values
live in app/services/provisioning.py. This module only covers
infrastructure concerns.

Passwords and JWTs are never read from source. HELIX_PASSWORD is
optional and, when present, comes from the deployment environment.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import FrozenSet, Mapping, Optional


PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_HELIX_BASE_URL = "https://somremedy-restapi.fed.onbmc.com"

_TRUE_VALUES = {"1", "true", "yes", "on"}


def _as_bool(value: Optional[str], default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in _TRUE_VALUES


def _as_path(value: Optional[str]) -> Optional[Path]:
    if not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


@dataclass
class Settings:
    app_env: str = "development"
    secret_key: str = field(default="dev-only-not-secret", repr=False)

    matrix_path: Optional[Path] = None

    helix_enabled: bool = False
    helix_base_url: str = DEFAULT_HELIX_BASE_URL
    helix_username: str = "ircma"
    helix_password: Optional[str] = field(default=None, repr=False)
    helix_verify_ssl: bool = True

    execution_store_dir: Path = PROJECT_ROOT / "var" / "executions"

    # TMS:Task individual-assignee field names. Not production-proven;
    # unset by default so person-assigned tasks fail validation.
    tms_assignee_name_field: Optional[str] = None
    tms_assignee_login_field: Optional[str] = None

    # Live execution is limited to these operator identities, supplied
    # by the internal SSO / reverse proxy (REMOTE_USER or the header
    # below). Empty means nobody may execute against live Helix.
    authorized_operators: FrozenSet[str] = frozenset()
    operator_identity_header: str = "X-Remote-User"

    @property
    def person_assignment_supported(self) -> bool:
        return bool(
            self.tms_assignee_name_field and self.tms_assignee_login_field
        )

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @classmethod
    def from_env(
        cls,
        environ: Optional[Mapping[str, str]] = None,
    ) -> "Settings":
        env = os.environ if environ is None else environ

        app_env = env.get("APP_ENV", "development")

        secret_key = env.get("SECRET_KEY") or ""
        if not secret_key:
            if app_env.lower() == "production":
                raise RuntimeError(
                    "SECRET_KEY must be set when APP_ENV=production."
                )
            secret_key = "dev-only-not-secret"

        return cls(
            app_env=app_env,
            secret_key=secret_key,
            matrix_path=_as_path(env.get("MATRIX_PATH")),
            helix_enabled=_as_bool(env.get("HELIX_ENABLED"), False),
            helix_base_url=(
                env.get("HELIX_BASE_URL") or DEFAULT_HELIX_BASE_URL
            ),
            helix_username=env.get("HELIX_USERNAME") or "ircma",
            helix_password=env.get("HELIX_PASSWORD") or None,
            helix_verify_ssl=_as_bool(
                env.get("HELIX_VERIFY_SSL"), True
            ),
            execution_store_dir=(
                _as_path(env.get("EXECUTION_STORE_DIR"))
                or PROJECT_ROOT / "var" / "executions"
            ),
            authorized_operators=frozenset(
                name.strip().lower()
                for name in (env.get("AUTHORIZED_OPERATORS") or "").split(",")
                if name.strip()
            ),
            operator_identity_header=(
                env.get("OPERATOR_IDENTITY_HEADER") or "X-Remote-User"
            ),
            tms_assignee_name_field=(
                env.get("TMS_ASSIGNEE_NAME_FIELD") or None
            ),
            tms_assignee_login_field=(
                env.get("TMS_ASSIGNEE_LOGIN_FIELD") or None
            ),
        )


def load_dotenv_if_present() -> None:
    """
    Load .env for local development. python-dotenv is optional.
    """

    try:
        from dotenv import load_dotenv
    except ImportError:
        return

    load_dotenv(PROJECT_ROOT / ".env", override=False)
