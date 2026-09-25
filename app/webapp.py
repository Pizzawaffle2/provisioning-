# =====================================================================
# FILE: app/webapp.py
# =====================================================================
"""
Internal Flask UI: request form -> dry-run preview -> explicit
confirmation -> execution -> result.

The fake Helix client is used unless HELIX_ENABLED=true. The plan is
rebuilt on execute and must match the fingerprint of the previewed
plan, so what runs is exactly what the analyst confirmed.
"""

import hmac
import logging
import secrets
import uuid
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from flask import (
    Flask,
    abort,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app.helix.client import FakeHelixClient, HelixClient, RealHelixClient
from app.logging_utils import log_event
from app.models.models import UserRequest
from app.models.provisioning_task import Lifecycle
from app.services.execution_store import ExecutionStore
from app.services.executor import ProvisioningExecutor
from app.services.matrix_loader import MatrixData, MatrixLoadError, load_matrix
from app.services.planner import ProvisioningPlanner
from app.services.provisioning import PersonAssignmentFields
from config.settings import Settings


logger = logging.getLogger(__name__)

PRODUCTION_CONFIRMATION_PHRASE = "CREATE-PROD"

ClientFactory = Callable[[Settings, Optional[str]], HelixClient]


def default_client_factory() -> ClientFactory:
    fake = FakeHelixClient()

    def factory(settings: Settings, password: Optional[str]) -> HelixClient:
        if not settings.helix_enabled:
            return fake
        return RealHelixClient(
            base_url=settings.helix_base_url,
            username=settings.helix_username,
            password=password or settings.helix_password or "",
            verify_ssl=settings.helix_verify_ssl,
        )

    return factory


class MatrixCache:
    """Reload the workbook when its modification time changes."""

    def __init__(self, path: Optional[Path]) -> None:
        self.path = path
        self._cached: Optional[Tuple[float, MatrixData]] = None

    def get(self) -> MatrixData:
        if not self.path:
            raise MatrixLoadError(
                "MATRIX_PATH is not configured. Supply the normalized "
                "MiSOC workbook before planning."
            )
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            mtime = -1.0
        if self._cached and self._cached[0] == mtime:
            return self._cached[1]
        data = load_matrix(self.path)
        self._cached = (mtime, data)
        return data


def _request_from_form(form) -> UserRequest:
    return UserRequest(
        first_name=form.get("first_name", "").strip(),
        last_name=form.get("last_name", "").strip(),
        username=form.get("username", "").strip(),
        email=form.get("email", "").strip(),
        manager_name=form.get("manager_name", "").strip(),
        request_type=form.get("lifecycle", "").strip(),
        requested_tools=[t for t in form.getlist("tools") if t.strip()],
        notes=form.get("notes", "").strip(),
    )


def create_app(
    settings: Optional[Settings] = None,
    client_factory: Optional[ClientFactory] = None,
) -> Flask:
    settings = settings or Settings.from_env()
    client_factory = client_factory or default_client_factory()

    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config["SECRET_KEY"] = settings.secret_key
    app.config["SETTINGS"] = settings

    matrix_cache = MatrixCache(settings.matrix_path)
    store = ExecutionStore(settings.execution_store_dir)

    person_fields = None
    if settings.person_assignment_supported:
        person_fields = PersonAssignmentFields(
            settings.tms_assignee_name_field,
            settings.tms_assignee_login_field,
        )

    # -----------------------------------------------------------------
    # CSRF
    # -----------------------------------------------------------------

    def csrf_token() -> str:
        token = session.get("csrf")
        if not token:
            token = secrets.token_hex(16)
            session["csrf"] = token
        return token

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            sent = request.form.get("csrf", "")
            expected = session.get("csrf", "")
            if not expected or not hmac.compare_digest(sent, expected):
                abort(400, "Invalid or missing form token. Reload and retry.")

    # -----------------------------------------------------------------
    # OPERATOR AUTHORIZATION
    #
    # Identity comes from the internal SSO / reverse proxy (REMOTE_USER
    # or the configured header). The proxy must strip that header from
    # client requests. Live Helix execution is limited to
    # AUTHORIZED_OPERATORS; the CREATE-PROD phrase is only a
    # confirmation, not authorization.
    # -----------------------------------------------------------------

    def current_operator() -> Optional[str]:
        identity = request.environ.get("REMOTE_USER") or request.headers.get(
            settings.operator_identity_header
        )
        identity = (identity or "").strip()
        return identity or None

    def live_execution_denial() -> Optional[str]:
        """Reason live execution is refused, or None when allowed."""

        if not settings.helix_enabled:
            return None
        if not settings.authorized_operators:
            return (
                "Live execution is disabled: no AUTHORIZED_OPERATORS are "
                "configured."
            )
        operator = current_operator()
        if operator is None:
            return (
                "Live execution requires an identified operator. Access "
                "the application through the internal sign-in proxy."
            )
        if operator.lower() not in settings.authorized_operators:
            return f"Operator {operator!r} is not authorized to execute."
        return None

    @app.context_processor
    def inject_globals() -> Dict[str, object]:
        return {
            "csrf_token": csrf_token,
            "helix_enabled": settings.helix_enabled,
            "app_env": settings.app_env,
            "operator": current_operator(),
        }

    def load_matrix_or_error():
        try:
            return matrix_cache.get(), None
        except MatrixLoadError as exc:
            return None, str(exc)

    def planner_for(matrix: MatrixData) -> ProvisioningPlanner:
        return ProvisioningPlanner(
            matrix,
            person_assignment_supported=settings.person_assignment_supported,
        )

    # -----------------------------------------------------------------
    # ROUTES
    # -----------------------------------------------------------------

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/")
    def index():
        matrix, matrix_error = load_matrix_or_error()
        counts = {}
        if matrix is not None:
            for lifecycle in Lifecycle:
                rows = matrix.for_lifecycle(lifecycle)
                counts[lifecycle.value] = {
                    "rows": len(rows),
                    "enabled": sum(1 for d in rows if d.enabled),
                    "resources": len(matrix.resource_choices(lifecycle)),
                }
        return render_template(
            "index.html",
            matrix=matrix,
            matrix_error=matrix_error,
            counts=counts,
        )

    def resource_options(matrix: MatrixData):
        options: Dict[str, Dict[str, object]] = {}
        for lifecycle in Lifecycle:
            for key, name in matrix.resource_choices(lifecycle):
                entry = options.setdefault(
                    key, {"key": key, "name": name, "lifecycles": []}
                )
                entry["lifecycles"].append(lifecycle.value)
        return list(options.values())

    @app.get("/provision")
    def provision():
        matrix, matrix_error = load_matrix_or_error()
        return render_template(
            "provision.html",
            matrix_error=matrix_error,
            resources=resource_options(matrix) if matrix else [],
            form={},
            selected=[],
        )

    @app.post("/preview")
    def preview():
        matrix, matrix_error = load_matrix_or_error()
        if matrix is None:
            return render_template("error.html", message=matrix_error), 503

        user_request = _request_from_form(request.form)
        plan = planner_for(matrix).plan(user_request)
        log_event(
            logger,
            "plan_created",
            plan_id=plan.plan_id,
            lifecycle=user_request.request_type,
            tasks=plan.task_count,
            valid=plan.is_valid,
        )
        if not plan.is_valid:
            log_event(
                logger,
                "validation_failed",
                logging.WARNING,
                plan_id=plan.plan_id,
                errors=len(plan.errors),
            )

        return render_template(
            "preview.html",
            plan=plan,
            form=request.form,
            fingerprint=plan.fingerprint(),
            submission_token=uuid.uuid4().hex,
            needs_password=(
                settings.helix_enabled and not settings.helix_password
            ),
            confirmation_phrase=PRODUCTION_CONFIRMATION_PHRASE,
            execution_denied=live_execution_denial(),
        )

    @app.post("/execute")
    def execute():
        denial = live_execution_denial()
        if denial:
            log_event(
                logger,
                "execution_denied",
                logging.WARNING,
                operator=current_operator(),
            )
            return render_template("error.html", message=denial), 403

        matrix, matrix_error = load_matrix_or_error()
        if matrix is None:
            return render_template("error.html", message=matrix_error), 503

        token = request.form.get("submission_token", "")
        try:
            existing = store.get_execution_for_token(token)
        except ValueError:
            abort(400, "Invalid submission token.")
        if existing:
            return redirect(url_for("result", execution_id=existing))

        user_request = _request_from_form(request.form)
        plan = planner_for(matrix).plan(user_request)

        if not plan.is_valid:
            return render_template(
                "error.html",
                message="The plan has validation errors and cannot be "
                "executed. Return to the form and preview again.",
            ), 400

        if not hmac.compare_digest(
            plan.fingerprint(), request.form.get("fingerprint", "")
        ):
            return render_template(
                "error.html",
                message="The plan changed since it was previewed (the "
                "matrix or request was modified). Preview it again "
                "before executing.",
            ), 409

        if settings.helix_enabled:
            if (
                request.form.get("confirmation", "")
                != PRODUCTION_CONFIRMATION_PHRASE
            ):
                return render_template(
                    "error.html",
                    message=f"Type {PRODUCTION_CONFIRMATION_PHRASE} "
                    "exactly to confirm a production write.",
                ), 400
        elif request.form.get("confirm") != "yes":
            return render_template(
                "error.html",
                message="Tick the confirmation box to execute.",
            ), 400

        execution_id = uuid.uuid4().hex
        holder = store.claim(token, execution_id)
        if holder:
            return redirect(url_for("result", execution_id=holder))

        password = request.form.get("helix_password") or None
        try:
            client = client_factory(settings, password)
        except Exception as exc:
            store.release(token)
            log_event(
                logger,
                "helix_login_failed",
                logging.ERROR,
                error=type(exc).__name__,
            )
            return render_template(
                "error.html",
                message=f"Could not connect to Helix: {exc}. "
                "Nothing was created.",
            ), 502
        finally:
            password = None

        # store.save runs before the first Helix write and after every
        # CRQ/TAS created, so identifiers survive a crash mid-run.
        try:
            result = ProvisioningExecutor(
                client, person_fields=person_fields
            ).execute(
                plan,
                execution_id=execution_id,
                on_progress=store.save,
                operator=current_operator(),
            )
        finally:
            if isinstance(client, RealHelixClient):
                client.close()

        try:
            store.save(result)
        except Exception as exc:
            log_event(
                logger,
                "execution_record_failed",
                logging.ERROR,
                execution_id=result.execution_id,
                crq=result.crq_number,
                error=type(exc).__name__,
            )
            return render_template(
                "error.html",
                message="Execution finished but its record could not be "
                f"saved. CRQ: {result.crq_number or 'none'}. Created "
                "tasks: "
                + (", ".join(t.task_id for t in result.succeeded) or "none")
                + ". Do not resubmit.",
            ), 500
        return redirect(url_for("result", execution_id=result.execution_id))

    @app.get("/result/<execution_id>")
    def result(execution_id: str):
        record = store.get(execution_id)
        if record is None:
            return render_template(
                "error.html",
                message="Execution record not found. If you just "
                "submitted, it may still be running; refresh shortly. "
                "Do not resubmit the request.",
            ), 404
        return render_template("result.html", result=record)

    return app
