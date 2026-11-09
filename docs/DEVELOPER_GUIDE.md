# Developer guide

For anyone changing the code. It covers the environment, the
conventions the codebase follows, how to make each common kind of
change safely, and how to ship. The engineering detail of each module
is in `MODULE_REFERENCE.md`; each script in `SCRIPTS_REFERENCE.md`.

## 1. Principles that shape every change

1. **The workbook is the source of truth for tasks and routing.** Never
   put a task, a group or a person into Python. If a plan needs
   something the workbook does not say, the plan fails validation.
2. **Proven Helix calls are not refactored.** `app/helix/helix.py` and
   the payload builders in `app/services/provisioning.py` were validated
   against production record by record. Field names such as
   `CAB Manager ( Change Co-ord )` (with the inner spaces) are not
   typos. A change there needs a live validation run and an entry in
   `LIVE_TEST_CHECKLIST.md`.
3. **Nothing is written until everything is checked.** The planner
   produces a complete plan; the executor runs only valid plans; the web
   layer rebuilds and re-verifies before executing.
4. **Partial failure is a first-class outcome.** Every identifier Helix
   returns is persisted the moment it is known. Nothing is retried or
   rolled back automatically.
5. **Boring and small.** Flask, server-rendered templates, one CSS file,
   one optional script, JSON files. Adding a dependency or a service
   needs a reason that cannot be met without it.
6. **Secrets never land anywhere.** Not in logs, records, templates,
   error pages, or tests.

## 2. Environment

```
git clone <repository url>
cd provisioning-
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
pytest                       # ~150 tests, offline, a few seconds
flask --app wsgi run --debug # http://127.0.0.1:5000, offline mode
```

Python 3.9 is the floor (the code uses `typing.List`/`Optional`, no
`X | Y` unions, no `match`). Develop on whatever is newer, but do not
introduce syntax above 3.9.

For UI work with made-up data:

```
python -m scripts.make_sample_matrix var/sample_matrix.xlsx
MATRIX_PATH=var/sample_matrix.xlsx flask --app wsgi run --debug
```

The sample has one deliberately unresolved row so you can see a blocked
preview.

To see the live-mode UI without Helix: set `HELIX_ENABLED=true`,
`AUTHORIZED_OPERATORS=me`, start the dev server, and send the header
`X-Remote-User: me` (a browser extension, or `curl -H`). Preview pages
render the production confirmation panel. **Do not press execute**: the
real client would try to sign in to Helix.

## 3. Repository map

```
app/webapp.py            routes and request guards (the only Flask code)
app/templates/           Jinja templates; base.html wraps every page
app/static/style.css     all styling; tokens at the top
app/static/app.js        optional enhancement; server enforces everything
app/models/              dataclasses: request, task definitions, plan, result
app/services/            matrix loading, planning, payloads, execution, store
app/helix/               HTTP transport (proven) and client abstraction + fake
app/cli/plan.py          dry-run CLI
app/logging_utils.py     log_event with redaction
config/settings.py       environment -> Settings dataclass
config/*.xlsx            the workbook (and its reference original)
scripts/                 conversion, sample data, diagnostics
tests/                   pytest suite; conftest builds synthetic workbooks
wsgi.py                  entry point
```

Dependency direction (never reversed):

```
webapp / cli  ->  services  ->  models
                   services  ->  helix.client  ->  helix.helix (requests)
config.settings -> services.provisioning (for PersonAssignmentFields only)
```

Templates read dataclass attributes and the few helpers exposed in
`inject_globals`; they never call services.

## 4. Conventions

- **Formatting:** PEP 8, 79-column lines, double quotes, type hints on
  public functions. `helix.py` and `provisioning.py` keep their original
  vertical layout; do not reformat them (it makes the proven code
  harder to diff against the validation history).
- **Module headers:** each module starts with a docstring explaining
  its responsibility and what it deliberately does not do. Keep that
  honest when you change behaviour.
- **Errors:** raise specific exceptions (`MatrixLoadError`,
  `PlanNotExecutableError`, `SettingsError`); catch broadly only at the
  boundaries (`webapp.py`, the executor's guarded Helix calls).
- **Logging:** `log_event(logger, "event_name", key=value, ...)`. Event
  names are snake_case verbs in the past tense. Never pass a password,
  token or header value; the redaction is a safety net, not a licence.
- **Templates:** autoescaping is on; never use `|safe`. No inline
  `<script>` or `style=` attributes (the CSP blocks them). Put behaviour
  in `app.js` and make the page work without it.
- **Settings:** every variable has a default, a line in
  `.env.example`, a row in the README table, and a test in
  `tests/test_cli_and_settings.py`.
- **Tests:** test behaviour at the boundary a user or operator sees
  (a rendered page, a plan's errors, an execution result), not private
  helpers. Synthetic workbooks only; never the real one for scenario
  tests (one test checks the committed workbook loads).

## 5. How to make common changes

### 5.1 Add a field to the request form

Example: a "start date" shown in task notes.

1. `app/models/user_request.py`: add `start_date: str = ""`.
2. `app/services/planner.py`: add it to `FIELD_LIMITS` and
   `FIELD_LABELS`; add validation in `validate_request` if needed; add
   it to `_compose_notes` (and to the `{placeholders}` map in `_render`
   and `TEMPLATE_FIELDS` if workbook text should be able to reference
   it).
3. `app/models/plan.py`: add it to the `fingerprint()` payload so that
   changing it after preview is detected.
4. `app/services/provisioning.py`: if it belongs in the CRQ's detailed
   description, add a line there. This changes the proven payload's
   *content*, not its field names, which is acceptable but should be
   noted in the pull request.
5. `app/webapp.py`: read it in `_request_from_form`; add the name to
   `REQUEST_FIELDS`.
6. Templates: an input in `provision.html` (with `maxlength` from
   `field_limits`), a hidden input in the `hidden_request` macro in
   `preview.html` (it is driven by the same list of names), a row in
   the preview's request card.
7. `app/cli/plan.py`: an argument, if the CLI should accept it.
8. Tests: a planner test for validation, a webapp test that the value
   round-trips from form to preview to execute, and that the
   fingerprint changes when it changes.
9. `docs/OPERATOR_GUIDE.md` and `MATRIX_SCHEMA.md` (placeholders).

### 5.2 Add a setting

1. `config/settings.py`: a dataclass field with a safe default, parsing
   in `from_env` (use `_as_bool`, `_as_path`, `_as_set`), and a
   production safety check if a wrong value would be dangerous.
2. `.env.example`, the README table, `ADMINISTRATOR_GUIDE.md` section 3.
3. `tests/test_cli_and_settings.py`.
4. Use it via `app.config["SETTINGS"]` in the web app or the `settings`
   object in the CLI; never read `os.environ` elsewhere.

### 5.3 Add a page or route

1. Add the route inside `create_app` in `app/webapp.py`. GET routes
   render; POST routes are automatically CSRF-checked by
   `check_csrf`. Use `refuse(message, status, title)` for error
   responses so the page is consistent.
2. Add a template extending `base.html`. Use the existing classes in
   `style.css` before adding new ones; add tokens, not one-off colours.
3. Add the navigation link in `base.html` if it is a top-level page.
4. Tests in `tests/test_webapp.py`: status code, key content, and that
   the security headers are present (they are added by `after_request`
   to every response).

### 5.4 Change workbook columns or rules

1. `app/services/matrix_loader.py`: add the canonical column and its
   accepted header spellings to `TASK_COLUMNS` (or `REVIEW_COLUMNS` /
   `TOOLS_COLUMNS`); parse it in `_parse_task_row`; add it to
   `ProvisioningTaskDefinition` in `app/models/provisioning_task.py`.
2. Only add to `REQUIRED_TASK_COLUMNS` if every existing workbook has
   the column, otherwise the committed workbook stops loading
   (`tests/test_reference_conversion.py::test_committed_matrix_loads_cleanly`
   will tell you).
3. `app/services/planner.py` for the rule that uses the column.
4. `scripts/convert_reference_matrix.py` if the column should be carried
   from the reference workbook.
5. `docs/MATRIX_SCHEMA.md`, and tests in `tests/test_matrix_loader.py`
   and `tests/test_planner.py`.

### 5.5 Change a Helix payload

Read principle 2 first. If the change is still needed:

1. Change the builder in `app/services/provisioning.py`.
2. Update `tests/test_provisioning_payloads.py`, which asserts the exact
   payloads; the assertion is the contract.
3. Validate live with `scripts.diagnostics.validate_crq_routing` or
   `validate_single_task` (they use the same builders), record the CRQ
   or TAS created in `LIVE_TEST_CHECKLIST.md`.
4. Note the fixtures in `tests/fixtures/` are real (anonymised) Helix
   responses; update them only from a real response.

### 5.6 Change execution behaviour

The executor's contract is in its module docstring and in
`tests/test_executor.py`. The checkpoint sequence (before writes, after
the CRQ number, after the InstanceId, after each task, after a failure)
is asserted by `test_progress_checkpoints_before_and_during_writes`.
If you add a checkpoint, update that test's expected count and the
comment in `test_unexpected_error_mid_run_is_recorded`. Never add a
retry or a rollback without a design discussion recorded in the pull
request; both have been deliberately excluded.

### 5.7 Change the UI

- Colours, spacing and type live in the `:root` tokens at the top of
  `style.css`. Change tokens before adding rules.
- Keep contrast at WCAG AA (the current palette is), keep
  `:focus-visible` styles, keep the layout working at 390 px wide.
- Mode differentiation (badge, strip, confirmation panel, result
  notice) must remain impossible to miss. Do not make the live state
  subtle.
- Verify with a browser. Playwright is handy:
  ```
  pip install playwright   # uses the system Chromium if present
  ```
  then screenshot each page in both modes (see the pull request that
  introduced the UI for a script you can copy).

## 6. Testing

```
pytest -q                 # everything
pytest tests/test_webapp.py -k execute   # a subset
pytest -x --ff            # stop at first failure, failed-first
```

Test files and what they protect:

| File | Protects |
|---|---|
| `test_matrix_loader.py` | Workbook parsing, header aliases, rejected rows, unresolved markers, review/tools sheets. |
| `test_planner.py` | Selection, ordering, routing resolution, review blocking, placeholders, request validation, fingerprints. |
| `test_provisioning_payloads.py` | The exact proven CRQ and TAS payloads. |
| `test_helix_transport.py` | `helix.py` against mocked HTTP (Location polling, capitalisation fallbacks), `RealHelixClient` delegation, `FakeHelixClient` shapes. |
| `test_executor.py` | Order of operations, partial failure, checkpoints, duplicate refusal, person fields. |
| `test_execution_store.py` | Record listing, id validation, token claims. |
| `test_webapp.py` | Every route, CSRF, headers, session-bound previews, authorization, live-mode confirmation, crash recovery, history. |
| `test_cli_and_settings.py` | CLI exit codes and output, settings parsing and production refusals, log redaction. |
| `test_diagnostics.py` | Pure helpers of the two settings-aware diagnostic scripts. |
| `test_scripts_import.py` | Every script module imports (catches a diagnostic that references a removed helper). |
| `test_reference_conversion.py` | The reference-to-canonical conversion and that the committed workbook loads. |
| `test_bookstack_export.py` | Every document listed for the BookStack book exists, the export is well-formed, cross-references resolve, and the code index covers the application. |

`tests/conftest.py` provides `write_workbook`, `task_row`,
`standard_rows` and the `user_request` fixture. Build scenarios with
them rather than committing more `.xlsx` files.

## 7. Debugging

- **A plan is wrong:** run the CLI with the same inputs; `format_plan`
  prints every task with its source row and issues. Add
  `--execute-fake` to see what the executor would do.
- **A page is wrong:** `flask --app wsgi run --debug` gives the
  Werkzeug debugger locally (production refuses it). The test client in
  `tests/test_webapp.py` is often faster than a browser: copy
  `make_app` and `preview` into a scratch test.
- **A Helix call is wrong:** reproduce with the fixtures in
  `tests/fixtures/` and `FakeResponse` in `test_helix_transport.py`
  before touching live. For live, the diagnostics scripts print the
  exact request and response.
- **An execution went wrong in production:** the record under
  `EXECUTION_STORE_DIR` and the `event=` log lines carry the
  `execution_id`; grep both.

## 8. Releasing

1. All tests pass; `python -m pyflakes app config scripts tests wsgi.py`
   is clean.
2. Docs updated in the same pull request (`docs/README.md` lists the
   rules), then `python -m scripts.build_bookstack_export` run and the
   regenerated `docs/CODE_INDEX.md` and
   `docs/bookstack/misoc-provisioning-bookstack.zip` committed.
3. Pull request reviewed; the description states what changed in
   behaviour and whether any Helix payload changed.
4. Merge to `main`; tag `vYYYY.MM.DD` (or a semantic version if the
   team prefers).
5. Deploy per `ADMINISTRATOR_GUIDE.md` section 9.
