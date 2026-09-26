# Lifecycle matrix format

The application reads its tasks and routing from
`config/misoc_lifecycle_matrix.xlsx` (set `MATRIX_PATH`). This is the
canonical, human-maintained matrix. Edit it directly; the app reloads it
when the file changes.

`config/reference/MatrixMisoc_Tools_Normalized.xlsx` is the workbook the
canonical matrix was built from. It is kept for provenance only. The app
does not read it. `scripts/convert_reference_matrix.py` performed the
one-time conversion and lists every transformation on the output's
**About** sheet. Rerunning it overwrites the canonical file, so only do
that deliberately.

Blank cells mean unknown. Nothing is defaulted, not even the MiSOC queue.

## Sheets

| Sheet | Required | Purpose |
|---|---|---|
| About | no | Notes for people. Ignored by the loader. |
| Lifecycle | yes | One row per task per lifecycle. Also accepted: `Tasks`, `Lifecycle Matrix`, `Matrix`. |
| Review | expected | Open questions. Open items block the tasks they name. |
| Tool Owners | no | Who owns each tool. Informational; never used for routing. Also accepted: `Tools`, `MiSOC Tools`. |

On every sheet the header may sit below title or description rows. The
loader uses the row (within the first 10 non-empty rows) that names the
most known columns. Headers match case-insensitively; spaces and
punctuation count as `_` ("Task ID" = `task_id`).

## Lifecycle sheet

| Column | Header required | Meaning |
|---|---|---|
| task_id | | Stable ID, e.g. `ONB-002`. Must be unique. Review rows reference it. |
| sequence | | Integer creation order within a lifecycle. Non-integers reject the row. Rows without one go last, in workbook order. |
| lifecycle | yes | `Onboard`/`Onboarding` or `Offboard`/`Offboarding`. Onboard and offboard rows are independent. |
| resource_key | yes | Resource identifier, e.g. `adm_account`. Lower-cased. Used for resource selection. |
| resource_name | | Display name. |
| task_name | yes | TAS TaskName/Summary. Placeholders allowed. |
| notes | | Prepended to the TAS Notes. Placeholders allowed. |
| assignment_type | yes | `Queue` (also `Group`, `Support Group`) or `Person` (also `Individual`, `Named`, `Named Assignee`, `Analyst`). |
| assignee_name | | Required for Person rows. |
| assignee_login | | Required for Person rows (Helix login ID). |
| support_company | yes | TAS `Support Company`. |
| support_organization | yes | TAS `Assignee Organization`. Also accepted: `assignee_organization`. |
| support_group | yes | TAS `Assignee Group`. Also accepted: `assignee_group`. |
| responsible_agency | | Informational. |
| applicability | | `Always` (also `Required`, `Mandatory`) or `Selected` (also `Optional`, `Selectable`). |
| enabled | | `Yes`/`No`; blank = enabled. |
| source_reference | | Where the row came from. Also accepted: `source_ref`. |

"Header required" means the column must exist. Cells may still be blank;
the planner decides whether a blank matters for the tasks it selects.

Also accepted for compatibility: `tool_owner` (informational), and the
older aliases listed in `TASK_COLUMNS` in `app/services/matrix_loader.py`.

### Placeholders

`task_name` and `notes` may use `{full_name}`, `{first_name}`,
`{last_name}`, `{username}`, `{email}`, `{manager_name}`, written as
plain names. Format specifications, conversions, attribute access and
unknown names fail validation.

### Unresolved values

These cell values are explicit "not decided yet" markers. They are
stored as blank and recorded as unresolved:

`TBD`, `TBC`, `Unresolved`, `Unknown`, `Review`, `Needs Review`, `?`,
`??`, `???`, `Pending`, `Unconfirmed`

An unrecognised `assignment_type` (for example `Tool list`) is also
unresolved.

## Review sheet

Each row is one open question. Close it by setting `status` to
`Resolved`, `Closed` or `Done`; closed rows are ignored.

| Column | Header required | Meaning |
|---|---|---|
| task_id | | The task this item blocks. Must match a Lifecycle `task_id`, or the row is rejected (a typo would silently unblock a task). |
| resource_key | | Alternative target: every task for this resource, optionally narrowed by `lifecycle`. |
| tool_id | | A Tool Owners row this item concerns. |
| lifecycle | | Narrows a `resource_key` target. |
| field | | What is in question (routing, applicability, ...). |
| issue | yes | The question. |
| current_value | | What the matrix currently says. |
| action | | What needs to happen to close it. |
| status | | `Open`, `Resolved`, ... Also accepted: `review_status`. |
| source_reference | | Provenance. |

Use one row per target. An item naming two tasks is two rows.

- **Task or resource items** block execution of every selected task they
  match.
- **Tool items and items with no target** (workbook-wide questions)
  appear as warnings on every plan and on the dashboard. They do not
  block execution.

## Tool Owners sheet

| Column | Header required | Meaning |
|---|---|---|
| tool_id | yes | e.g. `TOOL-011`. |
| tool_name | | e.g. `Gigamon`. |
| owner_type | | `Person` or `Group`. |
| owner_name | | Owner. Informational only. A tool owner is not the task assignee. |
| notes | | Free text. |
| source_reference | | Provenance. |

## Selection rules

- Only enabled rows whose lifecycle matches the request are considered.
- No resources requested: every enabled row for the lifecycle.
- Resources requested: rows for those resource keys, plus rows marked
  `Always`. A row with an unresolved applicability that was not requested
  fails validation, because it cannot be decided whether it applies.
- A requested key with no enabled rows for the lifecycle fails
  validation.
- Two selected rows with the same resource key and task text fail
  validation.

## Rejected rows

Rows missing a resource key or task text, with a duplicate `task_id`, or
with an invalid lifecycle, sequence, enabled or applicability value are
rejected and listed with sheet and row. A rejected row fails validation
for its own lifecycle (or every lifecycle when its lifecycle is unknown)
and is a warning for the other lifecycle.
