# Live test checklist

Everything here needs a person with Helix access. Passing the offline
test suite and simulator runs does not show that any of these work in
production; items without a recorded result are still unproven.

Run with `HELIX_ENABLED=true`, a clearly labelled test user, and small
plans. Record every CRQ and TAS created. Every execution is also kept
under `EXECUTION_STORE_DIR` and shown on the History page.

## Before the first live run

- [ ] Set `MATRIX_PATH=config/misoc_lifecycle_matrix.xlsx`. Close or
      resolve its open Review items and fill in `assignee_login` for
      Person rows.
- [ ] Dry-run onboard and offboard for a test user with
      `python -m app.cli.plan ...`. Resolve every error in the workbook,
      not in code. Expect Review items to block their resources.
- [ ] Confirm the dry-run task count and order match what MiSOC expects
      for each lifecycle.

## Unproven behaviour to validate

1. **The proven CRQ path, now driven by the executor.** One onboard
   request with a single queue task routed to MCS Security Operations.
   Check Change Manager (nevait), Change Coordinator (belongan), ASGRPID
   SGP000000012217, Draft status, and that the TAS RootRequestID and
   RootRequestInstanceID match the CRQ.
   `scripts/diagnostics/validate_crq_routing.py` and
   `validate_single_task.py` remain available for comparison.
2. **Queue tasks routed to groups other than MCS Security Operations.**
   Only MCS Security Operations has been proven. For each distinct
   company / organization / group in the matrix, confirm Helix accepts
   it and resolves an Assignee Group ID. Start read-only with
   `python -m scripts.diagnostics.inspect_support_groups`, which looks
   every matrix group up on CTM:Support Group without creating tickets
   in other teams' queues.
   *Result 2026-09-29:* 11 of 13 groups found Enabled. The other two
   exist, Enabled, under a different organization than the matrix
   gave: CIS Enterprise Monitoring is under CTO (SGP000000000392),
   MiSAP Keylight under CIP (SGP000000009814). Correct the matrix and
   re-run to confirm 13 of 13.
3. **Person-assigned tasks.** The TMS:Task individual-assignee field
   names are not known. Identify them (read-only inspection of TMS:Task
   first: assign a task to a person by hand in Smart IT, then run
   `python -m scripts.diagnostics.inspect_tms_task_fields TAS... --login
   <login> --name "<full name>"`), set `TMS_ASSIGNEE_NAME_FIELD` and `TMS_ASSIGNEE_LOGIN_FIELD`,
   then create one person-assigned task and confirm the assignee
   resolves. Until then the planner blocks every person-assigned row.
   *Result 2026-09-29:* name field `Assignee`, login field
   `Assigned To`. Live task TAS000008806608 (CRQ000001220571) was
   created with both set; Helix resolved `Assignee Id` /
   `Assigned To ID` to the Person ID and kept the MCS Security
   Operations group. (`Assignee Id` holds the Person ID, not the
   login, so it is not the login field.)
4. **Multi-task CRQ.** One controlled onboarding request with the full
   task set. Check every TAS in Smart IT: order, sequence, notes,
   assignment, Staged status.
5. **Offboarding.** One controlled offboarding request, same checks.
6. **Task ID extraction.** Confirm the TMS:Task record read back through
   the Location header contains `Task ID`. The executor treats a
   missing Task ID as a failure and stops.
7. **Partial failure against live AR errors.** Trigger a real task
   rejection (for example an invalid group in a throwaway copy of the
   matrix). Confirm the result page lists the CRQ and the TAS IDs
   created, marks the failed task, and marks later tasks not attempted.
8. **Timing.** Confirm the default CRQ read-back retry (6 attempts,
   2 seconds apart) is long enough for InstanceId to appear under normal
   load.
9. **Field lengths.** Description is limited to 100 characters. Confirm
   the longest real TaskName and Notes from the matrix are accepted.
10. **Operator identity.** Put the app behind the internal SSO /
    reverse proxy, confirm it sets `REMOTE_USER` or the configured
    header, confirm it strips any client-supplied copy of that header
    (or set `TRUSTED_PROXY_IPS`), and set `AUTHORIZED_OPERATORS`.
    Confirm an unlisted user sees "not authorized" on the preview and
    gets a 403 on execute, and that the operator name appears on the
    result page and in the execution record.
11. **Deployment.** Gunicorn behind the internal DNS name over HTTPS,
    `APP_ENV=production`, a real `SECRET_KEY`, `HELIX_VERIFY_SSL=true`,
    and the execution-record directory on persistent storage shared by
    every worker. Confirm `/healthz` reports `"mode": "live"`.
12. **Recovery information.** After item 7, confirm the result page and
    History list the CRQ, every created TAS, the failed task's Helix
    error, and the tasks not attempted; and that previewing the same
    request again (without executing) shows the notes and routing
    someone finishing the request by hand would need.
