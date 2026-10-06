# Diagnostic scripts

Scripts used to discover and validate the Helix AR fields the
application relies on. They talk to **production Helix** and prompt for
the API account password (or read `HELIX_PASSWORD` where noted). Run
them from the repository root with the virtualenv active:

```
python -m scripts.diagnostics.<name> [options]
```

None of them is needed to run the application. Keep them for live
re-validation after a Helix upgrade or a matrix routing change, and for
troubleshooting a failed execution.

## Read-only (safe to run any time)

| Script | Purpose | Reads settings from `.env` |
|---|---|---|
| `inspect_support_groups` | Looks up every company / organization / group the matrix routes to on `CTM:Support Group` and reports whether exactly one Enabled record exists, with its `SGP...` ID. Run this after editing routing in the workbook and before the first live run of a changed group. Exit 0 = all resolved. | yes |
| `inspect_tms_task_fields TAS... --login X --name "Y"` | Prints every field on one existing `TMS:Task` record and marks the ones holding the given login / name. Used to confirm the person-assignee field names (`Assignee`, `Assigned To`). | yes |
| `inspect_person` | Fetches the Person records for the fixed MiSOC identities (API account, Change Manager, Change Coordinator) to confirm login IDs and Person IDs. | no (hard-coded defaults) |
| `inspect_change_metadata` | Dumps metadata for `CHG:ChangeInterface_Create` and `CHG:Infrastructure Change`. | no |
| `inspect_change_form_fields` | Probes which field names the change interface accepts. | no |
| `inspect_change_coordinator_values` | Shows the Change Coordinator values on recent interface entries (`ASCHG` / `ASLOGID`). | no |
| `inspect_existing_crq_routing` | Shows routing on existing MiSOC CRQs to compare against what the app produces. | no |
| `inspect_known_good_change_interface` | Prints a known-good interface entry field by field. | no |

## Write (create real records; explicit confirmation required)

| Script | Creates | Purpose |
|---|---|---|
| `validate_crq_routing` | One Draft CRQ | Proves the CRQ payload in `app/services/provisioning.py` still routes to the expected Change Manager, Coordinator and support group. |
| `validate_single_task` | One TAS under an existing CRQ | Proves the TAS payload and parent linkage. |

Both print exactly what they will create and stop unless you type the
confirmation they ask for. Record the identifiers they create in the
live test checklist.

## Notes

- The scripts marked "no" under settings use the same production URL
  and API username the application defaults to; they predate
  `config/settings.py` and were deliberately left as proven.
- Nothing here logs or stores the password. Output may include CRQ and
  TAS identifiers and routing values; it never includes the JWT.
- The offline tests in `tests/test_diagnostics.py` cover the helper
  functions of the two settings-aware scripts without network access.
