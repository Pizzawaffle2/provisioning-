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

import csv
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
    TASK_COLUMNS,
    MatrixData,
    MatrixLoader,
    MatrixLoadError,
    export_task_sheet_csv,
    load_matrix,
    normalize_header,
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
  export <f.csv>
              convert the matrix workbook's task sheet to a CSV and
              switch to it (Review/Tools sheets stay in the workbook)
  edit        edit the CSV matrix in place: list, show <line>,
              set <line> <column> <value>, enable/disable <line>,
              add, del <line>
  status      mode, operator, matrix and store paths
  set         list the live-adjustable switches
  set <key> [value]
              flip a switch mid-session: mode (offline/live), color,
              verify-ssl, matrix <path>, store <path>. A bare on/off
              key toggles. "offline" and "live" also work directly.
  help        this text
  exit        leave the console (also Ctrl+D; Ctrl+C cancels a prompt)

IOS-style input
  ?           end any line with ? to list what can come next
              ("?", "se?", "set ?", "set mode ?")
  Tab         completes commands and switch keys (where readline is
              available; pip install pyreadline3 on Windows)
  prefixes    any unambiguous prefix runs the command ("hist", "onb");
              an ambiguous one lists the matches
"""

# Canonical commands with one-line hints, used by help (?), tab
# completion and prefix resolution. Aliases: quit/q -> exit,
# ? -> help, new -> provision.
COMMAND_HELP = {
    "onboard": "start an onboarding request",
    "offboard": "start an offboarding request",
    "provision": "start a request (prompts for the lifecycle)",
    "history": "list recent executions",
    "show": "show <id> - full report for one execution",
    "matrix": "lifecycle matrix status",
    "export": "export <file.csv> - convert the matrix to CSV, switch to it",
    "edit": "edit the CSV matrix in place (edit ? lists subcommands)",
    "status": "mode, operator, matrix and store paths",
    "set": "adjust a switch live (set ? lists them)",
    "live": "switch to live mode (gates still apply)",
    "offline": "switch to offline simulation",
    "help": "command summary",
    "exit": "leave the console",
}

COMMAND_ALIASES = {"quit": "exit", "q": "exit", "?": "help", "new": "provision"}

SWITCH_HELP = {
    "mode": "offline | live",
    "color": "on | off",
    "verify-ssl": "on | off (TLS checks for live Helix)",
    "matrix": "<path to workbook>",
    "store": "<directory for execution records>",
}

SWITCH_VALUES = {
    "mode": ("live", "offline"),
    "color": ("on", "off"),
    "verify-ssl": ("on", "off"),
}

EDIT_SUBCOMMANDS = {
    "list": "numbered task rows (line numbers include the header)",
    "show": "show <line> - every column of one row",
    "set": "set <line> <column> <value> - change one cell",
    "enable": "enable <line> - turn a task row on",
    "disable": "disable <line> - turn a task row off",
    "add": "add a row (prompts for each column)",
    "del": "del <line> - delete a row (asks first)",
}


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
        self._readline = None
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

    # -----------------------------------------------------------------
    # COMPLETION (IOS-style ? and Tab)
    # -----------------------------------------------------------------

    def resolve_command(self, command: str) -> Tuple[Optional[str], List[str]]:
        """
        Resolve a typed command, accepting any unambiguous prefix the
        way IOS does. Returns (canonical or None, matches).
        """

        command = COMMAND_ALIASES.get(command, command)
        if command in COMMAND_HELP:
            return command, [command]
        matches = sorted(c for c in COMMAND_HELP if c.startswith(command))
        if len(matches) == 1:
            return matches[0], matches
        return None, matches

    def completion_candidates(
        self, text: str
    ) -> List[Tuple[str, str]]:
        """(candidate, hint) pairs for the token being typed in text."""

        open_token = text == "" or text.endswith(" ")
        tokens = text.split()
        if open_token:
            prior, incomplete = tokens, ""
        else:
            prior, incomplete = tokens[:-1], tokens[-1].lower()
        if not prior:
            return [
                (name, hint)
                for name, hint in COMMAND_HELP.items()
                if name.startswith(incomplete)
            ]
        head, _ = self.resolve_command(prior[0].lower())
        if head == "set":
            if len(prior) == 1:
                return [
                    (key, hint)
                    for key, hint in SWITCH_HELP.items()
                    if key.startswith(incomplete)
                ]
            if len(prior) == 2:
                values = SWITCH_VALUES.get(prior[1].lower(), ())
                return [(v, "") for v in values if v.startswith(incomplete)]
        if head == "edit" and len(prior) == 1:
            return [
                (name, hint)
                for name, hint in EDIT_SUBCOMMANDS.items()
                if name.startswith(incomplete)
            ]
        return []

    def contextual_help(self, text: str) -> None:
        candidates = self.completion_candidates(text)
        if not candidates:
            self.info("No completions here.")
            return
        for name, hint in candidates:
            self.say(f"      {name:<12} {hint}".rstrip(), "dim")

    def _install_tab_completion(self) -> None:
        """Tab completes commands where a readline module exists."""

        if self._input is not input:
            return
        try:
            import readline  # pyreadline3 provides this on Windows
        except ImportError:
            return
        self._readline = readline
        readline.set_completer_delims(" ")
        readline.set_completer(self._tab_complete)
        readline.parse_and_bind("tab: complete")

    def _tab_complete(self, text: str, state: int) -> Optional[str]:
        buffer = self._readline.get_line_buffer()
        names = [name for name, _ in self.completion_candidates(buffer)]
        if text:
            names = [n for n in names if n.startswith(text.lower())]
        try:
            return names[state] + " "
        except IndexError:
            return None

    def run(self) -> int:
        self._install_tab_completion()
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
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.endswith("?"):
                # IOS-style: end any line with ? to see what fits next.
                self.contextual_help(stripped[:-1])
                continue
            command, _, argument = stripped.partition(" ")
            resolved, matches = self.resolve_command(command.lower())
            if resolved is None:
                if matches:
                    self.err(
                        f"Ambiguous command: {command} "
                        f"({', '.join(matches)})."
                    )
                else:
                    self.err(f"Unknown command: {command}. Type help.")
                continue
            if resolved == "exit":
                self.info("Session closed.")
                return 0
            try:
                self.dispatch(resolved, argument.strip())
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
        elif command == "export":
            self.export_csv(argument)
        elif command == "edit":
            self.edit_command(argument)
        elif command == "status":
            self.status()
        elif command == "set":
            self.set_command(argument)
        elif command in ("live", "offline"):
            self._set_mode(command)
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

    # -----------------------------------------------------------------
    # LIVE SWITCHES
    # -----------------------------------------------------------------

    def set_command(self, argument: str) -> None:
        """Adjust a switch mid-session. Bare `set` lists them."""

        key, _, value = argument.partition(" ")
        key = key.lower()
        value = value.strip()
        if not key:
            self.show_switches()
            return
        handler = {
            "mode": self._set_mode,
            "color": self._set_color,
            "colors": self._set_color,
            "verify-ssl": self._set_verify_ssl,
            "ssl": self._set_verify_ssl,
            "matrix": self._set_matrix,
            "store": self._set_store,
        }.get(key)
        if handler is None:
            self.err(f"Unknown switch: {key}. Type set to list them.")
            return
        handler(value)

    def show_switches(self) -> None:
        s = self.settings
        on_off = lambda flag: "on" if flag else "off"  # noqa: E731
        self.info("Switches (set <key> [value]; a bare on/off key toggles):")
        self.say(f"      mode        {s.mode_label:<12} offline | live", "dim")
        self.say(
            f"      color       {on_off(self.palette.enabled):<12} on | off",
            "dim",
        )
        self.say(
            f"      verify-ssl  {on_off(s.helix_verify_ssl):<12} on | off"
            "  (TLS checks for live Helix)",
            "dim",
        )
        self.say(f"      matrix      {s.matrix_path or '(unset)'}", "dim")
        self.say(f"      store       {s.execution_store_dir}", "dim")

    def _parse_on_off(self, value: str, current: bool) -> Optional[bool]:
        if value == "":
            return not current
        if value in ("on", "true", "yes", "1"):
            return True
        if value in ("off", "false", "no", "0"):
            return False
        self.err("Use on or off (bare toggles).")
        return None

    def _set_mode(self, value: str) -> None:
        value = value.lower()
        if value == "":
            target = not self.settings.helix_enabled
        elif value in ("live", "on"):
            target = True
        elif value in ("offline", "off"):
            target = False
        else:
            self.err("Use: set mode live | offline")
            return
        if (
            target
            and self.settings.is_production
            and not self.settings.helix_verify_ssl
        ):
            self.err(
                "Refused: live mode with verify-ssl off is not allowed "
                "in production. set verify-ssl on first."
            )
            return
        if target == self.settings.helix_enabled:
            self.info(f"Already {self.settings.mode_label}.")
            return
        self.settings.helix_enabled = target
        log_event(
            logger, "mode_switched", mode=self.settings.mode_label,
            operator=self.operator,
        )
        self.say(f"    mode     : {self.mode_badge}")
        if target:
            self.warn(
                "Live mode: executions create real CRQs and tasks in "
                "production Helix."
            )
            denial = self.live_execution_denial()
            if denial:
                self.warn(denial)
            else:
                self.ok(
                    f"{self.operator} is authorized for live execution."
                )
        else:
            self.info(
                "Offline mode: executions are simulated; nothing touches "
                "Helix."
            )

    def _set_color(self, value: str) -> None:
        target = self._parse_on_off(value.lower(), self.palette.enabled)
        if target is None:
            return
        self.palette.enabled = target
        self.ok(f"Colors {'on' if target else 'off'}.")

    def _set_verify_ssl(self, value: str) -> None:
        target = self._parse_on_off(
            value.lower(), self.settings.helix_verify_ssl
        )
        if target is None:
            return
        if (
            not target
            and self.settings.is_production
            and self.settings.helix_enabled
        ):
            self.err(
                "Refused: verify-ssl cannot be turned off in production "
                "while live mode is on."
            )
            return
        self.settings.helix_verify_ssl = target
        if target:
            self.ok("TLS verification on for live Helix connections.")
        else:
            self.warn(
                "TLS verification OFF: live Helix connections will not "
                "check certificates."
            )

    def _set_matrix(self, value: str) -> None:
        if not value:
            self.err("Usage: set matrix <path to workbook>")
            return
        path = Path(value).expanduser()
        if not path.is_file():
            self.err(f"No such file: {path}")
            return
        self.settings.matrix_path = path
        self._matrix_cached = None
        if self.load_matrix() is not None:
            self.ok(f"Matrix now {path}")

    def _set_store(self, value: str) -> None:
        if not value:
            self.err("Usage: set store <directory for records>")
            return
        path = Path(value).expanduser()
        self.settings.execution_store_dir = path
        self.store = ExecutionStore(path)
        self.ok(f"Execution records now land in {path}")

    # -----------------------------------------------------------------
    # MATRIX AS CSV: EXPORT AND IN-PLACE EDITING
    # -----------------------------------------------------------------

    def export_csv(self, argument: str) -> None:
        """Convert the workbook's task sheet to CSV and switch to it."""

        if not argument:
            self.err("Usage: export <file.csv>")
            return
        source = self.settings.matrix_path
        if not source:
            self.err("MATRIX_PATH is not configured.")
            return
        if Path(source).suffix.lower() == ".csv":
            self.err("The matrix is already a CSV; edit works on it now.")
            return
        target = Path(argument).expanduser()
        if target.suffix.lower() != ".csv":
            self.err("The target must end in .csv")
            return
        try:
            count = export_task_sheet_csv(source, target)
        except MatrixLoadError as exc:
            self.err(f"Export failed: {exc}")
            return
        self.ok(f"Wrote {count} task rows to {target}")
        self.warn(
            "The CSV holds the task sheet only; Review and Tools "
            "sheets stay in the workbook."
        )
        self.settings.matrix_path = target
        self._matrix_cached = None
        matrix = self.load_matrix()
        if matrix is not None:
            self.ok(
                f"Matrix now {target} "
                f"({len(matrix.definitions)} tasks). Type edit to change it."
            )

    def edit_command(self, argument: str) -> None:
        path = self.settings.matrix_path
        if not path or Path(path).suffix.lower() != ".csv":
            self.err(
                "Editing works on a CSV matrix. Run: export <file.csv> "
                "first."
            )
            return
        path = Path(path)
        sub, _, rest = argument.partition(" ")
        sub = sub.lower()
        rest = rest.strip()
        if sub in ("", "list", "ls"):
            self._edit_list(path)
        elif sub == "show":
            self._edit_show(path, rest)
        elif sub == "set":
            self._edit_set(path, rest)
        elif sub in ("enable", "disable"):
            self._edit_toggle_row(path, rest, sub == "enable")
        elif sub == "add":
            self._edit_add(path)
        elif sub in ("del", "delete", "rm"):
            self._edit_delete(path, rest)
        else:
            self.err(
                "Usage: edit [list | show <line> | set <line> <column> "
                "<value> | enable <line> | disable <line> | add | "
                "del <line>]"
            )

    def _read_matrix_csv(self, path: Path) -> Optional[List[List[str]]]:
        try:
            with open(path, newline="", encoding="utf-8-sig") as handle:
                rows = [list(row) for row in csv.reader(handle)]
        except OSError as exc:
            self.err(f"Could not read {path}: {exc}")
            return None
        if not rows:
            self.err(f"{path} is empty.")
            return None
        return rows

    def _save_matrix_csv(self, path: Path, rows: List[List[str]]) -> None:
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "w", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerows(rows)
        os.replace(tmp, path)
        self._matrix_cached = None
        matrix = self.load_matrix()
        if matrix is None:
            return
        self.ok(
            f"Saved {path.name}: {len(matrix.definitions)} valid task "
            "rows."
        )
        for issue in matrix.issues:
            self.warn(f"Row rejected - {issue}")

    def _edit_line(
        self, rows: List[List[str]], line_text: str
    ) -> Optional[int]:
        try:
            line = int(line_text)
        except ValueError:
            line = -1
        if not 2 <= line <= len(rows):
            self.err(
                f"Give a line number from 2 to {len(rows)} "
                "(line 1 is the header; edit list shows them)."
            )
            return None
        return line

    def _resolve_column(
        self, header: List[str], name: str
    ) -> Optional[int]:
        normalized = [normalize_header(h) for h in header]
        wanted = normalize_header(name)
        if wanted in normalized:
            return normalized.index(wanted)
        for alias in TASK_COLUMNS.get(wanted, ()):
            if alias in normalized:
                return normalized.index(alias)
        return None

    @staticmethod
    def _column_map(header: List[str]) -> dict:
        return MatrixLoader._map_columns("CSV", list(header), TASK_COLUMNS, ())

    def _edit_list(self, path: Path) -> None:
        rows = self._read_matrix_csv(path)
        if rows is None:
            return
        mapping = self._column_map(rows[0])

        def cell(row: List[str], name: str) -> str:
            index = mapping.get(name)
            if index is None or index >= len(row):
                return ""
            return (row[index] or "").strip()

        self.info(f"{path.name} (edit set <line> <column> <value>):")
        for line, row in enumerate(rows[1:], start=2):
            if not any(value.strip() for value in row):
                continue
            enabled = cell(row, "enabled").lower()
            marker = "off" if enabled in ("no", "n", "false", "0",
                                          "disabled", "inactive") else "on "
            self.say(
                f"  {line:>4}  [{marker}] "
                f"{cell(row, 'resource_key'):<18} "
                f"{cell(row, 'lifecycle'):<9} "
                f"seq {cell(row, 'sequence') or '-':<3} "
                f"{cell(row, 'task_name')[:46]}",
                "dim",
            )

    def _edit_show(self, path: Path, rest: str) -> None:
        rows = self._read_matrix_csv(path)
        if rows is None:
            return
        line = self._edit_line(rows, rest)
        if line is None:
            return
        header, row = rows[0], rows[line - 1]
        self.info(f"Line {line}:")
        for index, name in enumerate(header):
            value = row[index] if index < len(row) else ""
            self.say(f"      {name:<22} {value}", "dim")

    def _edit_set(self, path: Path, rest: str) -> None:
        parts = rest.split(None, 2)
        if len(parts) < 2:
            self.err("Usage: edit set <line> <column> <value>")
            return
        line_text, column = parts[0], parts[1]
        value = parts[2] if len(parts) == 3 else ""
        rows = self._read_matrix_csv(path)
        if rows is None:
            return
        line = self._edit_line(rows, line_text)
        if line is None:
            return
        index = self._resolve_column(rows[0], column)
        if index is None:
            self.err(
                f"No column {column!r}. Columns: "
                + ", ".join(str(h) for h in rows[0])
            )
            return
        row = rows[line - 1]
        while len(row) <= index:
            row.append("")
        row[index] = value
        self._save_matrix_csv(path, rows)

    def _edit_toggle_row(
        self, path: Path, rest: str, enable: bool
    ) -> None:
        rows = self._read_matrix_csv(path)
        if rows is None:
            return
        line = self._edit_line(rows, rest)
        if line is None:
            return
        index = self._column_map(rows[0]).get("enabled")
        if index is None:
            rows[0].append("Enabled")
            index = len(rows[0]) - 1
        row = rows[line - 1]
        while len(row) <= index:
            row.append("")
        row[index] = "yes" if enable else "no"
        self._save_matrix_csv(path, rows)

    def _edit_add(self, path: Path) -> None:
        rows = self._read_matrix_csv(path)
        if rows is None:
            return
        self.info("New row; blank leaves a cell empty. Ctrl+C cancels.")
        new_row = [self.ask(str(name)).strip() for name in rows[0]]
        if not any(new_row):
            self.warn("All cells blank; nothing was added.")
            return
        rows.append(new_row)
        self._save_matrix_csv(path, rows)

    def _edit_delete(self, path: Path, rest: str) -> None:
        rows = self._read_matrix_csv(path)
        if rows is None:
            return
        line = self._edit_line(rows, rest)
        if line is None:
            return
        preview = ", ".join(v for v in rows[line - 1] if v.strip())[:70]
        self.warn(f"Line {line}: {preview}")
        answer = self.ask("delete this row? (y/N)").strip().lower()
        if answer not in ("y", "yes"):
            self.info("Kept.")
            return
        del rows[line - 1]
        self._save_matrix_csv(path, rows)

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
