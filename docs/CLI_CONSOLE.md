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
| `set` | Lists the live-adjustable switches. `set <key> [value]` changes one mid-session: `mode` (offline/live), `color`, `verify-ssl`, `matrix <path>`, `store <path>`. A bare on/off key toggles; `live` and `offline` work as direct commands. Switching to live never skips a gate: the operator check, `CREATE-PROD` phrase and password prompt still apply, and live-with-verify-ssl-off is refused in production, mirroring `Settings.from_env`. |
| `export <file.csv>` | Writes the workbook's task sheet to a CSV, cells verbatim (TBD markers, disabled rows and all), and switches the session to it. Review and Tools sheets stay in the workbook; the loader notes their absence as a warning. |
| `edit` | Edits the CSV matrix in place: `edit list` (numbered rows), `edit show <line>`, `edit set <line> <column> <value>`, `edit enable/disable <line>`, `edit add` (prompts per column), `edit del <line>` (asks first). Line numbers include the header (line 1), matching the loader's row numbers in rejection messages. Every save rewrites the file atomically and reloads it immediately, reporting the valid-row count and any rejected rows. |
| `help` / `exit` | Ctrl+C cancels the current prompt flow; Ctrl+D leaves the console. |

## IOS-style input

- End any line with `?` to see what fits next: `?` lists every command
  with a hint, `se?` completes partial commands, `set ?` lists switch
  keys, `set mode ?` lists values, `edit ?` lists subcommands.
- Any unambiguous command prefix runs the command (`hist`, `onb`);
  an ambiguous one lists the matches (`off` -> offboard, offline).
- Tab completes commands, switch keys and values wherever a
  `readline` module exists (built in on Linux/macOS; on Windows
  `pip install pyreadline3`, which requirements.txt now includes).
  Without it, `?` and prefixes still work everywhere.

## The matrix as a CSV

`export team_matrix.csv` converts the loaded workbook's task sheet to
a single CSV with the same columns, and the loader reads `.csv`
matrices directly (`MATRIX_PATH=...csv` works for every entry point).
The CSV carries the task rows only, so plans built from it have no
Review-sheet blockers attached; keep using the workbook when Review
discipline matters. The workbook remains untouched by `edit`; switch
back any time with `set matrix <workbook.xlsx>`.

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
