# =====================================================================
# FILE: app/cli/console.py
# =====================================================================
"""
The interactive terminal console: the whole provisioning flow as an
inline, prompt-driven session, in the style of a classic terminal
tool. This is the interim interface until the Demisto/XSOAR
integration exists for automated runs.

    python misoc.py

The console reuses the exact same engine as every other entry point:
MatrixLoader -> ProvisioningPlanner -> ProvisioningPlan ->
ProvisioningExecutor -> ExecutionStore. Nothing here makes a business
decision or builds a Helix payload.

Safety gates are the same as the web application:

- Offline mode (HELIX_ENABLED=false) runs against FakeHelixClient and
  asks for a y/N confirmation.
- Live mode requires the workstation login to be in
  AUTHORIZED_OPERATORS, the phrase CREATE-PROD typed exactly, and the
  API password (from HELIX_PASSWORD or prompted, never echoed, never
  stored).
- The execution record is written before the first Helix write and
  after every identifier, so a crash mid-run loses nothing.
- Nothing is retried and nothing is rolled back.
"""

import getpass
import logging
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Callable, List, Optional, TextIO, Tuple

from app.helix.client import FakeHelixClient, HelixClient, RealHelixClient
from app.logging_utils import log_event
from app.models.plan import ProvisioningPlan
from app.models.provisioning_task import Lifecycle
from app.models.user_request import UserRequest
from app.services.execution_store import ExecutionStore
from app.services.executor import ProvisioningExecutor
from app.services.matrix_loader import (
    MatrixData,
    MatrixLoadError,
    load_matrix,
)
from app.services.planner import (
    EMAIL_PATTERN,
    FIELD_LIMITS,
    ProvisioningPlanner,
)
from app.services.reporting import format_execution, format_plan
from config.settings import Settings

logger = logging.getLogger(__name__)

PRODUCTION_CONFIRMATION_PHRASE = "CREATE-PROD"

BANNER = r"""
 ___________________________________________________________________
|                                                                   |
|   __  __ _ ____   ___   ____                                      |
|  |  \/  (_) ___| / _ \ / ___|   MiSOC PROVISIONING CONSOLE        |
|  | |\/| | \___ \| | | | |       Helix CRQ/TAS generator           |
|  | |  | | |___) | |_| | |___    one request -> one CRQ -> N TAS   |
|  |_|  |_|_|____/ \___/ \____|                                     |
|___________________________________________________________________|
"""

HELP_TEXT = """\
Commands
  onboard     start an onboarding request (prompts for each field)
  offboard    start an offboarding request
  history     list recent executions
  show <id>   full report for one execution
  matrix      lifecycle matrix status (rows, resources, problems)
  status      mode, operator, matrix and store paths
  help        this text
  exit        leave the console (also Ctrl+D; Ctrl+C cancels a prompt)
"""


# =====================================================================
# TERMINAL OUTPUT
# =====================================================================

class Palette:
    """ANSI colors, or empty strings when the stream is not a tty."""

    CODES = {
        "reset": "\x1b[0m",
        "bold": "\x1b[1m",
        "dim": "\x1b[2m",
        "green": "\x1b[32m",
        "bright_green": "\x1b[92m",
        "red": "\x1b[91m",
        "yellow": "\x1b[93m",
        "cyan": "\x1b[96m",
    }

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def paint(self, text: str, *styles: str) -> str:
        if not self.enabled or not styles:
            return text
        prefix = "".join(self.CODES[s] for s in styles)
        return f"{prefix}{text}{self.CODES['reset']}"


def _stream_supports_color(stream: TextIO) -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if not hasattr(stream, "isatty") or not stream.isatty():
        return False
    if sys.platform == "win32":
        # Modern Windows terminals honour VT sequences once enabled.
        os.system("")
    return True


class PromptCancelled(Exception):
    """The operator pressed Ctrl+C at a prompt: abandon the flow."""


# =====================================================================
# CONSOLE
# =====================================================================

class Console:
    """
    One interactive sitting. Collaborators are injectable so the whole
    flow is testable without a terminal.
    """

    def __init__(
        self,
        settings: Settings,
        input_fn: Callable[[str], str] = input,
        getpass_fn: Callable[[str], str] = getpass.getpass,
        out: TextIO = sys.stdout,
        client_factory: Optional[
            Callable[[Settings, Optional[str]], HelixClient]
        ] = None,
        operator: Optional[str] = None,
        color: Optional[bool] = None,
    ) -> None:
        self.settings = settings
        self._input = input_fn
        self._getpass = getpass_fn
        self.out = out
        self.palette = Palette(
            _stream_supports_color(out) if color is None else color
        )
        self.operator = operator or getpass.getuser()
        self.store = ExecutionStore(settings.execution_store_dir)
        self._matrix_cached: Optional[Tuple[float, MatrixData]] = None
        self._shared_fake = FakeHelixClient()
        self._client_factory = client_factory or self._default_factory

    # -----------------------------------------------------------------
    # OUTPUT HELPERS
    # -----------------------------------------------------------------

    def say(self, text: str = "", *styles: str) -> None:
        self.out.write(self.palette.paint(text, *styles) + "\n")

    def ok(self, text: str) -> None:
        self.say(f"[+] {text}", "bright_green")

    def info(self, text: str) -> None:
        self.say(f"[*] {text}", "cyan")

    def warn(self, text: str) -> None:
        self.say(f"[!] {text}", "yellow")

    def err(self, text: str) -> None:
        self.say(f"[x] {text}", "red")

    @property
    def mode_badge(self) -> str:
        if self.settings.helix_enabled:
            return self.palette.paint(
                "LIVE :: PRODUCTION HELIX", "bold", "red"
            )
        return self.palette.paint("OFFLINE :: SIMULATION", "bold", "green")

    def ask(self, label: str) -> str:
        prompt = (
            self.palette.paint(f"{label}", "bold", "bright_green")
            + self.palette.paint(" > ", "dim")
        )
        try:
            return self._input(prompt)
        except KeyboardInterrupt:
            self.say()
            raise PromptCancelled()

    # -----------------------------------------------------------------
    # MATRIX
    # -----------------------------------------------------------------

    def load_matrix(self) -> Optional[MatrixData]:
        """Reload the workbook when its modification time changes."""

        path = self.settings.matrix_path
        if not path:
            self.err(
                "MATRIX_PATH is not configured. Point it at the "
                "normalized MiSOC lifecycle workbook."
            )
            return None
        try:
            mtime = Path(path).stat().st_mtime
        except OSError:
            mtime = -1.0
        if self._matrix_cached and self._matrix_cached[0] == mtime:
            return self._matrix_cached[1]
        try:
            data = load_matrix(path)
        except MatrixLoadError as exc:
            log_event(logger, "matrix_unavailable", logging.ERROR,
                      error=type(exc).__name__)
            self.err(f"Matrix could not be loaded: {exc}")
            return None
        self._matrix_cached = (mtime, data)
        return data

    def planner(self, matrix: MatrixData) -> ProvisioningPlanner:
        return ProvisioningPlanner(
            matrix,
            person_assignment_supported=(
                self.settings.person_assignment_supported
            ),
        )

    # -----------------------------------------------------------------
    # CLIENT
    # -----------------------------------------------------------------

    def _default_factory(
        self, settings: Settings, password: Optional[str]
    ) -> HelixClient:
        if not settings.helix_enabled:
            return self._shared_fake
        return RealHelixClient(
            base_url=settings.helix_base_url,
            username=settings.helix_username,
            password=password or settings.helix_password or "",
            verify_ssl=settings.helix_verify_ssl,
        )

    # -----------------------------------------------------------------
    # SESSION
    # -----------------------------------------------------------------

    def run(self) -> int:
        self.say(BANNER, "bright_green")
        self.say(f"    mode     : {self.mode_badge}")
        self.say(f"    operator : {self.operator}")
        self.say(f"    matrix   : {self.settings.matrix_path or '(unset)'}")
        self.say(f"    records  : {self.settings.execution_store_dir}")
        self.say()
        if self.settings.helix_enabled:
            self.warn(
                "Live mode: executions create real CRQs and tasks in "
                "production Helix."
            )
        else:
            self.info(
                "Offline mode: executions are simulated; nothing touches "
                "Helix."
            )
        self.say(HELP_TEXT)

        while True:
            try:
                line = self.ask(f"misoc@{self.settings.mode_label}")
            except (PromptCancelled, EOFError):
                self.say()
                self.info("Session closed.")
                return 0
            command, _, argument = line.strip().partition(" ")
            command = command.lower()
            if not command:
                continue
            if command in ("exit", "quit", "q"):
                self.info("Session closed.")
                return 0
            try:
                self.dispatch(command, argument.strip())
            except PromptCancelled:
                self.warn("Cancelled. Nothing was created.")

    def dispatch(self, command: str, argument: str) -> None:
        if command in ("onboard", "offboard"):
            self.provision(command)
        elif command in ("provision", "new"):
            self.provision(self.prompt_lifecycle())
        elif command == "history":
            self.history()
        elif command == "show":
            self.show(argument)
        elif command == "matrix":
            self.matrix_status()
        elif command == "status":
            self.status()
        elif command in ("help", "?"):
            self.say(HELP_TEXT)
        else:
            self.err(f"Unknown command: {command}. Type help.")

    # -----------------------------------------------------------------
    # COMMANDS
    # -----------------------------------------------------------------

    def status(self) -> None:
        self.say(f"    mode     : {self.mode_badge}")
        self.say(f"    operator : {self.operator}")
        self.say(f"    matrix   : {self.settings.matrix_path or '(unset)'}")
        self.say(f"    records  : {self.settings.execution_store_dir}")
        if self.settings.helix_enabled:
            if not self.settings.authorized_operators:
                self.warn(
                    "No AUTHORIZED_OPERATORS configured: nobody can "
                    "execute live."
                )
            elif self.operator.lower() in self.settings.authorized_operators:
                self.ok(f"{self.operator} is authorized for live execution.")
            else:
                self.warn(
                    f"{self.operator} is NOT in AUTHORIZED_OPERATORS; "
                    "execution will be refused."
                )

    def matrix_status(self) -> None:
        matrix = self.load_matrix()
        if matrix is None:
            return
        self.ok(f"Matrix loaded: {matrix.source}")
        for lifecycle in Lifecycle:
            rows = matrix.for_lifecycle(lifecycle)
            enabled = sum(1 for d in rows if d.enabled)
            resources = len(matrix.resource_choices(lifecycle))
            self.say(
                f"    {lifecycle.value:<9} {len(rows)} rows, "
                f"{enabled} enabled, {resources} resources"
            )
        for issue in matrix.issues:
            self.warn(f"Row rejected - {issue}")
        for warning in matrix.warnings:
            self.warn(warning)
        open_items = matrix.general_review_items
        if open_items:
            self.warn(f"{len(open_items)} open general Review item(s).")

    def history(self) -> None:
        records = self.store.list_recent(20)
        if not records:
            self.info("No executions recorded yet.")
            return
        for record in records:
            marker, style = {
                "succeeded": ("+", "bright_green"),
                "partial": ("!", "yellow"),
                "crq_failed": ("x", "red"),
                "in_progress": ("?", "yellow"),
            }[record.status.value]
            self.say(
                f"  [{marker}] {record.execution_id}  "
                f"{record.started_at[:19]}  "
                f"{(record.lifecycle or ''):<8} "
                f"{record.user_full_name:<24} "
                f"CRQ {record.crq_number or '-':<15} "
                f"{len(record.succeeded)}/{len(record.tasks)} tasks "
                f"({record.backend})",
                style,
            )
        self.say()
        self.info("show <id> prints the full report.")

    def show(self, execution_id: str) -> None:
        if not execution_id:
            self.err("Usage: show <execution id>")
            return
        record = self.store.get(execution_id)
        if record is None:
            self.err(f"No record for {execution_id!r}.")
            return
        self.say(format_execution(record))

    # -----------------------------------------------------------------
    # PROVISIONING FLOW
    # -----------------------------------------------------------------

    def prompt_lifecycle(self) -> str:
        while True:
            value = self.ask("lifecycle (onboard/offboard)").strip().lower()
            if value in ("onboard", "offboard"):
                return value
            self.err("Enter onboard or offboard.")

    def prompt_field(
        self,
        label: str,
        field: str,
        required: bool = True,
        validator: Optional[Callable[[str], Optional[str]]] = None,
    ) -> str:
        limit = FIELD_LIMITS.get(field)
        while True:
            value = self.ask(label).strip()
            if not value:
                if not required:
                    return ""
                self.err(f"{label} is required.")
                continue
            if limit and len(value) > limit:
                self.err(
                    f"{label} must be {limit} characters or fewer "
                    f"(currently {len(value)})."
                )
                continue
            if validator:
                problem = validator(value)
                if problem:
                    self.err(problem)
                    continue
            return value

    def prompt_tools(
        self, matrix: MatrixData, lifecycle: Lifecycle
    ) -> List[str]:
        choices = matrix.resource_choices(lifecycle)
        self.say()
        self.info(
            f"Resources with {lifecycle.value} rows "
            "(blank = all applicable tasks):"
        )
        for index, (key, name) in enumerate(choices, start=1):
            self.say(f"      {index:>2}. {name}  [{key}]", "dim")
        valid_keys = {key for key, _ in choices}
        while True:
            raw = self.ask("resources (numbers or keys, comma-separated)")
            raw = raw.strip()
            if not raw:
                return []
            selected: List[str] = []
            bad: List[str] = []
            for item in (part.strip() for part in raw.split(",")):
                if not item:
                    continue
                if item.isdigit() and 1 <= int(item) <= len(choices):
                    key = choices[int(item) - 1][0]
                else:
                    key = item.lower()
                    if key not in valid_keys:
                        bad.append(item)
                        continue
                if key not in selected:
                    selected.append(key)
            if bad:
                self.err(
                    "Not in the list: " + ", ".join(bad)
                    + ". Use the numbers or keys shown above."
                )
                continue
            return selected

    def collect_request(
        self, lifecycle_value: str, matrix: MatrixData
    ) -> UserRequest:
        lifecycle = Lifecycle(lifecycle_value)
        self.say()
        self.info(
            f"New {lifecycle.value} request. Ctrl+C cancels at any prompt."
        )
        first = self.prompt_field("first name", "first_name")
        last = self.prompt_field("last name", "last_name")
        username = self.prompt_field(
            "username",
            "username",
            validator=lambda v: (
                "Username must not contain spaces."
                if re.search(r"\s", v) else None
            ),
        )
        email = self.prompt_field(
            "email",
            "email",
            validator=lambda v: (
                None if EMAIL_PATTERN.match(v)
                else f"Email {v!r} is not a valid address."
            ),
        )
        manager = self.prompt_field("manager (full name)", "manager_name")
        tools = self.prompt_tools(matrix, lifecycle)
        notes = self.prompt_field("notes (optional)", "notes", required=False)
        return UserRequest(
            first_name=first,
            last_name=last,
            username=username,
            email=email,
            manager_name=manager,
            request_type=lifecycle.value,
            requested_tools=tools,
            notes=notes,
        )

    def provision(self, lifecycle_value: str) -> None:
        matrix = self.load_matrix()
        if matrix is None:
            return
        request = self.collect_request(lifecycle_value, matrix)
        plan = self.planner(matrix).plan(request)

        self.say()
        self.say(format_plan(plan))
        self.say()

        if not plan.is_valid:
            self.err(
                "The plan has validation errors and cannot be executed. "
                "Fix the request or the matrix and start again."
            )
            return

        self.execute(plan)

    # -----------------------------------------------------------------
    # CONFIRMATION AND EXECUTION
    # -----------------------------------------------------------------

    def live_execution_denial(self) -> Optional[str]:
        """Reason live execution is refused, or None when allowed."""

        if not self.settings.helix_enabled:
            return None
        if not self.settings.authorized_operators:
            return (
                "Live execution is disabled: no AUTHORIZED_OPERATORS are "
                "configured."
            )
        if self.operator.lower() not in self.settings.authorized_operators:
            return (
                f"Operator \"{self.operator}\" is not authorized to "
                "execute production provisioning."
            )
        return None

    def confirm(self) -> Optional[str]:
        """
        Walk the confirmation gate. Returns the password to sign in
        with ("" means offline, or HELIX_PASSWORD is configured), or
        None when the operator backed out.
        """

        if not self.settings.helix_enabled:
            answer = self.ask("run offline simulation? (y/N)").strip().lower()
            if answer not in ("y", "yes"):
                self.warn("Not confirmed. Nothing was created.")
                return None
            return ""

        self.say()
        self.warn(
            "This will create a REAL change request and REAL tasks in "
            "production Helix. There is no undo."
        )
        phrase = self.ask(
            f"type {PRODUCTION_CONFIRMATION_PHRASE} to confirm"
        ).strip()
        if phrase != PRODUCTION_CONFIRMATION_PHRASE:
            self.warn("Confirmation did not match. Nothing was created.")
            return None
        if self.settings.helix_password:
            return ""
        try:
            password = self._getpass(
                f"Helix password for {self.settings.helix_username}: "
            )
        except KeyboardInterrupt:
            self.say()
            raise PromptCancelled()
        if not password:
            self.warn("No password entered. Nothing was created.")
            return None
        return password

    def execute(self, plan: ProvisioningPlan) -> None:
        denial = self.live_execution_denial()
        if denial:
            log_event(
                logger, "execution_denied", logging.WARNING,
                operator=self.operator,
            )
            self.err(denial)
            return

        password = self.confirm()
        if password is None:
            return

        execution_id = uuid.uuid4().hex
        log_event(
            logger,
            "execution_started",
            execution_id=execution_id,
            plan_id=plan.plan_id,
            mode=self.settings.mode_label,
            lifecycle=plan.lifecycle.value if plan.lifecycle else None,
            tasks=plan.task_count,
            operator=self.operator,
        )

        try:
            client = self._client_factory(self.settings, password or None)
        except Exception as exc:
            log_event(
                logger, "helix_login_failed", logging.ERROR,
                error=type(exc).__name__,
            )
            self.err(
                "Helix did not accept the sign-in. Nothing was created. "
                "Check the API account password and try again."
            )
            self.say(f"    {exc}", "dim")
            return
        finally:
            password = None

        self.say()
        self.info(f"Executing {execution_id} ...")

        # store.save runs before the first Helix write, as soon as the
        # CRQ number is known, and after every TAS created, so the
        # identifiers survive a crash mid-run.
        try:
            result = ProvisioningExecutor(
                client,
                person_fields=self.settings.person_assignment_fields,
            ).execute(
                plan,
                execution_id=execution_id,
                on_progress=self.store.save,
                operator=self.operator,
            )
        finally:
            if isinstance(client, RealHelixClient):
                client.close()

        try:
            self.store.save(result)
        except Exception as exc:
            log_event(
                logger,
                "execution_record_failed",
                logging.ERROR,
                execution_id=result.execution_id,
                crq=result.crq_number,
                error=type(exc).__name__,
            )
            self.err(
                "Execution finished but the record could not be saved. "
                "Do NOT resubmit. Note these identifiers now."
            )

        self.say()
        self.say(format_execution(result))
        self.say()
        if result.status.value == "succeeded":
            self.ok(f"Recorded as {result.execution_id}.")
        else:
            self.warn(
                f"Recorded as {result.execution_id}. Do NOT re-run this "
                "request; see the report above."
            )
