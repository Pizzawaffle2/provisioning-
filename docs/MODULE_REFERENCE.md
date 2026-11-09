# Module reference

The engineering behind every module under `app/` and `config/`. For
each: what it is for, its public surface, how it works, the invariants
it guarantees, how it fails, the tests that pin it down, and what to
watch when changing it. Read `DEVELOPER_GUIDE.md` first for the
principles.

Modules are listed in dependency order, lowest first.

---

## `app/logging_utils.py`

**Purpose.** One function for structured, greppable log lines, and a
`basicConfig` wrapper.

**Public surface.**

- `configure_logging(level=logging.INFO)`: sets the root logger format
  to `asctime level name message`. Called once from `wsgi.py`.
- `log_event(logger, event, level=INFO, **fields)`: logs
  `event=<name> key=value ...`. Values containing whitespace are
  JSON-quoted. Any field whose name (case-insensitive) is in
  `_SENSITIVE_KEYS` (`password`, `token`, `jwt`, `authorization`,
  `secret`) is replaced with `<redacted>`.

**Invariants.** A line is always a single physical line. Redaction is by
key name only; a secret passed under another key is not caught, so
callers must still not pass secrets.

**Tests.** `test_cli_and_settings.py::test_log_event_redacts_sensitive_fields`.

**Changing it.** Adding a sensitive key name is safe. Changing the line
format breaks anyone grepping production logs; announce it.

---

## `app/models/user_request.py`

**Purpose.** `UserRequest`, the operator's input.

**Fields.** `first_name`, `last_name`, `username`, `email`,
`manager_name`, `request_type` (`"onboard"`/`"offboard"`, aliases
accepted downstream), `requested_tools` (list of resource keys; empty
means all), `notes`. Property `full_name`.

**Invariants.** It is a plain container. Validation lives in
`planner.validate_request`; nothing here checks anything.

---

## `app/models/provisioning_task.py`

**Purpose.** The shape of one workbook row and the two kinds of
assignment.

**Public surface.**

- `Lifecycle` enum (`ONBOARD`, `OFFBOARD`), `AssignmentType` enum
  (`QUEUE`, `PERSON`).
- `parse_lifecycle(value)`, `parse_assignment_type(value)`: tolerant
  parsers using `LIFECYCLE_ALIASES` / `ASSIGNMENT_TYPE_ALIASES` after
  lower-casing and collapsing spaces, hyphens and underscores. Return
  `None` for unknown input.
- `QueueAssignment(support_company, support_organization, support_group)`
  and `PersonAssignment(name, login, support_company,
  support_organization, support_group)`: frozen dataclasses with
  `describe()` for display and a class attribute `assignment_type`.
- `ProvisioningTaskDefinition`: the parsed row. Notable fields:
  `task_id`, `sequence`, `assignment_type` (None when blank or
  unresolved), the five routing/assignee fields, `tool_owner` and
  `responsible_agency` (informational only), `applicability`
  (`"always"`/`"selected"`/None), `enabled`, `unresolved_fields` (names
  of cells that held an explicit "TBD"-style marker), `source_sheet`,
  `source_row`. Properties `display_name`, `source_location`.

**Invariants.** `tool_owner` is never used for routing anywhere in the
codebase; a test (`test_owner_is_not_used_as_assignee`) enforces it.
Onboard and offboard rows are separate definitions.

---

## `app/models/plan.py`

**Purpose.** `ProvisioningPlan` and `PlannedTask`: what would be written
to Helix, with every reason it might not be allowed.

**Public surface.**

- `PlannedTask(sequence, definition, task_name, notes, assignment,
  issues)`: one task after placeholder rendering and routing
  resolution. `assignment_label` is `"Queue"`, `"Person"` or
  `"Unresolved"`.
- `ProvisioningPlan`: `request`, `lifecycle`, `tasks`, `warnings`,
  `errors`, the CRQ display strings (`change_description`,
  `change_manager`, `change_coordinator`, `change_support_group`),
  `matrix_source`, `plan_id` (random hex), `created_at`. Properties
  `is_valid` (no errors), `task_count`, `resources`,
  `named_assignee_count`, `queue_assignee_count`.
- `fingerprint()`: SHA-256 over a canonical JSON of the request fields,
  lifecycle, change description, each task's sequence / resource / name
  / notes / assignment description, and the error list.

**How the fingerprint is used.** `webapp.preview` stores
`fingerprint()` in the session with the submission token;
`webapp.execute` rebuilds the plan from the posted form and compares.
Anything that should invalidate a preview must be in the fingerprint
payload. `plan_id` and `created_at` are deliberately excluded (they
differ on every build).

**Tests.** `test_planner.py::test_fingerprint_changes_with_content`,
`test_deterministic_sequence` (same input, same fingerprint),
`test_webapp.py::test_execute_rejects_changed_request`,
`test_execute_rejects_changed_matrix`.

---

## `app/models/execution.py`

**Purpose.** The execution result as it is built during a run and as
it is stored.

**Public surface.**

- `TaskStatus`: `SUCCEEDED`, `FAILED`, `NOT_ATTEMPTED`.
- `ExecutionStatus`: `IN_PROGRESS` (no `finished_at`), `SUCCEEDED`,
  `PARTIAL` (CRQ exists, not every task succeeded), `CRQ_FAILED` (no CRQ
  number or no InstanceId).
- `TaskExecutionResult(sequence, resource_key, task_name, status,
  task_id, error, assignment, notes)`. `assignment` is the planned
  routing as display text and `notes` the planned task notes; both are
  copied from the plan when the run starts so a failed or not-attempted
  task can be created by hand from the record alone. Records written
  before these fields existed load with `None` / `""`.
- `ProvisioningExecutionResult`: `execution_id`, `plan_id`,
  `plan_fingerprint`, `user_full_name`, `lifecycle`, `crq_number`,
  `crq_instance_id`, `crq_error`, `execution_error`, `operator`,
  `tasks`, `started_at`, `finished_at`, `backend` (`"helix"`, `"fake"`).
  Properties `succeeded`, `failed`, `not_attempted`, `status`.
  `to_dict()` / `from_dict()` define the JSON record format.

**Invariants.** `status` is derived, never stored as truth (the dict
includes it for readers, but `from_dict` recomputes). A record read
back with `finished_at` missing is `IN_PROGRESS` regardless of age; the
UI calls it "did not finish".

**Changing it.** New fields must be optional in `from_dict` (use
`.get`) so old records still load. Never add a field that could hold a
credential.

**Tests.** `test_executor.py::test_result_round_trips_through_dict`,
`test_unfinished_result_reports_in_progress`.

---

## `app/helix/helix.py`

**Purpose.** The production-proven procedural transport to the Helix
AR REST API. Deliberately unchanged in formatting and behaviour since
validation.

**Public surface** (all take `base_url`, a JWT `token` where relevant,
and `verify_ssl`):

- `get_jwt_token(base_url, username, password, verify_ssl)`: POST
  `/api/jwt/login` (form-encoded). Returns the raw token text. Raises
  `RuntimeError` with status, URL and response on failure.
- `build_headers(token)`: `Authorization: AR-JWT <token>` plus JSON
  content/accept headers.
- `logout(base_url, token, verify_ssl)`: POST `/api/jwt/logout`.
- `create_change(base_url, token, change_payload, verify_ssl)`: POST
  `/api/arsys/v1/entry/CHG:ChangeInterface_Create` with
  `{"values": payload}`. Reads the `Location` header, then GETs that
  interface entry up to 10 times, one second apart, until
  `Infrastructure Change ID` (any capitalisation; see
  `_extract_change_number`) is populated. Returns the CRQ number. If no
  `Location` header, tries the response body. Raises `RuntimeError`
  including the payload on HTTP failure.
- `get_change(base_url, token, change_number, verify_ssl)`: GET
  `/api/arsys/v1/entry/CHG:Infrastructure Change?q='Infrastructure
  Change ID' = "CRQ..."&limit=1`, falling back to the `Id`
  capitalisation. Returns the entry dict (`{"values": {...}}`).
- `create_task(base_url, token, task_payload, verify_ssl)`: POST
  `/api/arsys/v1/entry/TMS:Task` with the payload *already wrapped* in
  `{"values": ...}`; follows `Location` to return the created record.
- `create_incident(...)`, `attach_file(...)`: retained from the original
  MiSOC integration; not used by this application. Kept because external
  scripts may import them.

**Timeouts.** 30 s for auth/reads, 60 s for creates, 120 s for
attachments. There are no retries on HTTP errors.

**Invariants.** Field-name capitalisation is treated as non-semantic for
the CRQ number only. The `CHG:ChangeInterface_Create` form is the only
proven way to create a CRQ with the Change Manager / Coordinator fields
this deployment needs; `/v2/change` style endpoints were tried and
rejected during validation.

**Tests.** `test_helix_transport.py` with mocked `requests`: Location
polling, "never populated" error, HTTP error, capitalisation fallback,
task wrapper and Location read.

**Changing it.** Only with a live validation run and a checklist entry.
Keep the error messages: the executor stores them verbatim in records
and operators rely on them for recovery.

---

## `app/helix/client.py`

**Purpose.** A three-method interface the executor talks to, with a
real implementation delegating to `helix.py` and an in-memory fake.

**Public surface.**

- `extract_instance_id(change_entry)`, `extract_task_id(task_record)`:
  case-insensitive lookups of `InstanceId` and `Task ID`/`TaskID` in a
  `{"values": ...}` dict.
- `HelixClient`: `create_change(payload) -> str`, `get_change(crq) ->
  dict`, `create_task(payload) -> dict`, `close()`, context-manager
  support. `name` identifies the backend in records.
- `RealHelixClient(base_url, username, password, verify_ssl,
  change_retrieval_attempts=6, change_retrieval_delay=2.0, sleep)`:
  signs in on construction (so a bad password fails before any plan is
  touched), holds the JWT, and `get_change` retries until the entry has
  an `InstanceId` (6 attempts, 2 s apart by default: assignment workflow
  populates it asynchronously). `close()` logs out and swallows logout
  errors so they never mask a result.
- `FakeHelixClient(fail_change, fail_get_change, omit_instance_id,
  fail_task_sequences, first_change_number, first_task_number)`:
  returns `CRQ000000000001`-style numbers, `FAKEINSTANCE...` instance
  ids, `TAS...` task ids, and mimics the normalisation Helix applies
  (`RootRequestMode` becomes `"Real"`, `Sequence` becomes an int,
  `Assignee Group ID` set for the MiSOC group). Records every call in
  `calls`, every change in `changes`, every task in `tasks`.

**Invariants.** `RealHelixClient` never changes an endpoint, form name
or payload; it is pure delegation plus the read-back retry. The fake's
shapes come from real responses captured in `tests/fixtures/`.

**Tests.** `test_helix_transport.py` (delegation, logout, empty
password), `test_executor.py` and `test_webapp.py` (the fake in every
failure configuration).

**Changing it.** If Helix's assignment workflow slows down, raise the
retry arguments in `webapp.default_client_factory`. If you add a method
to the interface, add it to the fake with a failure switch and a test.

---

## `app/services/provisioning.py`

**Purpose.** The fixed MiSOC values and the two payload builders proven
in production.

**Constants.** `DTMB_COMPANY`, `MISOC_SUPPORT_ORGANIZATION`
(`CIP`), `MISOC_SUPPORT_GROUP` (`MCS Security Operations`),
`MISOC_SUPPORT_GROUP_ID` (`SGP000000012217`), the API customer
(`ircma`, `Application Ircm`, `PPL000000228542`), the Change Manager
(`nevait`, `Thomas Nevai`, `PPL000000037734`), the Change Coordinator
(`belongan`, `Nathaniel Belonga`, `PPL000000055158`),
`CHANGE_FORM_NAME` (`CHG:Infrastructure Change`),
`MISOC_QUEUE_ASSIGNMENT`.

**Public surface.**

- `build_change_payload(user, submitter) -> dict`: the
  `CHG:ChangeInterface_Create` values. Customer and requester are the
  API account (the employee is the *subject*, in `Description` and
  `Detailed Description`, not the customer). `Description` is `MiSOC
  <request_type> - <full name>` truncated to 100 characters (a proven
  limit). Fixed classification: Impact `4-Minor/Localized`, Urgency
  `4-Low`, Risk Level 3, Status `Draft`, Change Type `Project`, Timing
  `Standard`. Change Manager via `Company3` / `Support Organization` /
  `Support Group Name` / `CAB Manager ( Change Co-ord )` /
  `CAB_Manager_Login`. Coordinator via `ASCPY` / `ASORG` / `ASGRP` /
  `ASCHG` / `ASLOGID`.
- `build_task_payload(parent_number, parent_instance_id,
  parent_form_name, task_name, notes, submitter, sequence,
  assignment=None, person_fields=None) -> {"values": {...}}`: the
  `TMS:Task` values. Links to the parent via `RootRequestID`,
  `RootRequestInstanceID`, `RootRequestName`, `RootRequestFormName`,
  `RootRequestMode "0"`. Routing from the assignment (`Support Company`,
  `Assignee Organization`, `Assignee Group`); `Location Company` is
  always DTMB. Status `Staged`, `Sequence` as a string. For a
  `PersonAssignment`, writes the name and login into the field names
  given by `PersonAssignmentFields`; raises
  `PersonAssignmentNotConfigured` if none were given.
- `PersonAssignmentFields(name_field, login_field)`.

**Invariants.** `tests/test_provisioning_payloads.py` asserts the exact
key set and values; a change there is a contract change.

---

## `config/settings.py`

**Purpose.** Environment to a `Settings` dataclass, with the
production safety checks.

**Public surface.**

- `Settings` fields: `app_env`, `secret_key` (repr-hidden),
  `matrix_path`, `helix_enabled`, `helix_base_url`, `helix_username`,
  `helix_password` (repr-hidden), `helix_verify_ssl`,
  `execution_store_dir`, `tms_assignee_name_field`,
  `tms_assignee_login_field`, `authorized_operators` (lower-cased
  frozenset), `operator_identity_header`, `trusted_proxy_ips`.
  Properties `person_assignment_supported`, `person_assignment_fields`,
  `is_production`, `mode_label`.
- `Settings.from_env(environ=None)`: parses; relative paths resolve
  against the repository root; raises `SettingsError` for an unsafe
  production configuration (no `SECRET_KEY`, `FLASK_DEBUG` set,
  `HELIX_VERIFY_SSL=false` with Helix enabled).
- `load_dotenv_if_present()`: loads `.env` without overriding real
  environment variables; a no-op if python-dotenv is absent.

**Invariants.** Secrets are never in `repr`. The module imports
`PersonAssignmentFields` from the services layer and nothing else from
`app`, to avoid import cycles.

**Tests.** `test_cli_and_settings.py` (defaults, parsing, trusted
proxies, production refusals).

---

## `app/services/matrix_loader.py`

**Purpose.** Workbook to `MatrixData`. Parses only; decides nothing.

**Public surface.**

- `load_matrix(path, task_sheet=None) -> MatrixData`,
  `load_task_definitions(path, task_sheet=None)`.
- `MatrixLoader(path, task_sheet).load()`.
- `MatrixData`: `source`, `definitions`, `review_items`, `tools`,
  `issues` (`LoadIssue` list), `warnings`, `has_review_sheet`;
  `for_lifecycle(lifecycle)`, `general_review_items` (items not tied to
  a task), `resource_choices(lifecycle)`.
- `LoadIssue(sheet, row, message, resource_key, lifecycle,
  lifecycle_unknown)`: a rejected row with its location.
- `ReviewItem`: `applies_to_definition(definition)` matches by
  `task_id` (case-insensitive) or by `resource_key` (+ optional
  lifecycle); `targets_task`, `target_label`, `describe()`.
- `ToolInfo`.
- Exceptions: `MatrixLoadError` > `MatrixNotFoundError`,
  `MatrixSchemaError`.
- Helpers used elsewhere: `normalize_header`, `normalize_resource_key`,
  `is_unresolved_marker`.

**How it works.**

1. Opens the workbook read-only with `data_only=True` (formula results,
   not formulas).
2. Finds the task sheet by name (`Lifecycle`, `Lifecycle Matrix`,
   `Tasks`, `Matrix`, case-insensitive), the Review sheet, the tools
   sheet (`Tool Owners`, `Tools`, `MiSOC Tools`).
3. Header detection: among the first 10 non-empty rows, the one naming
   the most known columns is the header, so title rows above it are
   skipped.
4. Maps canonical columns to indices via `TASK_COLUMNS` aliases;
   `REQUIRED_TASK_COLUMNS` missing raises `MatrixSchemaError`.
5. Each row: blank cells stay `None`; cells matching
   `UNRESOLVED_MARKERS` (`tbd`, `tbc`, `unresolved`, `unknown`,
   `review`, `needs review`, `?`, `??`, `???`, `pending`,
   `unconfirmed`) become `None` and are listed in `unresolved_fields`.
   Invalid `lifecycle`, `sequence`, `enabled`, `applicability`, a
   missing key or task text, or a duplicate `task_id` rejects the row
   into `issues`.
6. Review rows with a closed status (`resolved`, `closed`, `done`) are
   skipped; a `task_id` that matches no task rejects the row (a typo
   would otherwise silently unblock a task).
7. Tools sheet problems are warnings, never errors.

**Invariants.** Output order is workbook order. Nothing is inferred or
defaulted. Every rejection carries sheet and row.

**Tests.** `test_matrix_loader.py`.

---

## `app/services/planner.py`

**Purpose.** Every business decision: which rows apply, how each task
is routed, creation order, and whether the plan may execute.

**Public surface.**

- `validate_request(request) -> List[str]`: required fields,
  `FIELD_LIMITS` lengths, control characters, username without spaces,
  email shape, recognised lifecycle.
- `ProvisioningPlanner(matrix, person_assignment_supported=False).plan(request) -> ProvisioningPlan`.
- `FIELD_LIMITS`, `FIELD_LABELS`, `TEMPLATE_FIELDS`.

**How `plan()` works.**

1. Builds the plan shell with the fixed CRQ display strings and the
   matrix source.
2. Adds request validation errors, matrix warnings, and one warning per
   general review item.
3. If the lifecycle is unknown, returns (invalid, no tasks).
4. Sets `change_description` from the real payload builder, so the
   preview shows exactly what the CRQ will say.
5. `_apply_load_issues`: a rejected row is an error for its own
   lifecycle (or every lifecycle when unknown), a warning otherwise.
6. `_select`: enabled rows for the lifecycle. No requested resources:
   all of them. Requested resources: those keys plus `applicability ==
   "always"` rows; an unresolved applicability on an unrequested row is
   an error; an unknown or fully disabled key is an error.
7. `_check_duplicates`: same resource and (whitespace-normalised,
   case-insensitive) task text twice is an error.
8. Orders by `sequence` (rows without one go last, in workbook order)
   and renumbers 1..N; warns about unsequenced rows.
9. `_plan_task` for each: unresolved fields become issues;
   `_resolve_assignment` builds a `QueueAssignment` or
   `PersonAssignment` or records why it cannot (blank assignment type,
   missing routing, missing assignee, person assignment while
   `person_assignment_supported` is false); placeholders in task text
   and notes are rendered with `_render` (plain `{name}` only; format
   specs, conversions, attribute access and unknown names are issues);
   `_compose_notes` prepends workbook notes to a standard block (user,
   username, email, manager, resource, task id, informational owner,
   reference, request notes). Every issue is also appended to
   `plan.errors` with the task's display name and source location.
10. If nothing was selected but enabled rows exist, that is an error.

**Invariants.** Deterministic: same workbook and request give the same
tasks in the same order with the same fingerprint. No default routing.
Issues are reported once (an unresolved field is not also reported as
missing).

**Tests.** `test_planner.py`, plus `test_reference_conversion.py` for
the real workbook.

---

## `app/services/executor.py`

**Purpose.** Run a valid plan against a `HelixClient`, surviving
partial failure.

**Public surface.**

- `ProvisioningExecutor(client, person_fields=None,
  submitter=API_CUSTOMER_LOGIN_ID)`.
- `.execute(plan, execution_id=None, on_progress=None, operator=None)
  -> ProvisioningExecutionResult`.
- Exceptions: `PlanNotExecutableError` (invalid or empty plan),
  `DuplicateExecutionError` (same `plan_id` twice on one executor).

**Order of operations.**

1. Refuse invalid, empty or already-executed plans.
2. Build the result with one `NOT_ATTEMPTED` entry per task.
3. Checkpoint (call `on_progress(result)`) **before any Helix call**.
4. `create_change(payload)`. On exception: `crq_error`, stop.
5. Checkpoint **immediately** with the CRQ number.
6. `get_change(crq)`; `extract_instance_id`. On exception or missing id:
   `crq_error`, stop (no tasks).
7. Checkpoint.
8. For each task in order: build the payload (a
   `PersonAssignmentNotConfigured` here fails that task), `create_task`,
   require a `Task ID` in the response, require `RootRequestID` to
   equal the CRQ. Success: mark, checkpoint. Any failure: mark the task
   failed with the error text, checkpoint, **return** (later tasks stay
   `NOT_ATTEMPTED`).
9. Any exception outside the guarded calls (for example a checkpoint
   raising because the disk is full) is recorded in `execution_error`
   and the run stops.
10. `finished_at` is always set in `finally`; a `provisioning_completed`
    event is logged with counts.

**Invariants.** Exactly one `create_change` per execution. No retries.
No rollback. Task payloads come only from `provisioning.build_task_payload`.
A checkpoint failure before the first write prevents any write.

**Tests.** `test_executor.py` covers every branch above, including the
checkpoint sequence.

---

## `app/services/execution_store.py`

**Purpose.** Durable JSON records and the one-time submission token.

**Public surface.** `ExecutionStore(directory)`:

- `claim(token, execution_id) -> Optional[str]`: creates
  `tokens/<token>` with `O_EXCL`; returns `None` on success or the
  execution id that already holds the token.
- `get_execution_for_token(token)`, `release(token)`.
- `save(result)`: writes `<id>.json.tmp` then renames (atomic on POSIX).
- `get(execution_id)`: `None` for a malformed id or a missing file.
- `list_recent(limit=50)`: newest files by mtime, parsed, sorted by
  `started_at` descending; unreadable files are logged
  (`execution_record_unreadable`) and skipped.
- `is_valid_id(value)`: 32 lower-case hex characters.

**Invariants.** Ids and tokens are validated before touching the
filesystem, so a request cannot address a path outside the directory.
Claims are process-safe (multiple Gunicorn workers).

**Tests.** `test_execution_store.py`, and the webapp tests for
double-submit, crash recovery and history.

---

## `app/services/reporting.py`

**Purpose.** Plain-text rendering: `format_plan(plan)` for the CLI, and
`format_execution(result)` for the CLI, the result page's copyable
summary, and the "could not be recorded" error page.

**Invariants.** Pure functions; no I/O. Whenever anything failed or
was not attempted, the execution text ends with a "Do NOT re-run" line
followed by *Tasks to complete by hand*: each failed or not-attempted
task with its routing and full notes.

---

## `app/cli/plan.py`

See `SCRIPTS_REFERENCE.md`.

---

## `app/webapp.py`

**Purpose.** The web application. `create_app(settings=None,
client_factory=None)` builds a Flask app; everything else is nested so
tests can inject settings and a fake client.

**Constants.** `PRODUCTION_CONFIRMATION_PHRASE = "CREATE-PROD"`,
`MAX_REQUEST_BYTES = 65536`, `MAX_PENDING_PREVIEWS = 8`,
`HISTORY_PAGE_SIZE = 100`, `REQUEST_FIELDS`, `STATUS_META` (label, tone,
headline per execution status), `HTTP_MESSAGES`.

**Module-level helpers.**

- `default_client_factory()`: one `FakeHelixClient` per process in
  offline mode (so simulated numbers keep counting), a fresh
  `RealHelixClient` per execution in live mode.
- `MatrixCache(path).get()`: reloads the workbook when its mtime
  changes; raises `MatrixLoadError` when no path is configured.
- `_request_from_form(form)`: builds `UserRequest`; `scope=all` clears
  any ticked resources.
- `_form_errors(form, request)`: `validate_request` plus the
  "selected scope needs a resource" rule.
- `_lifecycle_name`, `_format_timestamp`: Jinja filters
  `lifecycle_name`, `timestamp`.

**Request guards (inside `create_app`).**

- Config: `SECRET_KEY`, `MAX_CONTENT_LENGTH`, cookie `HttpOnly` /
  `SameSite=Lax` / `Secure` in production / name
  `misoc_provisioning`; `DEBUG` and `TESTING` forced off in production.
- `refuse_debug_in_production` (before_request): 500 if `app.debug` in
  production.
- `check_csrf` (before_request): every POST must carry `csrf` equal
  (constant-time) to the session's token.
- `security_headers` (after_request): CSP `default-src 'self'; img-src
  'self' data:; frame-ancestors 'none'; form-action 'self'; base-uri
  'self'`, `X-Content-Type-Options`, `X-Frame-Options: DENY`,
  `Referrer-Policy: same-origin`, `Cache-Control: no-store` on
  non-static responses.
- `current_operator()`: `REMOTE_USER` first; otherwise the identity
  header, only if `trusted_proxy_ips` is empty or contains
  `request.remote_addr`.
- `live_execution_denial()`: `None` in offline mode; otherwise the
  reason (no operators configured, no identity, not authorized).
- `inject_globals` (context processor): ensures the CSRF token exists
  in the session on every rendered page and exposes `csrf_token`,
  `helix_enabled`, `app_env`, `operator`, `confirmation_phrase`,
  `field_limits`, `status_meta`.
- Error handlers: `HTTPException` renders `error.html` with a friendly
  message (`HTTP_MESSAGES`; a 400's own description is kept because
  the app sets it); any other exception is logged with traceback and
  rendered as a generic 500.
- Session preview binding: `remember_preview(token, fingerprint)` keeps
  the last 8 `[token, fingerprint]` pairs in `session["previews"]`;
  `recall_preview`, `forget_preview`.

**Routes.**

| Route | Method | Behaviour |
|---|---|---|
| `/healthz` | GET | `{"status": "ok", "mode": ...}`. No auth. |
| `/` | GET | Home: mode, matrix counts and health, 5 recent records, live denial notice. |
| `/provision` | GET, POST | The form. POST re-renders it prefilled (used by "Edit request"); CSRF applies. |
| `/preview` | POST | Form errors re-render the form with 400. Otherwise plan, log `plan_created` (and `validation_failed`), mint a submission token, remember the fingerprint if valid, render the preview. |
| `/execute` | POST | In order: live denial (403) → matrix (503) → token already used (redirect to result) → rebuild plan, invalid (400) → session fingerprint missing (409 "expired") or mismatch (409 "changed") → confirmation (400) → claim token (redirect if lost the race) → log `execution_started` → client factory (502 on failure, token released) → forget preview → execute with `on_progress=store.save` → close real client → final save (500 with summary if it fails) → redirect to result. |
| `/result/<id>` | GET | Renders the record; 404 page if the id is malformed or unknown. |
| `/history` | GET | Newest 100 records. |

**Tests.** `test_webapp.py` exercises each route and guard with the
fake client; `make_app` there is the pattern for new tests.

**Changing it.** Keep the `/execute` order; each step's position is a
security property (for example the token lookup must precede plan
validation so a crashed run's record is found even if the workbook
changed since). Any new POST route is CSRF-protected automatically.

---

## Templates (`app/templates/`)

| File | Role |
|---|---|
| `base.html` | Skeleton: skip link, top bar (brand, nav with `aria-current`, operator, mode badge), mode strip, `<main>`, footer, `app.js`. Body class `mode-live` / `mode-offline`. |
| `_steps.html` | `steps(current)` macro: the 3-step indicator. |
| `index.html` | Home. |
| `provision.html` | The form. Uses `field_limits` for `maxlength`; errors list has `role="alert"` and `tabindex="-1"` so the script can focus it. |
| `preview.html` | The plan, warnings, errors, and the confirmation form. The `hidden_request()` macro re-posts every request field plus tools; it is used by the execute form and both "Edit request" forms. |
| `result.html` | Outcome hero, identifiers, next steps, errors, task table, plain-text summary. |
| `history.html` | Record table. |
| `error.html` | Title, message, optional `details` in a `<details>`. |

Autoescaping is on for all `.html`; no template uses `|safe`.

---

## Static assets (`app/static/`)

- `style.css`: design tokens in `:root` (colours, radii, shadow, focus
  ring, container width), then base, header/mode, layout, cards, steps,
  notices/badges, forms, buttons, tables/lists, utilities, responsive
  (`max-width: 720px`), reduced-motion and print rules. Choice cards use
  `:has()` for the selected state; browsers without it still work, just
  without the highlight.
- `app.js`: (1) filters the resource list by lifecycle, shows it only
  for the "selected" scope, and maintains the count; (2) disables the
  production button until the phrase matches; (3) disables
  `[data-submit-once]` buttons after submit; (4) focuses the error box.
  Every rule is re-enforced server-side.
