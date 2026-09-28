# MiSOC Provisioning

Internal tool that turns one MiSOC onboarding or offboarding request into
a BMC Helix Change Request (CRQ) with one child TMS:Task (TAS) per
applicable lifecycle task. Task content and routing come from the
normalized MiSOC lifecycle workbook, not from Python constants.

```
UserRequest
  -> MatrixLoader        (workbook -> ProvisioningTaskDefinition[])
  -> ProvisioningPlanner (selection, routing, validation, order)
  -> ProvisioningPlan    (dry run: CLI and web preview)
  -> ProvisioningExecutor(HelixClient)
       create CRQ -> read InstanceId -> create TAS 1..N
  -> ProvisioningExecutionResult
```

## Status

| Area | State |
|---|---|
| Helix auth, CRQ create, Change Manager/Coordinator routing, single TAS create | Proven in production (see `scripts/diagnostics/`) |
| Matrix loader, planner, dry run, executor, Flask UI | Built and unit tested offline with a fake Helix client |
| Lifecycle matrix | `config/misoc_lifecycle_matrix.xlsx` (canonical, converted from the reference workbook in `config/reference/`). Format: `docs/MATRIX_SCHEMA.md` |
| Person-assigned TAS, non-MCS groups, multi-task CRQ | Needs live validation, see `docs/LIVE_TEST_CHECKLIST.md` |

## Layout

```
app/
  helix/helix.py            proven procedural Helix transport (unchanged)
  helix/client.py           HelixClient interface, RealHelixClient, FakeHelixClient
  models/models.py          UserRequest
  models/provisioning_task.py  lifecycle task definitions and assignments
  models/plan.py            ProvisioningPlan / PlannedTask
  models/execution.py       execution results (partial-failure aware)
  services/provisioning.py  proven CRQ/TAS payload builders and fixed MiSOC values
  services/matrix_loader.py workbook parsing
  services/planner.py       business rules and validation
  services/executor.py      runs a validated plan
  services/reporting.py     text rendering of plans/results
  services/execution_store.py  JSON execution records + double-submit guard
  cli/plan.py               dry-run CLI
  webapp.py, templates/, static/  Flask UI
config/settings.py          environment settings
config/misoc_lifecycle_matrix.xlsx  canonical lifecycle matrix (edit this)
config/reference/           original workbook, kept for provenance
scripts/diagnostics/        live discovery/validation scripts (need Helix)
scripts/convert_reference_matrix.py  one-time reference -> canonical conversion
scripts/make_sample_matrix.py  synthetic workbook for local development
tests/                      offline test suite (no network)
wsgi.py                     Gunicorn entry point
```

## Setup

Python 3.9.

```
python3.9 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env      # then edit
pytest
```

## Dry run

```
python -m app.cli.plan --matrix config/misoc_lifecycle_matrix.xlsx \
    --lifecycle onboard --first Jane --last Doe --username doej \
    --email doej@michigan.gov --manager "John Smith" \
    [--tools key1,key2] [--execute-fake]
```

Exit status is 0 when validation passes, 1 when it fails, 2 when the
matrix cannot be loaded. `--execute-fake` also runs the plan against the
in-memory fake client. No Helix call is ever made by this command.

The real matrix is `config/misoc_lifecycle_matrix.xlsx`. For UI work
with made-up data, generate a clearly labelled synthetic one:

```
python -m scripts.make_sample_matrix var/sample_matrix.xlsx
```

## Web UI

```
MATRIX_PATH=config/misoc_lifecycle_matrix.xlsx flask --app wsgi run --debug
# or
gunicorn --bind 0.0.0.0:8000 wsgi:app
```

Flow: `/provision` form -> `/preview` dry run -> `/execute` confirmation
-> `/result/<id>`.

- `HELIX_ENABLED` defaults to false; execution then uses the fake client
  and the banner reads "OFFLINE / FAKE HELIX".
- With `HELIX_ENABLED=true`, only operators listed in
  `AUTHORIZED_OPERATORS` may execute. The identity is read from
  `REMOTE_USER` or `OPERATOR_IDENTITY_HEADER` (default `X-Remote-User`),
  which must be set by the internal SSO / reverse proxy and stripped from
  client requests. With no operators configured, live execution is off.
- In live mode the confirmation also requires typing
  `CREATE-PROD`, and the API password is taken from `HELIX_PASSWORD` or
  entered on the confirm form (used for login only, never stored or
  logged).
- Execute is refused if the plan has any error, or if the plan rebuilt
  at execute time differs from the previewed one (fingerprint check).
- Each preview carries a one-time submission token, so a double-click or
  re-post shows the existing result instead of creating a second CRQ.
- Execution records are written as JSON to `EXECUTION_STORE_DIR`
  before the first Helix write and again after every CRQ/TAS created.
  A record with no finish time shows as "did not finish" and still
  lists the identifiers created.

## Rules the code enforces

- Proven Helix field names are not changed. `CAB Manager ( Change Co-ord )`
  keeps its inner spaces; the CRQ is created through
  `CHG:ChangeInterface_Create`, not `/v2/change`.
- The workbook is the source of task content. Missing or unresolved
  routing becomes a validation error; nothing is inferred.
- Tool owner is informational and never used as the assignee.
- Onboard and offboard rows are independent.
- A mid-run task failure stops execution, keeps the CRQ and TAS IDs
  created so far, and marks later tasks not attempted. Nothing is
  retried or rolled back automatically.
- Person-assigned tasks are blocked until the TMS:Task individual
  assignee field names are confirmed live and configured
  (`TMS_ASSIGNEE_NAME_FIELD`, `TMS_ASSIGNEE_LOGIN_FIELD`).
- Passwords and JWTs are never committed or logged.

## Diagnostics

`scripts/diagnostics/` holds the scripts used to discover and validate
the AR fields. They talk to production Helix and prompt for the
password. Run from the repository root, for example:

```
python -m scripts.diagnostics.validate_crq_routing
```

`validate_crq_routing.py` (formerly `app/app.py`) and
`validate_single_task.py` (formerly `app/test_single_task.py`) create
real records after an explicit confirmation.
