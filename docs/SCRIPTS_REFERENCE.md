# Scripts reference

Every runnable script in the repository: what it is for, how it
works, step-by-step usage, how to read its output, how to maintain it,
how to extend it, and how to fix it when it breaks. Scripts are
grouped by how dangerous they are.

All commands run from the repository root with the virtualenv active
(`. .venv/bin/activate`). Module form (`python -m package.module`) is
required so that `app` and `config` import correctly.

Safety classes:

| Class | Meaning |
|---|---|
| **Offline** | Never opens a network connection. Safe anywhere. |
| **Read-only live** | Signs in to production Helix and reads. Creates nothing. Needs the API password. |
| **Write live** | Creates real records in production Helix after an explicit typed confirmation. |

---

## Application entry points

### `wsgi.py` (offline until a request arrives)

**Purpose.** The WSGI entry point for Gunicorn and the Flask dev server.

**What it does, in order.** `load_dotenv_if_present()` (reads `.env`
without overriding the real environment), `configure_logging()`, then
`app = create_app()` which calls `Settings.from_env()`. A production
misconfiguration raises `SettingsError` here, so the process exits
before binding a port.

**Usage.**

```
gunicorn --bind 127.0.0.1:8000 --workers 2 --threads 4 --timeout 300 wsgi:app
flask --app wsgi run --debug        # development only
```

**Maintaining.** It should stay three lines of behaviour. Startup work
that needs settings belongs in `create_app`.

---

### `launch.py` (offline or live, depending on `.env`)

**Purpose.** Run the web application for one sitting on the operator's
own workstation: loopback-only server on a free port, browser opened on
a one-time link, workstation login as the operator, automatic shutdown.
The user-facing guide is `LOCAL_LAUNCHER.md`.

**Usage.** `python launch.py [--port N] [--idle-minutes N] [--no-browser]`.

**How it works.** `build_wsgi()` calls `create_app(settings,
launch_token=..., on_shutdown=stop.set)` and wraps the WSGI app so every
request carries `REMOTE_USER = getpass.getuser()` and refreshes an idle
timestamp. `main()` starts Werkzeug's threaded server on `127.0.0.1`,
prints and opens `/launch/<token>`, then waits on the stop event, the
idle timer or Ctrl+C before calling `server.shutdown()`. In launcher
mode the application gates every page behind the launch session,
exposes `POST /shutdown`, and shows the close buttons.

**Maintaining.** Keep it free of business logic; it is only process
management around `create_app`. Tests: `tests/test_launcher.py`.

### `app/cli/plan.py` (offline)

**Purpose.** Dry-run a request from the shell: load the workbook, plan,
print the plan and validation result, optionally run the simulator.
Used for workbook changes, for scripting checks, and when the web UI is
unavailable.

**Usage.**

```
python -m app.cli.plan \
    --lifecycle onboard|offboard \
    --first Jane --last Doe --username doej \
    --email doej@michigan.gov --manager "John Smith" \
    [--matrix path.xlsx] [--sheet "Lifecycle"] \
    [--tools adm_account,laptop] [--notes "text"] [--execute-fake]
```

| Option | Meaning |
|---|---|
| `--matrix` | Workbook path. Defaults to `MATRIX_PATH` from the environment or `.env`. |
| `--sheet` | Task sheet name override, for a workbook with a non-standard sheet name. |
| `--tools` | Comma-separated resource keys. Omit for every applicable task. |
| `--notes` | Request notes. |
| `--execute-fake` | After a valid plan, run it through `FakeHelixClient` and print the simulated result. |

**Exit status.** `0` valid plan, `1` validation failed, `2` workbook
could not be loaded or no path given. Use it in scripts:

```
python -m app.cli.plan --matrix new.xlsx --lifecycle onboard ... > /dev/null \
  && echo "workbook OK for onboarding"
```

**Reading the output.** `format_plan` prints the request, the CRQ
block, then each task as `NNN | Display Name [resource_key]`, its
title, `Queue`/`Person`/`Unresolved`, the routing, the informational
owner, the workbook source, and any issues prefixed `!`. Then
warnings, `Validation: PASS|FAIL`, and the error list. With
`--execute-fake`, `format_execution` follows.

**How it works.** `main(argv)` loads settings, parses arguments, calls
`load_matrix`, builds a `UserRequest`, runs `ProvisioningPlanner`
(with `person_assignment_supported` from settings), prints, and if
asked runs `ProvisioningExecutor(FakeHelixClient(),
person_fields=settings.person_assignment_fields)`.

**Maintaining / extending.** Add an argument in `build_parser`, map it
in `main`. Keep `main(argv)` testable (it returns the exit code; tests
call it directly). It must never construct `RealHelixClient`.

**Tests.** `tests/test_cli_and_settings.py::test_cli_*`.

---

## Workbook utilities (`scripts/`)

### `scripts/make_sample_matrix.py` (offline)

**Purpose.** Writes a small, clearly synthetic workbook that follows
`MATRIX_SCHEMA.md`, for UI and CLI work without real data.

**Usage.** `python -m scripts.make_sample_matrix [path]` (default
`var/sample_matrix.xlsx`; parent directories are created).

**Content.** Five rows (`sample_directory`, `sample_edr`,
`sample_siem` for onboarding; the first two for offboarding), one of
them with `support_group = TBD` and an open Review item so that a
full onboarding preview is blocked and a selected-resource preview is
valid; one Tools row. Every value starts with `SAMPLE`.

**Maintaining.** When the schema gains a column, add it to `HEADER`
and `ROWS` so the sample keeps exercising the loader. Never put real
people, groups or tasks in it.

### `scripts/convert_reference_matrix.py` (offline)

**Purpose.** The one-time, reproducible conversion of the original
reference workbook (`config/reference/MatrixMisoc_Tools_Normalized.xlsx`)
into the canonical format. Kept so that anyone can prove where each
canonical row came from, and so the canonical file can be regenerated
if the reference is corrected.

**Usage.**

```
python -m scripts.convert_reference_matrix [reference.xlsx] [output.xlsx]
```

Defaults: the reference under `config/reference/` and
`config/misoc_lifecycle_matrix.xlsx`. **Running it with the defaults
overwrites the canonical workbook**, discarding any hand edits made
since the conversion (closed review items, filled logins). Run it into
a temporary path and diff unless you intend to regenerate.

**How it works.** `convert(reference, output)`:

1. Reads the `Tasks`, `Review` and `Tool Owners` sheets, finding each
   header row by the presence of a `source_ref` column.
2. Splits Review rows that name several records (`ONB-002 / OFF-002`)
   into one row per record; `TOOL-*` ids become `tool_id`;
   `Workbook` becomes a workbook-wide item. Status is copied; nothing is
   closed.
3. For each task: `task_id` upper-cased; `sequence` from the id number;
   lifecycle values normalised to `Onboard`/`Offboard`; `resource_key`
   lower-cased; a display name from `RESOURCE_NAMES`; the `Tool list`
   placeholder assignment written as `Unresolved` with the original
   value kept in notes; the `""` placeholder in notes replaced with
   `{full_name} ({username})`; task-row `review_notes` turned into
   Review items where no Review row already covers the task.
4. Writes an `About` sheet listing every transformation (`CHANGES`),
   then `Lifecycle`, `Review`, `Tool Owners` with bold headers, frozen
   panes and filters.
5. Returns a report (printed by `main`).

**Maintaining.** A new resource in the reference needs a `RESOURCE_NAMES`
entry or the conversion raises. Every deliberate transformation must be
appended to `CHANGES` so the About sheet stays truthful.

**Tests.** `tests/test_reference_conversion.py` converts the real
reference into a temporary file and asserts counts and that nothing was
inferred; it also asserts the committed canonical workbook loads with
no rejected rows.

---

### `scripts/build_bookstack_export.py` (offline)

**Purpose.** Package the whole handbook as a BookStack book and
regenerate the code index, so the wiki can be refreshed from the
repository in one command and never drifts from it.

**Usage.**

```
python -m scripts.build_bookstack_export [--output path.zip] [--no-code-index]
```

Default output: `docs/bookstack/misoc-provisioning-bookstack.zip`. Import
it in BookStack via **Books → Import** (BookStack v24.12 or newer, which
introduced ZIP import). Importing creates a new book; delete or rename
the previous import first if you want a single copy.

**How it works.** `STRUCTURE` lists the chapters and, for each, the
source files in order (repository README, every `docs/*.md`, the
container deployment guide, the diagnostics catalogue and
`.env.example` rendered as a code block). For each page the first `#`
heading becomes the page name and is removed from the body; relative
Markdown links to other included documents are rewritten to
`[[bsexport:page:ID]]`, BookStack's import-time cross-reference, and a
warning is printed for any link to a document that is not in the book.
Pages are tagged with their source path and the repository version
(`git describe`). `build_code_index()` walks `app/`, `config/`,
`scripts/` and `wsgi.py` with the `ast` module and writes
`docs/CODE_INDEX.md`: every module's docstring summary, each class with
its methods and signatures, each function with its signature, and each
upper-case constant.

**Maintaining.** When you add a document, add it to `STRUCTURE`; the
test `tests/test_bookstack_export.py` fails if a listed source is
missing, if a page would show a duplicate heading, or if any
cross-reference does not resolve. Rebuild after every documentation
change and commit the ZIP so administrators can import it without a
development environment.

**Format reference.** BookStack's portable ZIP format
(`dev/docs/portable-zip-file-format.md` in the BookStack repository):
`data.json` holding `instance` (`id`, `version`), `exported_at`, and a
`book` with `chapters[]` → `pages[]`; each page has `name`, `markdown`
(or `html`), `priority`, `tags[]`; a `files/` directory for images and
attachments (unused here).

---

## Diagnostic scripts (`scripts/diagnostics/`)

These exist to discover and re-verify the Helix fields the application
depends on. None is needed to run the application. All print what they
will do before asking for the password, sign out in a `finally`, and
drop the password and token from memory afterwards. They are left in
their original form because they are the record of how the integration
was proven.

Two generations exist:

- **Settings-aware** (`inspect_support_groups`,
  `inspect_tms_task_fields`): read `HELIX_*` from the environment /
  `.env`, accept arguments, return exit codes, and have offline unit
  tests for their helpers.
- **Original** (the other seven): hard-code `BASE_URL`, `VERIFY_SSL`
  and `HELIX_USERNAME` at the top of the file (the same production
  values the application defaults to), take no arguments, always prompt
  for the password, and print everything. To point one at a different
  Helix instance, edit the constants.

Common failure modes for all of them:

| Output | Cause / fix |
|---|---|
| `Helix authentication failed. HTTP Status: 401` | Wrong password. |
| `requests.exceptions.ConnectionError` / timeout | No route to `HELIX_BASE_URL`; check egress and proxies. |
| `ImportError: cannot import name ...` | The script references a helper that no longer exists in `app/helix/helix.py`. `tests/test_scripts_import.py` imports every script and fails on this; fix the script or delete it (one such script, `inspect_change_metadata`, was deleted for that reason). |
| `Wrong query format cannot have nestedparanthesis` | A field name containing parentheses was put inside `fields=values(...)`; AR cannot parse it. Remove it from the field list and read it another way. |

### `inspect_support_groups` (read-only live)

**Purpose.** Prove that every (company, organization, group) triple
the workbook routes to exists exactly once, Enabled, in Helix, and show
its `SGP...` id. Run after any routing change and before the first live
run of a new group. Live checklist item 2.

**Usage.** `python -m scripts.diagnostics.inspect_support_groups
[--matrix path]`. Password from `HELIX_PASSWORD` or a prompt.

**How it works.** `collect_groups(matrix)` gathers distinct triples in
first-seen order with the task ids using each (rows missing any part
are skipped; the planner already reports those). For each triple,
`lookup_group` GETs `CTM:Support Group` with the qualification
`'Company' = "..." AND 'Support Organization' = "..." AND 'Support Group
Name' = "..."` (double quotes inside values are doubled). `classify_matches`
returns `OK` (exactly one Enabled record; `Status` of `Enabled` or `1`),
`NOT FOUND`, `NOT ENABLED`, or `MULTIPLE`. On `NOT FOUND`,
`find_similar_groups` searches by `LIKE "%full name%"` and then by the
last word, de-duplicated, and prints what Helix has under similar names.

**Reading the output.** One block per group: the triple, `Used by:
ONB-002, OFF-002`, then `OK <Support Group ID> ...` or the problem with
candidates. Final line `N of M groups resolved to exactly one Enabled
record.` Exit `0` all OK, `1` any problem, `2` workbook unreadable.

**Fixing a problem.** Edit the workbook row to the company /
organization / name the candidates show; re-run until `OK`. If Helix
has two Enabled records with the same triple, that is a Helix data
problem for the ITSM team; the application cannot choose.

**Maintaining.** The field names (`COMPANY_FIELD` etc.) are at the top.
If AR rejects the qualification, the error names the bad field.
Helpers are unit-tested in `tests/test_diagnostics.py`; keep them pure
(they take the token and URL as arguments).

### `inspect_tms_task_fields` (read-only live)

**Purpose.** Find or re-confirm the `TMS:Task` fields that hold an
individual assignee's name and login. Live checklist item 3 (confirmed
2026-09-29: `Assignee`, `Assigned To`).

**Usage.**

1. In Smart IT, assign an existing test task to a person by hand.
2. `python -m scripts.diagnostics.inspect_tms_task_fields TAS000008806608
   --login rearickm --name "Moniqua Rearick"`.

**How it works.** `fetch_task` GETs `TMS:Task` with `'Task ID' =
"TAS..."`. Expects exactly one entry. Prints every non-empty field, plus
empty fields whose name contains `assign` (so writable assignee fields
show even on a group-routed task). Marks fields equal to the given
login `LOGIN`, to the given name `NAME`, and any assignee-ish field
`assign`.

**Reading the output.** Choose the *writable* fields marked `LOGIN` and
`NAME` (not audit fields such as `Submitter` or `Last Modified By`;
`Assignee Id` holds a Person ID, not a login). Set
`TMS_ASSIGNEE_LOGIN_FIELD` / `TMS_ASSIGNEE_NAME_FIELD` accordingly.

### `inspect_person` (read-only live)

**Purpose.** Retrieve the Person records for the fixed identities
(`ircma`, the Change Manager, the Coordinator, and several analysts) to
confirm login ids, Person IDs and support-group memberships. This is
where the `PPL...` constants in `provisioning.py` came from.

**Usage.** `python -m scripts.diagnostics.inspect_person`. Edit
`PERSON_IDS_TO_TEST` to look up someone else.

**How it works.** For each login, GET
`/api/com.bmc.dsm.itsm.itsm-rest-api/v2/person/{login}?fetchSupportGroups=Y`
with the JWT headers; prints status and body.

### `inspect_change_form_fields` (read-only live)

**Purpose.** Discover which field names `CHG:ChangeInterface_Create`
accepts, by probing a candidate list. This is how
`CAB Manager ( Change Co-ord )` and the `AS*` coordinator fields were
found.

**How it works.** For each name in `FIELD_CANDIDATES`,
`probe_field` GETs the form with `fields=values(<name>)&limit=1`; an
HTTP 200 means the field exists (and shows a sample value), an error
means it does not. Results are grouped into manager candidates,
coordinator candidates, and the valid routing fields.

**Usage.** `python -m scripts.diagnostics.inspect_change_form_fields`.
To test a new field, add it to `FIELD_CANDIDATES`.

### `inspect_change_coordinator_values` (read-only live)

**Purpose.** Show the Change Coordinator values on recent interface
entries, to learn that both `ASCHG` (display name) and `ASLOGID`
(login) are populated on real records.

**How it works.** GETs the last 100 `CHG:ChangeInterface_Create`
entries with the `FIELDS` list (`ASCPY`, `ASORG`, `ASGRP`, `ASCHG`,
`Company3`, `Support Organization`, `Support Group Name`, customer
names, `Submitter`, `InstanceId`), prints the MiSOC-routed ones in
full, then the distinct non-empty `ASCHG` values with their
company/org/group.

### `inspect_existing_crq_routing` (read-only live)

**Purpose.** Show how existing MiSOC CRQs are routed, as the model for
the payload. Also documents an AR quirk: `CAB Manager ( Change Co-ord )`
cannot appear inside `fields=values(...)` because of its parentheses.

**How it works.** GETs up to 200 `CHG:Infrastructure Change` records
with `'ASGRP' = "MCS Security Operations"` and the `FIELDS` list
(identity, status, manager login fields, coordinator fields, manager
group fields, `Enable Assignment Engine`). Prints records referencing
the Change Manager or Coordinator first, then a sample of 20 populated
records, distinct person values, and a group summary.

### `inspect_known_good_change_interface` (read-only live)

**Purpose.** Print the `CHG:ChangeInterface_Create` entry behind one
known-good CRQ (`KNOWN_GOOD_CRQ = CRQ000001219610`) field by field, to
copy its routing exactly.

**How it works.** GET with `'Infrastructure Change Id' = "CRQ..."`,
`limit=10`; prints every value of each entry.

**Usage.** Edit `KNOWN_GOOD_CRQ` to inspect a different CRQ.

### `validate_crq_routing` (write live)

**Purpose.** End-to-end proof that the CRQ payload still routes
correctly: builds the real payload with `build_change_payload`, marks
it `TEST - DO NOT IMPLEMENT`, creates one Draft CRQ, reads it back and
compares the routing against the fixed expectations. Live checklist
item 1. Formerly `app/app.py`.

**Usage.**

1. `python -m scripts.diagnostics.validate_crq_routing`.
2. Read the printed payload and description length.
3. Type `CREATE-PROD` exactly when asked (anything else cancels).
4. Record the CRQ number it prints in `LIVE_TEST_CHECKLIST.md`.
5. Cancel the test CRQ in Helix afterwards.

**How it works.** `build_test_payload()` takes the production payload
for `TEST_USER` and overrides `Description` and `Detailed Description`
with test language, keeping `Status = Draft`. After `create_change`,
`retrieve_created_change` polls `get_change` up to 6 times, 2 s apart,
until `CAB Manager Login` and `ASLOGID` are populated. `print_routing`
shows every routing field; `validate_routing` prints PASS/FAIL for the
manager login, coordinator name and login, group and group id against
`EXPECTED_*`.

**Maintaining.** If the fixed people change (a new Change Manager),
update `provisioning.py` constants *and* the `EXPECTED_*` constants
here, run this script, record the result. `TEST_USER` is a real
employee's details used as the subject of a test CRQ; change it to a
neutral test identity if policy requires.

### `validate_single_task` (write live)

**Purpose.** Proof that a `TMS:Task` built by `build_task_payload`
attaches to a CRQ with the right parent links and group. Formerly
`app/test_single_task.py`.

**Usage.**

1. Set `CHANGE_NUMBER` at the top to an existing test CRQ (the default
   `CRQ000001220383` was created by `validate_crq_routing`).
2. `python -m scripts.diagnostics.validate_single_task`.
3. Type `CREATE-TASK-PROD` exactly when asked.
4. Record the TAS number.

**How it works.** `get_change` fetches the parent and requires its
`InstanceId`; `build_task_payload` builds the default MiSOC-queue task
with an obvious test title and notes; after `create_task`,
`print_task_values` dumps the record and `validate_task` prints
PASS/FAIL for `RootRequestID`, `RootRequestInstanceID`,
`RootRequestFormName`, `Assignee Group` and the task name.

**Maintaining.** To validate a person-assigned task, pass
`assignment=PersonAssignment(...)` and
`person_fields=PersonAssignmentFields("Assignee", "Assigned To")` to
`build_task_payload` in a copy of the script; keep the original as the
queue baseline.

---

## Adding a new script

1. Put offline utilities in `scripts/`, anything that talks to Helix in
   `scripts/diagnostics/`.
2. Follow the settings-aware pattern: `load_dotenv_if_present()`,
   `Settings.from_env()`, `argparse`, password from
   `settings.helix_password or getpass.getpass(...)`, `main(argv) ->
   int`, `sys.exit(main())`.
3. Print **READ-ONLY** or **PRODUCTION WRITE** and exactly what will
   happen before asking for the password; require a typed phrase before
   any write.
4. Use `app.helix.helix` for auth and the proven calls; use `requests`
   directly only for read-only queries, and keep query-building in pure
   functions so `tests/test_diagnostics.py` can cover them without a
   network.
5. Never print or log the password or token. Printing identifiers and
   routing values is fine.
6. Add a row to `scripts/diagnostics/README.md` and a section here.
   `tests/test_scripts_import.py` will automatically check that the
   module imports.
