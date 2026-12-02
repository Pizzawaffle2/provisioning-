# MiSOC Provisioning

Internal web application that turns one MiSOC onboarding or offboarding
request into a BMC Helix Change Request (CRQ) with one child task (TAS)
per applicable system. Task content and routing come from the normalized
MiSOC lifecycle workbook, never from Python constants.

An operator enters the employee's details, reviews exactly what will be
created, confirms, and receives the CRQ and TAS identifiers. Every
execution is recorded and listed under History.

## Documentation

This file is the overview and quick start. The full handbook is in
[`docs/`](docs/README.md): an operator guide, an administrator guide,
a runbook, a developer guide, a module-by-module engineering reference,
a reference for every script, every configuration variable and every
troubleshooting command, and a generated code index. The same content
is packaged as an importable BookStack book under `docs/bookstack/`.

## Contents

- [How it works](#how-it-works)
- [Architecture](#architecture)
- [Local development](#local-development)
- [Configuration](#configuration)
- [Offline mode and live mode](#offline-mode-and-live-mode)
- [The lifecycle matrix](#the-lifecycle-matrix)
- [Execution and execution records](#execution-and-execution-records)
- [Security model](#security-model)
- [Production deployment](#production-deployment)
- [Testing](#testing)
- [Troubleshooting](#troubleshooting)
- [Diagnostic tools](#diagnostic-tools)

## How it works

```
Operator request (web form or CLI)
  -> MatrixLoader         workbook -> task definitions, review items
  -> ProvisioningPlanner  select rows, resolve routing, validate, order
  -> ProvisioningPlan     previewed on screen (nothing written yet)
  -> ProvisioningExecutor create CRQ -> read InstanceId -> create TAS 1..N
  -> Execution record     JSON on disk, shown on the result and History pages
```

The operator journey in the web UI:

1. **Request details** (`/provision`): choose onboarding or offboarding,
   enter name, username, email and manager, choose all applicable tasks
   or specific resources, add optional notes. Input problems are shown
   on the form itself.
2. **Review and confirm** (`/preview`): the full plan: the CRQ summary
   and routing, every task in creation order with its queue or person
   assignment, warnings, and any blocking errors. A blocked plan has no
   execute button. A valid plan ends with the confirmation panel:
   a checkbox in offline mode, or the Helix password (if not configured)
   plus the phrase `CREATE-PROD` in live mode.
3. **Result** (`/result/<id>`): completed, partially completed, failed, or
   did not finish, with the CRQ, every TAS created, what failed, what
   was not attempted, what to do next, and a plain-text summary.
4. **History** (`/history`): every execution with its identifiers.

## Architecture

Flask, server-rendered Jinja templates, one stylesheet, one small
progressive-enhancement script. No database, queue, or frontend build.
State lives in the workbook (task definitions), JSON files (execution
records) and the operator's signed session cookie (CSRF token and
pending previews).

```
app/
  webapp.py                  Flask routes, CSRF, security headers, authorization
  templates/                 base, index, provision, preview, result, history, error
  static/style.css, app.js   design tokens and components; optional JS
  models/
    user_request.py          UserRequest (the operator's input)
    provisioning_task.py     task definitions and queue/person assignments
    plan.py                  ProvisioningPlan / PlannedTask + fingerprint
    execution.py             execution results (partial-failure aware)
  services/
    matrix_loader.py         workbook parsing (docs/MATRIX_SCHEMA.md)
    planner.py               business rules, validation, task order
    provisioning.py          production-proven CRQ/TAS payload builders
    executor.py              runs a validated plan against a HelixClient
    execution_store.py       JSON records, submission tokens, history
    reporting.py             plain-text plan and result rendering
  helix/
    helix.py                 proven procedural Helix REST transport (unchanged)
    client.py                HelixClient interface, RealHelixClient, FakeHelixClient
  cli/plan.py                dry-run CLI
  cli/console.py             interactive terminal console (misoc.py)
  logging_utils.py           event logging with secret redaction
config/
  settings.py                environment settings and production safety checks
  misoc_lifecycle_matrix.xlsx  the canonical lifecycle matrix (edit this)
  reference/                 original workbook, kept for provenance only
scripts/
  diagnostics/               live discovery/validation scripts (README inside)
  convert_reference_matrix.py  reference -> canonical conversion (provenance)
  make_sample_matrix.py      synthetic workbook for local development
tests/                       offline test suite (no network)
docs/MATRIX_SCHEMA.md        workbook format
docs/LIVE_TEST_CHECKLIST.md  what still needs live validation
wsgi.py                      Gunicorn / Flask entry point
Containerfile                application image (see deploy/podman/)
deploy/podman/               compose file + Entra ID sign-in via oauth2-proxy
```

Rules the code enforces, which must not be relaxed:

- Proven Helix field names are not changed. The CRQ is created through
  `CHG:ChangeInterface_Create`; `CAB Manager ( Change Co-ord )` keeps its
  inner spaces; the fixed Change Manager, Change Coordinator, customer
  and support-group values live in `app/services/provisioning.py`.
- The workbook is the only source of task content and routing. Blank or
  unresolved routing is a validation error, never a default.
- Tool owner is informational and never used as the assignee.
- Onboard and offboard rows are independent.
- Execution is deterministic: CRQ first, then tasks in plan order; a
  failure stops the run; nothing is retried or rolled back.
- Passwords and JWTs are never stored, logged, or written to records.

## Local development

Python 3.9 or newer.

```
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # defaults are safe: offline mode
pytest
flask --app wsgi run --debug    # http://127.0.0.1:5000
```

The default `.env` points at the real matrix in offline mode, so the UI
exercises real task definitions without touching Helix. For made-up
data, generate a clearly labelled synthetic workbook and point
`MATRIX_PATH` at it:

```
python -m scripts.make_sample_matrix var/sample_matrix.xlsx
```

### Interactive terminal console

This fork's primary interface is the interactive console: the full
flow — inline prompts, plan preview, confirmation, execution, history
— in the terminal, with the same gates as the web app. It is the
interim interface until the Demisto/XSOAR integration exists for
automated runs. See [`docs/CLI_CONSOLE.md`](docs/CLI_CONSOLE.md).

```
python misoc.py
```

### Dry run from the command line

```
python -m app.cli.plan --matrix config/misoc_lifecycle_matrix.xlsx \
    --lifecycle onboard --first Jane --last Doe --username doej \
    --email doej@michigan.gov --manager "John Smith" \
    [--tools adm_account,phone] [--notes "..."] [--execute-fake]
```

Prints the plan and its validation result. Exit status 0 when valid, 1
when validation fails, 2 when the matrix cannot be loaded.
`--execute-fake` also runs the plan through the simulator. The CLI never
contacts Helix.

## Configuration

All configuration is environment variables (a `.env` file is loaded for
local development only). See `.env.example` for the full annotated list.

| Variable | Default | Meaning |
|---|---|---|
| `APP_ENV` | `development` | `production` enables the production safety checks below. |
| `SECRET_KEY` | dev value | Signs the session cookie. Required in production. |
| `MATRIX_PATH` | unset | Path to the lifecycle workbook. Reloaded when the file changes. |
| `HELIX_ENABLED` | `false` | `true` = live mode (real Helix writes). |
| `HELIX_BASE_URL` | production Helix | REST base URL. |
| `HELIX_USERNAME` | `ircma` | API account. |
| `HELIX_PASSWORD` | unset | Optional. If unset, the confirmation step asks for it. |
| `HELIX_VERIFY_SSL` | `true` | TLS verification. Cannot be `false` in production live mode. |
| `TMS_ASSIGNEE_NAME_FIELD` / `TMS_ASSIGNEE_LOGIN_FIELD` | unset | TMS:Task person-assignee fields (`Assignee` / `Assigned To`). Unset blocks person-assigned tasks. |
| `AUTHORIZED_OPERATORS` | empty | Logins allowed to execute in live mode. Empty = no live execution. |
| `OPERATOR_IDENTITY_HEADER` | `X-Remote-User` | Header the SSO proxy sets with the operator login. |
| `TRUSTED_PROXY_IPS` | empty | If set, the header is honoured only from these addresses. |
| `EXECUTION_STORE_DIR` | `var/executions` | Where execution records are written. |

Production refuses to start when `SECRET_KEY` is missing, when
`FLASK_DEBUG` is set, or when Helix is enabled with TLS verification off.
If debug mode is switched on at runtime anyway, every request is refused
with a 500 and a `debug_mode_refused` log event.

## Offline mode and live mode

The mode is global and unmistakable in the UI: the header badge, a
banner under it, the confirmation panel, and the result page all state
it. `/healthz` returns `{"status": "ok", "mode": "offline"|"live"}`.

**Offline mode** (`HELIX_ENABLED=false`, the default). Executions run
against `FakeHelixClient`, an in-memory stand-in that returns the shapes
Helix returned during production validation, with placeholder
identifiers (`CRQ000000000001`, `TAS000000000001`, ...). Everything else
is real: the workbook, the planner, validation, the fingerprint check,
the submission token, and the execution record (marked "Simulated" in
History). Use it for training, demonstrations and testing matrix
changes. No operator identity is required.

**Live mode** (`HELIX_ENABLED=true`). Executions sign in to Helix with
the API account, create the CRQ and tasks, and sign out. Live execution
additionally requires:

- an identified operator (`REMOTE_USER` or the identity header set by
  the SSO proxy) whose login is in `AUTHORIZED_OPERATORS`;
- the phrase `CREATE-PROD` typed on the confirmation panel;
- the API password, from `HELIX_PASSWORD` or typed on the panel.

Previewing is open to anyone who can reach the application; executing
is not.

## The lifecycle matrix

`config/misoc_lifecycle_matrix.xlsx` is the canonical, human-maintained
matrix. Its format is documented in `docs/MATRIX_SCHEMA.md`. In short:

- The **Lifecycle** sheet has one row per task per lifecycle: resource
  key and display name, task text (placeholders such as `{full_name}`
  and `{username}` are filled in per request), creation sequence,
  assignment type (`Queue` or `Person`), the TAS routing (support
  company / organization / group, plus assignee name and login for
  person rows), applicability (`Always` or `Selected`) and an enabled
  flag.
- The **Review** sheet holds open questions. An open item naming a task
  or resource blocks those tasks; an item about a tool or the workbook is
  a warning on every plan. Close an item by setting its status to
  `Resolved`.
- The **Tool Owners** sheet is informational.

Cells containing `TBD`, `Unresolved`, `?` and similar markers are
treated as explicitly undecided and block the tasks that depend on them.
Malformed rows are rejected with their sheet and row number, shown on
the Home page, and block the lifecycle they belong to.

The application reloads the workbook whenever the file's modification
time changes; no restart is needed. A plan previewed against the old
workbook cannot be executed after the file changes (fingerprint check).

`config/reference/` holds the workbook the canonical matrix was
converted from, and `scripts/convert_reference_matrix.py` is the
conversion that produced it. Both are kept for provenance; rerunning the
conversion overwrites the canonical matrix and any edits made to it.

## Execution and execution records

Before writing anything, `/execute` rebuilds the plan from the posted
request and checks, in order: live-mode authorization, the submission
token (a token already used returns the existing result), plan validity,
the fingerprint recorded in the operator's session when the preview was
shown, and the confirmation. Only then is the token claimed and the
executor started.

During execution:

1. The record is written before the first Helix call.
2. The CRQ is created. Its number is written to the record immediately,
   before its `InstanceId` is read back.
3. Tasks are created in plan order. The record is updated after each
   one.
4. If a task fails, the run stops. The failed task's Helix error is
   recorded; later tasks are marked *not attempted*. Nothing is retried
   and nothing is rolled back: the CRQ and the tasks already created
   remain in Helix and their identifiers are on the result page, in
   History, and in the record file.

Records are JSON files named `<execution_id>.json` in
`EXECUTION_STORE_DIR` (the submission tokens live in a `tokens/`
subdirectory). They contain the request subject, lifecycle, operator,
backend (`helix` or `fake`), timestamps, CRQ number and InstanceId, and
each task's status, TAS id and error. They never contain the password or
the JWT. A record with no finish time shows as *Did not finish*: the
process stopped mid-run, and the identifiers it lists were created.

Submitting the same confirmation twice (a double click, a browser retry,
a resubmitted form) returns the existing result rather than creating a
second CRQ, because the submission token is claimed atomically on disk
before the first Helix call.

## Security model

- **Authentication is delegated** to the organization's SSO / reverse
  proxy. The application reads the operator identity from `REMOTE_USER`
  (set by the WSGI server, never by the client) or from the configured
  header. If the header is used, the proxy must strip any copy the
  client sends, or `TRUSTED_PROXY_IPS` must list the proxy so the header
  is ignored from anywhere else.
- **Authorization** for live execution is the `AUTHORIZED_OPERATORS`
  allow-list, checked on the preview (to hide the execute panel) and
  again on execute (403). The confirmation phrase is a confirmation,
  not a credential.
- **CSRF**: every POST carries a per-session token compared in constant
  time. The session cookie is `HttpOnly`, `SameSite=Lax` and, in
  production, `Secure`.
- **Preview binding**: the fingerprint of a previewed plan is stored in
  the operator's session, keyed by the submission token. Execute only
  runs a plan whose rebuilt fingerprint matches, from the same session.
- **Headers**: `Content-Security-Policy: default-src 'self'` (no inline
  script or style), `X-Frame-Options: DENY`, `X-Content-Type-Options:
  nosniff`, `Referrer-Policy: same-origin`, and `Cache-Control:
  no-store` on every page.
- **Input** is validated server-side (required fields, length limits,
  control characters, email shape, username without spaces, resource
  keys known to the matrix); request bodies are limited to 64 KB. The
  workbook path and record directory come only from configuration;
  record identifiers are validated against a strict pattern.
- **Secrets**: the Helix password is used for one sign-in and dropped.
  `log_event` redacts any field named password, token, jwt,
  authorization or secret. `.env` and `var/` are git-ignored.
- **Errors**: HTTP errors render a plain page; unexpected exceptions are
  logged with their traceback and shown as a generic 500 with no
  details. Helix errors that the operator needs for troubleshooting
  (status, response text, the payload sent) are shown under "Technical
  details" on the result page and stored in the record; they contain
  employee details but never credentials.

## Production deployment

Three supported shapes:

- **Workstation launcher, no server:** `python launch.py` runs the
  application for one sitting on the operator's machine and shuts
  itself down. See `docs/LOCAL_LAUNCHER.md`.

- **Containers with Microsoft Entra ID sign-in:** `deploy/podman/`
  (Containerfile, compose file, oauth2-proxy as the authentication
  edge, and a guide to registering the Entra Enterprise App). See
  `deploy/podman/README.md`.
- **Gunicorn under systemd behind your own SSO reverse proxy**, below.

Components: Gunicorn running `wsgi:app`, the organization's HTTPS
reverse proxy with SSO in front of it, the workbook on disk, and a
persistent directory for records. Nothing else.

```
APP_ENV=production
SECRET_KEY=<random>
MATRIX_PATH=/srv/misoc-provisioning/config/misoc_lifecycle_matrix.xlsx
EXECUTION_STORE_DIR=/var/lib/misoc-provisioning/executions
HELIX_ENABLED=true
HELIX_PASSWORD=<from the secret store, or omit to prompt>
TMS_ASSIGNEE_NAME_FIELD=Assignee
TMS_ASSIGNEE_LOGIN_FIELD="Assigned To"
AUTHORIZED_OPERATORS=login1,login2
TRUSTED_PROXY_IPS=<proxy address>

gunicorn --bind 127.0.0.1:8000 --workers 2 --threads 4 --timeout 300 wsgi:app
```

Notes:

- A live execution holds a worker for the whole run (CRQ creation,
  InstanceId read-back with retries, then one call per task), so keep a
  generous `--timeout` and more than one worker.
- All workers must share `EXECUTION_STORE_DIR`; the double-submission
  guard relies on it.
- The reverse proxy must terminate TLS, authenticate the user, set the
  identity header (or `REMOTE_USER`), and strip client copies of that
  header. Expose only the proxy; bind Gunicorn to localhost.
- `/healthz` is unauthenticated and returns the mode; use it for the
  load balancer check.
- Logs go to stdout in `event=<name> key=value` form. Useful events:
  `plan_created`, `validation_failed`, `execution_started`,
  `crq_created`, `task_created`, `task_failed`, `crq_failed`,
  `provisioning_completed`, `execution_denied`, `helix_login_failed`,
  `matrix_unavailable`, `execution_record_failed`.

## Testing

```
pytest
```

The suite is offline (no network) and uses synthetic workbooks built in
`tests/conftest.py`. It covers workbook parsing and malformed input,
onboarding and offboarding planning, queue and person assignment,
validation failures and missing routing, fingerprint changes, the proven
CRQ and TAS payload contracts, the Helix transport with mocked HTTP,
successful and partially failed executions, record persistence and
crash recovery, the submission-token guard, operator authorization,
CSRF, security headers, production safety checks, the CLI, the
diagnostics helpers, the reference-matrix conversion, and that the
committed matrix loads cleanly.

## Troubleshooting

**The Home page says the matrix is unavailable.** `MATRIX_PATH` is
unset, points at a missing file, or the workbook has no Lifecycle sheet
or is missing a required column. The message names the problem; fix the
file and reload the page.

**The preview is blocked.** Each error says whether it is a request
problem (fix on the form) or a matrix problem, with the sheet and row.
Common matrix causes: a `TBD` support group, an open Review item naming
the task, a person row without a login, a person-assigned task while
`TMS_ASSIGNEE_*` are unset, or a duplicate task. Fix the workbook; the
next preview picks up the change.

**"Preview expired" or "Plan changed since preview" on execute.** The
session was lost, the preview was already used, or the workbook changed
between preview and execute. Preview again.

**"Could not sign in to Helix".** Nothing was created. The technical
details show the HTTP status from the login endpoint. Check the API
password and that the server can reach `HELIX_BASE_URL`.

**Result shows "Failed" with no CRQ.** Helix rejected the CRQ payload;
the technical details include the AR error text and the payload sent.
Nothing exists in Helix; fix the cause and run again.

**Result shows "Failed" with a CRQ number.** The CRQ exists but its
InstanceId could not be read back, so no tasks were created. Open the
CRQ in Helix and add the tasks there, or raise the read-back timing with
the Helix team; do not simply rerun (it would create a second CRQ).

**Result shows "Partially completed".** The CRQ and the listed tasks
exist. The failed task's AR error is on the page. Create the failed and
not-attempted tasks by hand against that CRQ. Do not rerun the request.

**Result shows "Did not finish".** The process stopped mid-run (worker
restart, timeout). The record lists what was created before it stopped.
Check the CRQ in Helix before doing anything else.

**Operator sees "not authorized" or "requires an identified operator".**
Check that the proxy sets `REMOTE_USER` or the header named by
`OPERATOR_IDENTITY_HEADER`, that the address is in `TRUSTED_PROXY_IPS`
if that is set, and that the login (case-insensitive) is in
`AUTHORIZED_OPERATORS`.

**A support group is rejected by Helix.** Run
`python -m scripts.diagnostics.inspect_support_groups` to check every
routing in the matrix against `CTM:Support Group` without creating
anything.

## Diagnostic tools

`scripts/diagnostics/README.md` lists each script, whether it is
read-only, and when to use it. The two that are part of routine
operation are `inspect_support_groups` (after any routing change) and
`inspect_tms_task_fields` (to re-confirm the person-assignee fields).
`docs/LIVE_TEST_CHECKLIST.md` tracks which live behaviours have been
validated and records the identifiers used.
