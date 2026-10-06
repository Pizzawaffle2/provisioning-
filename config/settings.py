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
Settings.from_env refuses to start a production configuration that is
unsafe (no SECRET_KEY, debug mode, or TLS verification disabled).
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import FrozenSet, Mapping, Optional

from app.services.provisioning import PersonAssignmentFields


PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_HELIX_BASE_URL = "https://somremedy-restapi.fed.onbmc.com"
DEFAULT_HELIX_USERNAME = "ircma"
DEFAULT_IDENTITY_HEADER = "X-Remote-User"

_TRUE_VALUES = {"1", "true", "yes", "on"}


class SettingsError(RuntimeError):
    """The environment describes a configuration that must not run."""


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


def _as_set(value: Optional[str], lower: bool = False) -> FrozenSet[str]:
    items = []
    for item in (value or "").split(","):
        item = item.strip()
        if item:
            items.append(item.lower() if lower else item)
    return frozenset(items)


@dataclass
class Settings:
    app_env: str = "development"
    secret_key: str = field(default="dev-only-not-secret", repr=False)

    matrix_path: Optional[Path] = None

    helix_enabled: bool = False
    helix_base_url: str = DEFAULT_HELIX_BASE_URL
    helix_username: str = DEFAULT_HELIX_USERNAME
    helix_password: Optional[str] = field(default=None, repr=False)
    helix_verify_ssl: bool = True

    execution_store_dir: Path = PROJECT_ROOT / "var" / "executions"

    # TMS:Task individual-assignee field names (confirmed live
    # 2026-09-29: "Assignee" and "Assigned To"). Unset means every plan
    # containing a person-assigned task fails validation.
    tms_assignee_name_field: Optional[str] = None
    tms_assignee_login_field: Optional[str] = None

    # Live execution is limited to these operator identities, supplied
    # by the internal SSO / reverse proxy (REMOTE_USER or the header
    # below). Empty means nobody may execute against live Helix.
    authorized_operators: FrozenSet[str] = frozenset()
    operator_identity_header: str = DEFAULT_IDENTITY_HEADER

    # When set, the identity header is only honoured for requests whose
    # peer address is one of these proxies. Empty keeps the previous
    # behaviour (the proxy must strip client-supplied copies).
    trusted_proxy_ips: FrozenSet[str] = frozenset()

    @property
    def person_assignment_supported(self) -> bool:
        return bool(
            self.tms_assignee_name_field and self.tms_assignee_login_field
        )

    @property
    def person_assignment_fields(self) -> Optional[PersonAssignmentFields]:
        if not self.person_assignment_supported:
            return None
        return PersonAssignmentFields(
            name_field=self.tms_assignee_name_field,
            login_field=self.tms_assignee_login_field,
        )

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def mode_label(self) -> str:
        return "live" if self.helix_enabled else "offline"

    @classmethod
    def from_env(
        cls,
        environ: Optional[Mapping[str, str]] = None,
    ) -> "Settings":
        env = os.environ if environ is None else environ

        app_env = (env.get("APP_ENV") or "development").strip()
        production = app_env.lower() == "production"

        secret_key = env.get("SECRET_KEY") or ""
        if not secret_key:
            if production:
                raise SettingsError(
                    "SECRET_KEY must be set when APP_ENV=production."
                )
            secret_key = "dev-only-not-secret"

        if production and _as_bool(env.get("FLASK_DEBUG"), False):
            raise SettingsError(
                "FLASK_DEBUG must not be enabled when APP_ENV=production."
            )

        helix_enabled = _as_bool(env.get("HELIX_ENABLED"), False)
        helix_verify_ssl = _as_bool(env.get("HELIX_VERIFY_SSL"), True)
        if production and helix_enabled and not helix_verify_ssl:
            raise SettingsError(
                "HELIX_VERIFY_SSL=false is not allowed in production with "
                "HELIX_ENABLED=true."
            )

        return cls(
            app_env=app_env,
            secret_key=secret_key,
            matrix_path=_as_path(env.get("MATRIX_PATH")),
            helix_enabled=helix_enabled,
            helix_base_url=(
                env.get("HELIX_BASE_URL") or DEFAULT_HELIX_BASE_URL
            ).rstrip("/"),
            helix_username=env.get("HELIX_USERNAME") or DEFAULT_HELIX_USERNAME,
            helix_password=env.get("HELIX_PASSWORD") or None,
            helix_verify_ssl=helix_verify_ssl,
            execution_store_dir=(
                _as_path(env.get("EXECUTION_STORE_DIR"))
                or PROJECT_ROOT / "var" / "executions"
            ),
            authorized_operators=_as_set(
                env.get("AUTHORIZED_OPERATORS"), lower=True
            ),
            operator_identity_header=(
                env.get("OPERATOR_IDENTITY_HEADER") or DEFAULT_IDENTITY_HEADER
            ),
            trusted_proxy_ips=_as_set(env.get("TRUSTED_PROXY_IPS")),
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
