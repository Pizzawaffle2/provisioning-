# =====================================================================
# FILE: app/webapp.py
# =====================================================================
"""
Internal Flask UI: request form -> validated preview -> explicit
confirmation -> execution -> result, plus a history of past runs.

Execution safety, in the order the /execute route applies it:

1. Live mode needs an identified, authorized operator.
2. A submission token already used returns the existing result
   (double-click / re-post protection, backed by the file store).
3. The plan is rebuilt from the posted request and must be valid.
4. Its fingerprint must equal the one recorded in the operator's
   session when the preview was shown, so what runs is exactly what
   was reviewed, in the same browser session.
5. Live mode needs the production confirmation phrase; offline mode
   needs the confirmation box.
6. The token is claimed atomically before any Helix call; the record
   is written before the first write and after every identifier.

The fake Helix client is used unless HELIX_ENABLED=true.
"""

import hashlib
import hmac
import logging
import secrets
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from flask import (
    Flask,
    abort,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.exceptions import HTTPException, InternalServerError

from app.helix.client import FakeHelixClient, HelixClient, RealHelixClient
from app.logging_utils import log_event
from app.models.execution import ExecutionStatus
from app.models.provisioning_task import Lifecycle
from app.models.user_request import UserRequest
from app.services.execution_store import ExecutionStore
from app.services.executor import ProvisioningExecutor
from app.services.matrix_loader import MatrixData, MatrixLoadError, load_matrix
from app.services.planner import (
    FIELD_LIMITS,
    ProvisioningPlanner,
    validate_request,
)
from app.services.reporting import format_execution
from config.settings import Settings


logger = logging.getLogger(__name__)

PRODUCTION_CONFIRMATION_PHRASE = "CREATE-PROD"

# Form bodies are a handful of short fields; anything larger is a
# mistake or an attack.
MAX_REQUEST_BYTES = 64 * 1024

# Previews remembered per browser session (token -> fingerprint).
MAX_PENDING_PREVIEWS = 8

HISTORY_PAGE_SIZE = 100

REQUEST_FIELDS = (
    "lifecycle", "scope", "first_name", "last_name", "username", "email",
    "manager_name", "notes",
)

STATUS_META: Dict[str, Dict[str, str]] = {
    ExecutionStatus.SUCCEEDED.value: {
        "label": "Completed",
        "tone": "success",
        "headline": "Provisioning completed",
    },
    ExecutionStatus.PARTIAL.value: {
        "label": "Partially completed",
        "tone": "warning",
        "headline": "Provisioning partially completed",
    },
    ExecutionStatus.CRQ_FAILED.value: {
        "label": "Failed",
        "tone": "danger",
        "headline": "Provisioning failed",
    },
    ExecutionStatus.IN_PROGRESS.value: {
        "label": "Did not finish",
        "tone": "neutral",
        "headline": "Provisioning did not finish",
    },
}

HTTP_MESSAGES = {
    400: "The request could not be processed. Go back, check the form "
         "and try again.",
    403: "You are not allowed to perform this action.",
    404: "That page or record does not exist.",
    405: "That action is not available here.",
    413: "The submitted form was too large.",
    500: "Something went wrong on the server. Nothing further was "
         "written to Helix by this request; check History before "
         "resubmitting.",
}

ClientFactory = Callable[[Settings, Optional[str]], HelixClient]


def default_client_factory() -> ClientFactory:
    """
    Offline mode shares one in-memory fake per process so simulated
    identifiers keep counting up; live mode signs in to Helix per
    execution and releases the JWT afterwards.
    """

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
                "MATRIX_PATH is not configured. Point it at the normalized "
                "MiSOC lifecycle workbook before planning."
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
    tools = [t.strip() for t in form.getlist("tools") if t.strip()]
    if form.get("scope", "").strip() == "all":
        tools = []
    return UserRequest(
        first_name=form.get("first_name", "").strip(),
        last_name=form.get("last_name", "").strip(),
        username=form.get("username", "").strip(),
        email=form.get("email", "").strip(),
        manager_name=form.get("manager_name", "").strip(),
        request_type=form.get("lifecycle", "").strip(),
        requested_tools=tools,
        notes=form.get("notes", "").strip(),
    )


def _form_errors(form, user_request: UserRequest) -> List[str]:
    """Operator-input errors the form itself can fix."""

    errors = validate_request(user_request)
    if (
        form.get("scope", "").strip() == "selected"
        and not user_request.requested_tools
    ):
        errors.append(
            "Select at least one resource, or choose \"All applicable "
            "tasks\"."
        )
    return errors


LIFECYCLE_NAMES = {"onboard": "Onboarding", "offboard": "Offboarding"}


def _lifecycle_name(value: Optional[str]) -> str:
    text = (value or "").strip().lower()
    return LIFECYCLE_NAMES.get(text, text.capitalize())


def _format_timestamp(value: Optional[str]) -> str:
    if not value:
        return ""
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value
    return moment.strftime("%Y-%m-%d %H:%M UTC")


def create_app(
    settings: Optional[Settings] = None,
    client_factory: Optional[ClientFactory] = None,
    launch_token: Optional[str] = None,
    on_shutdown: Optional[Callable[[], None]] = None,
) -> Flask:
    """
    Build the application.

    launch_token and on_shutdown turn on "launcher mode", used by
    launch.py to run the UI for one sitting on an operator's own
    workstation: every page except /healthz and static files requires
    the browser session to have opened /launch/<token> first (so only
    the person who started it can use it), and POST /shutdown asks the
    launcher to stop the server.
    """

    settings = settings or Settings.from_env()
    client_factory = client_factory or default_client_factory()

    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.update(
        SECRET_KEY=settings.secret_key,
        SETTINGS=settings,
        MAX_CONTENT_LENGTH=MAX_REQUEST_BYTES,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=settings.is_production,
        SESSION_COOKIE_NAME="misoc_provisioning",
    )
    if settings.is_production:
        app.config.update(DEBUG=False, TESTING=False)

    app.jinja_env.filters["timestamp"] = _format_timestamp
    app.jinja_env.filters["lifecycle_name"] = _lifecycle_name

    matrix_cache = MatrixCache(settings.matrix_path)
    store = ExecutionStore(settings.execution_store_dir)
    person_fields = settings.person_assignment_fields

    # -----------------------------------------------------------------
    # REQUEST GUARDS
    # -----------------------------------------------------------------

    def csrf_token() -> str:
        token = session.get("csrf")
        if not token:
            token = secrets.token_hex(16)
            session["csrf"] = token
        return token

    @app.before_request
    def refuse_debug_in_production():
        if settings.is_production and app.debug:
            log_event(logger, "debug_mode_refused", logging.CRITICAL)
            abort(500)

    # In launcher mode the session stores a digest of this launch's
    # token, not a boolean, so a cookie left by an earlier sitting
    # (same SECRET_KEY, different token) does not pass the gate.
    launch_digest = (
        hashlib.sha256(launch_token.encode("utf-8")).hexdigest()
        if launch_token else None
    )

    if launch_token:
        @app.before_request
        def require_launch_session():
            if request.endpoint in ("static", "healthz", "launch"):
                return None
            if not hmac.compare_digest(
                str(session.get("launched", "")), launch_digest
            ):
                abort(
                    403,
                    "This application was started for one sitting. Open it "
                    "from the link the launcher printed, or start the "
                    "launcher again.",
                )

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            sent = request.form.get("csrf", "")
            expected = session.get("csrf", "")
            if not expected or not hmac.compare_digest(sent, expected):
                abort(
                    400,
                    "Your form session expired or the page was opened in "
                    "another tab. Reload the form and try again.",
                )

    @app.after_request
    def security_headers(response):
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; "
            "frame-ancestors 'none'; form-action 'self'; base-uri 'self'",
        )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if request.endpoint != "static":
            # Result pages contain employee details and Helix IDs.
            response.headers["Cache-Control"] = "no-store"
        return response

    # -----------------------------------------------------------------
    # OPERATOR AUTHORIZATION
    #
    # Identity comes from the internal SSO / reverse proxy: REMOTE_USER
    # in the WSGI environ (never client-controlled) or the configured
    # header. The header is trusted only when the proxy strips any
    # client-supplied copy or, when TRUSTED_PROXY_IPS is set, when the
    # request arrived from one of those proxies. The confirmation
    # phrase is a confirmation, not authorization.
    # -----------------------------------------------------------------

    def current_operator() -> Optional[str]:
        identity = (request.environ.get("REMOTE_USER") or "").strip()
        if identity:
            return identity
        if (
            settings.trusted_proxy_ips
            and request.remote_addr not in settings.trusted_proxy_ips
        ):
            return None
        identity = (
            request.headers.get(settings.operator_identity_header) or ""
        ).strip()
        return identity or None

    def live_execution_denial() -> Optional[str]:
        """Reason live execution is refused, or None when allowed."""

        if not settings.helix_enabled:
            return None
        if not settings.authorized_operators:
            return (
                "Live execution is disabled: no AUTHORIZED_OPERATORS are "
                "configured for this deployment."
            )
        operator = current_operator()
        if operator is None:
            return (
                "Live execution requires an identified operator. Open the "
                "application through the internal sign-in proxy."
            )
        if operator.lower() not in settings.authorized_operators:
            return (
                f"Operator \"{operator}\" is not authorized to execute "
                "production provisioning."
            )
        return None

    @app.context_processor
    def inject_globals() -> Dict[str, object]:
        # Every rendered page establishes the session token, so a form
        # reached from any page (including error pages) can be posted.
        csrf_token()
        return {
            "csrf_token": csrf_token,
            "helix_enabled": settings.helix_enabled,
            "app_env": settings.app_env,
            "operator": current_operator(),
            "confirmation_phrase": PRODUCTION_CONFIRMATION_PHRASE,
            "field_limits": FIELD_LIMITS,
            "status_meta": STATUS_META,
            "launcher_mode": on_shutdown is not None,
        }

    # -----------------------------------------------------------------
    # ERROR PAGES
    # -----------------------------------------------------------------

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        # A message passed to abort() is for the operator; Werkzeug's
        # stock description is replaced with a friendlier one.
        custom = error.description != type(error).description
        if error.code == 500:
            # Routed here by abort(500) and by handle_unexpected_error.
            description = HTTP_MESSAGES[500]
        elif custom and error.description:
            description = error.description
        else:
            description = HTTP_MESSAGES.get(error.code, error.description)
        return render_template(
            "error.html",
            title=error.name,
            message=description,
            code=error.code,
        ), error.code

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        logger.exception("event=unhandled_error path=%s", request.path)
        return handle_http_error(InternalServerError())

    # -----------------------------------------------------------------
    # HELPERS
    # -----------------------------------------------------------------

    def load_matrix_or_error():
        try:
            return matrix_cache.get(), None
        except MatrixLoadError as exc:
            log_event(logger, "matrix_unavailable", logging.ERROR,
                      error=type(exc).__name__)
            return None, str(exc)

    def planner_for(matrix: MatrixData) -> ProvisioningPlanner:
        return ProvisioningPlanner(
            matrix,
            person_assignment_supported=settings.person_assignment_supported,
        )

    def resource_options(matrix: MatrixData) -> List[Dict[str, object]]:
        options: Dict[str, Dict[str, object]] = {}
        for lifecycle in Lifecycle:
            for key, name in matrix.resource_choices(lifecycle):
                entry = options.setdefault(
                    key, {"key": key, "name": name, "lifecycles": []}
                )
                entry["lifecycles"].append(lifecycle.value)
        return sorted(options.values(), key=lambda o: str(o["name"]).lower())

    def render_form(matrix, matrix_error, form, errors=None, status=200):
        return render_template(
            "provision.html",
            matrix_error=matrix_error,
            resources=resource_options(matrix) if matrix else [],
            form=form,
            selected=[t for t in form.getlist("tools")] if hasattr(
                form, "getlist"
            ) else [],
            errors=errors or [],
        ), status

    def remember_preview(token: str, fingerprint: str) -> None:
        pending = [
            pair for pair in session.get("previews", []) if pair[0] != token
        ]
        pending.append([token, fingerprint])
        session["previews"] = pending[-MAX_PENDING_PREVIEWS:]

    def recall_preview(token: str) -> Optional[str]:
        for stored_token, fingerprint in session.get("previews", []):
            if hmac.compare_digest(stored_token, token):
                return fingerprint
        return None

    def forget_preview(token: str) -> None:
        pending = [
            pair for pair in session.get("previews", []) if pair[0] != token
        ]
        session["previews"] = pending

    def refuse(message: str, status: int, title: str = "Cannot continue"):
        return render_template(
            "error.html", title=title, message=message, code=status
        ), status

    # -----------------------------------------------------------------
    # ROUTES
    # -----------------------------------------------------------------

    if launch_token:
        @app.get("/launch/<token>")
        def launch(token: str):
            if not hmac.compare_digest(token, launch_token):
                abort(403, "That launch link is not valid for this session.")
            session["launched"] = launch_digest
            return redirect(url_for("provision"))

    if on_shutdown is not None:
        @app.post("/shutdown")
        def shutdown():
            log_event(logger, "launcher_shutdown_requested",
                      operator=current_operator())
            on_shutdown()
            return render_template("closed.html")

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "mode": settings.mode_label}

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
            recent=store.list_recent(5),
            live_denial=live_execution_denial(),
        )

    @app.route("/provision", methods=["GET", "POST"])
    def provision():
        # POST carries a previously entered request back from the
        # preview page ("Edit request") so nothing has to be retyped.
        matrix, matrix_error = load_matrix_or_error()
        form = request.form if request.method == "POST" else request.args
        return render_form(matrix, matrix_error, form)

    @app.post("/preview")
    def preview():
        matrix, matrix_error = load_matrix_or_error()
        if matrix is None:
            return refuse(matrix_error, 503, "Lifecycle matrix unavailable")

        user_request = _request_from_form(request.form)
        form_errors = _form_errors(request.form, user_request)
        if form_errors:
            log_event(logger, "form_rejected", logging.INFO,
                      errors=len(form_errors))
            return render_form(matrix, None, request.form, form_errors, 400)

        plan = planner_for(matrix).plan(user_request)
        log_event(
            logger,
            "plan_created",
            plan_id=plan.plan_id,
            lifecycle=user_request.request_type,
            tasks=plan.task_count,
            valid=plan.is_valid,
            operator=current_operator(),
        )
        if not plan.is_valid:
            log_event(
                logger,
                "validation_failed",
                logging.WARNING,
                plan_id=plan.plan_id,
                errors=len(plan.errors),
            )

        submission_token = uuid.uuid4().hex
        if plan.is_valid:
            remember_preview(submission_token, plan.fingerprint())

        return render_template(
            "preview.html",
            plan=plan,
            form=request.form,
            submission_token=submission_token,
            needs_password=(
                settings.helix_enabled and not settings.helix_password
            ),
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
            return refuse(denial, 403, "Execution not permitted")

        matrix, matrix_error = load_matrix_or_error()
        if matrix is None:
            return refuse(matrix_error, 503, "Lifecycle matrix unavailable")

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
            return refuse(
                "The plan has validation errors and cannot be executed. "
                "Return to the request form and preview it again.",
                400,
                "Plan is not valid",
            )

        expected_fingerprint = recall_preview(token)
        if expected_fingerprint is None:
            return refuse(
                "This preview is no longer valid. It may have expired, "
                "already been used, or belong to another browser session. "
                "Preview the request again before executing.",
                409,
                "Preview expired",
            )
        if not hmac.compare_digest(plan.fingerprint(), expected_fingerprint):
            forget_preview(token)
            return refuse(
                "The plan changed since it was previewed (the lifecycle "
                "matrix or the request was modified). Preview it again "
                "before executing.",
                409,
                "Plan changed since preview",
            )

        if settings.helix_enabled:
            if (
                request.form.get("confirmation", "")
                != PRODUCTION_CONFIRMATION_PHRASE
            ):
                return refuse(
                    f"Type {PRODUCTION_CONFIRMATION_PHRASE} exactly to "
                    "confirm a production write. Nothing was created.",
                    400,
                    "Confirmation required",
                )
        elif request.form.get("confirm") != "yes":
            return refuse(
                "Tick the confirmation box to run the offline simulation.",
                400,
                "Confirmation required",
            )

        execution_id = uuid.uuid4().hex
        holder = store.claim(token, execution_id)
        if holder:
            return redirect(url_for("result", execution_id=holder))

        operator = current_operator()
        log_event(
            logger,
            "execution_started",
            execution_id=execution_id,
            plan_id=plan.plan_id,
            mode=settings.mode_label,
            lifecycle=plan.lifecycle.value if plan.lifecycle else None,
            tasks=plan.task_count,
            operator=operator,
        )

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
                title="Could not sign in to Helix",
                message="Helix did not accept the sign-in. Nothing was "
                "created. Check the API account password and try again.",
                details=str(exc),
                code=502,
            ), 502
        finally:
            password = None

        # Signed in: this preview is now spent for the session. (A
        # failed sign-in keeps it, so the operator can simply retry.)
        forget_preview(token)

        # store.save runs before the first Helix write, as soon as the
        # CRQ number is known, and after every TAS created, so the
        # identifiers survive a crash mid-run.
        try:
            result = ProvisioningExecutor(
                client, person_fields=person_fields
            ).execute(
                plan,
                execution_id=execution_id,
                on_progress=store.save,
                operator=operator,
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
                title="Execution finished but could not be recorded",
                message="Helix was updated but the execution record could "
                "not be saved. Do not resubmit. Note these identifiers now.",
                details=format_execution(result),
                code=500,
            ), 500
        return redirect(url_for("result", execution_id=result.execution_id))

    @app.get("/result/<execution_id>")
    def result(execution_id: str):
        record = store.get(execution_id)
        if record is None:
            return refuse(
                "No execution record exists with that identifier. If you "
                "just submitted a request it may still be running; wait a "
                "moment and check History. Do not resubmit the request.",
                404,
                "Execution record not found",
            )
        return render_template(
            "result.html",
            result=record,
            meta=STATUS_META[record.status.value],
            summary=format_execution(record),
        )

    @app.get("/history")
    def history():
        records = store.list_recent(HISTORY_PAGE_SIZE)
        return render_template("history.html", records=records)

    return app
