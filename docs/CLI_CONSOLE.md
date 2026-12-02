# The interactive terminal console

`python misoc.py` runs the whole provisioning flow as an interactive
terminal session: a banner, a `misoc@offline >` / `misoc@live >`
prompt, inline prompting for every field, the full plan preview, and
the same confirmation gates as the web application. It is the interim
interface for this fork until the Demisto/XSOAR integration exists
for automated runs.

```
python misoc.py
```

Configuration is the same `.env` / environment variables as every
other entry point (see `.env.example`). Colors are automatic on a
real terminal and disabled when output is piped or `NO_COLOR` is set.

## Commands

| Command | What it does |
|---|---|
| `onboard` / `offboard` | Start a request. Each field is prompted inline and re-prompted on invalid input (spaces in username, bad email, over-limit text). Resources are picked by number or key from the listed matrix rows; blank means all applicable tasks. |
| `history` | The 20 most recent executions with status, CRQ and task counts. |
| `show <id>` | The full plain-text report for one execution. |
| `matrix` | Matrix status: rows, enabled rows, resources per lifecycle, rejected rows, open Review items. Reloaded automatically when the file changes. |
| `status` | Mode, operator, matrix path, records path, and (live) whether this operator is authorized. |
| `help` / `exit` | Ctrl+C cancels the current prompt flow; Ctrl+D leaves the console. |

## What stays exactly the same as the web app

The console is only an interface. It calls the same engine
(`matrix_loader` → `planner` → `executor` → `execution_store`) and
keeps every rule:

- The workbook is the only source of task content and routing; a
  blocked plan has no way to execute.
- **Offline mode** (`HELIX_ENABLED=false`): execution runs against the
  in-memory simulator after a `y/N` confirmation. Records are written
  and marked backend `fake`.
- **Live mode**: refused unless the workstation login (the same
  identity `launch.py` uses) is in `AUTHORIZED_OPERATORS`; then the
  phrase `CREATE-PROD` must be typed exactly; then the API password is
  taken from `HELIX_PASSWORD` or prompted without echo, used for one
  sign-in, and dropped.
- The execution record is written before the first Helix write, after
  the CRQ number is known, and after every TAS, so a crash mid-run
  loses no identifiers. Records land in `EXECUTION_STORE_DIR` in the
  same JSON format as the web app and are readable from either.
- Nothing is retried, nothing is rolled back, and a partial failure
  prints the same "do not re-run" report with the hand-completion
  list.

What the console does **not** have is the web app's submission-token
double-submit guard: there is no form to double-post, and a run only
starts when the operator finishes the confirmation prompt.

## Toward the Demisto version

The integration point for automated runs is the same one the console
uses, with the prompts replaced by arguments:

1. `load_matrix(path)`
2. `ProvisioningPlanner(matrix, person_assignment_supported=...).plan(UserRequest(...))`
3. refuse if `plan.errors`
4. `ProvisioningExecutor(RealHelixClient(...), person_fields=...).execute(plan, on_progress=store.save)`

Everything in `app/services/` and `app/helix/` is interface-free and
is what the Demisto integration should import.
