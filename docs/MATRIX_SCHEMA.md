# Lifecycle matrix schema

The loader (`app/services/matrix_loader.py`) reads the normalized MiSOC
workbook with openpyxl. **The real workbook was not available when this
loader was written.** The column names below are a documented contract plus a set
of aliases. Before relying on output, open the real workbook, compare
its headers with this page, and add aliases in `TASK_COLUMNS` /
`REVIEW_COLUMNS` / `TOOLS_COLUMNS` if they differ. Do not rename
workbook columns to fit the code without the matrix owner's agreement.

Headers are matched case-insensitively after collapsing any run of
non-alphanumeric characters to `_` ("Resource/Tool" -> `resource_tool`).
The header is the first non-empty row of each sheet.

## Task sheet (required)

Sheet name: `Lifecycle` (also accepted: `Lifecycle Matrix`, `Tasks`,
`Matrix`, or any name passed with `--sheet`).

| Column | Header required | Accepted headers | Meaning |
|---|---|---|---|
| resource_key | yes | Resource Key, Tool Key, Key | Stable key for the resource. Lower-cased; used for selection. |
| resource_name | | Resource, Tool, Resource/Tool, Tool Name, System | Display name. |
| lifecycle | yes | Lifecycle, Lifecycle Action, Action | `Onboard`/`Onboarding` or `Offboard`/`Offboarding`. Anything else rejects the row. |
| task_name | yes | Task, Task Name, Task Text | TAS TaskName/Summary. May use placeholders (below). |
| notes | | Notes, Instructions, Notes/Instructions | Prepended to the TAS Notes. May use placeholders. |
| sequence | | Sequence, Seq, Order | Integer. Rows without one go after sequenced rows, in workbook order. |
| assignment_type | yes | Assignment Type | `Queue`/`Group`/`Support Group` or `Person`/`Individual`/`Named`/`Named Assignee`/`Analyst`. |
| assignee_name | | Assignee Name, Named Assignee, Assignee, Support Assignee | Required for person rows. |
| assignee_login | | Assignee Login, Assignee Login ID, Login, Login ID | Required for person rows. |
| support_company | yes | Support Company, Company | TAS `Support Company`. |
| support_organization | yes | Support Organization, Support Org, Organization | TAS `Assignee Organization`. |
| support_group | yes | Support Group, Group, Assignee Group | TAS `Assignee Group`. |
| tool_owner | | Tool Owner, Owner | Informational only; never used for routing. |
| applicability | | Applicability | `Always`/`Required`/`Mandatory` or `Selected`/`Optional`/`Selectable`. |
| source_reference | | Source Reference, Source, Reference, Source Ref | Traceability back to the original matrix. |
| enabled | | Enabled, Active | `Yes`/`No` (blank = enabled). |

"Header required" means the column must exist. Individual cells may
still be blank; the planner decides whether a blank matters for the rows
it selects.

### Unresolved values

These cell values are treated as explicitly unresolved. They are stored
as blank and the field is recorded on the definition:

`TBD`, `TBC`, `Unresolved`, `Unknown`, `Review`, `Needs Review`, `?`,
`??`, `???`, `Pending`, `Unconfirmed`

A selected task with an unresolved or blank routing field fails
validation. Nothing is defaulted, not even the MiSOC queue.

### Placeholders

`task_name` and `notes` may contain `{full_name}`, `{first_name}`,
`{last_name}`, `{username}`, `{email}`, `{manager_name}`. Any other
`{...}` fails validation.

### Selection rules

- Only rows whose lifecycle matches the request are considered. Onboard
  and offboard rows are independent.
- Disabled rows are skipped and reported as a warning.
- No resources requested: every enabled row for the lifecycle.
- Resources requested: rows for those resource keys, plus rows marked
  `Always`. A row with an unresolved applicability that is not requested
  fails validation, because it cannot be decided whether it applies.
- A requested key with no enabled rows for the lifecycle fails
  validation.
- Two selected rows with the same resource key and task text (ignoring
  case and spacing) fail validation.

## Review sheet (optional, strongly expected)

Sheet name: `Review`. A missing sheet produces a warning.

| Column | Header required | Accepted headers |
|---|---|---|
| resource_key | yes | Resource Key, Tool Key, Key |
| lifecycle | | Lifecycle, Lifecycle Action, Action (blank = all lifecycles) |
| field | | Field, Item, Column |
| issue | | Issue, Note, Notes, Detail, Description |
| status | | Status (`Resolved`/`Closed`/`Done` rows are ignored) |

Every open review row blocks execution of any selected task with the
same resource key and lifecycle.

## Tools sheet (optional)

Sheet name: `Tools` (also `Tool Owners`, `MiSOC Tools`). Columns:
resource_key (required), resource_name, tool_owner, notes. Used for
display names on the request form. It does not change routing.

## Rejected rows

Rows missing a resource key or task text, or with an invalid lifecycle,
sequence, enabled or applicability value, are rejected and listed with
their sheet and row number. A rejected row fails validation for its own
lifecycle (or for every lifecycle when the lifecycle itself is invalid)
and is only a warning for the other lifecycle.
