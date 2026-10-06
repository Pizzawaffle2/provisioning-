# Runbook

Symptom-first procedures for whoever is on call. Each entry says how to
confirm the cause, what the application has already done, and the
exact steps to recover. Nothing here requires reading code.

Conventions: `$STORE` is `EXECUTION_STORE_DIR`; commands run from the
install directory as the service user with the virtualenv active.

## Quick triage

| Symptom | Go to |
|---|---|
| Home page shows the matrix as *Unavailable* | R1 |
| Preview says *Blocked* with workbook rows | R2 |
| "Could not sign in to Helix" | R3 |
| Result: *Provisioning failed*, no CRQ | R4 |
| Result: *Provisioning failed*, CRQ shown | R5 |
| Result: *Provisioning partially completed* | R6 |
| Result: *Provisioning did not finish* | R7 |
| "Preview expired" or "Plan changed since preview" | R8 |
| Operator cannot execute: "not authorized" / "identified operator" | R9 |
| "Your form session expired" on every POST | R10 |
| Helix rejects a support group | R11 |
| Service will not start | R12 |
| Suspected duplicate CRQ | R13 |
| "Execution finished but could not be recorded" | R14 |

## R1. Matrix unavailable

**Confirm:** Home page card says *Unavailable* and shows the reason;
log has `event=matrix_unavailable`.

**Causes and fixes:**

- *MATRIX_PATH is not configured*: set it and restart.
- *Matrix workbook not found*: the path is wrong or the file was moved.
  Restore the file; no restart needed.
- *Could not open matrix workbook*: the file is not a valid `.xlsx`
  (half-written copy, wrong format, an Excel lock file). Re-save from
  Excel and copy again. Copy to a temporary name and `mv` into place so
  the application never sees a partial file.
- *has no task sheet named ...* or *is missing required column(s)*: the
  sheet was renamed or a column header changed. See
  `MATRIX_SCHEMA.md` for accepted names; restore the header.

**Verify:** reload Home; run the dry-run CLI against the file.

## R2. Plan blocked by workbook problems

**Confirm:** the red panel names `Lifecycle!row N`, `Review!row N`, or a
task ID.

**Fix:** these are data problems, not application problems. Hand the
exact lines to the workbook owner. Typical resolutions:

| Message | Resolution in the workbook |
|---|---|
| `support_group is marked unresolved` | Replace `TBD` with the real group, confirm with `inspect_support_groups`. |
| `queue assignment is missing support_organization` | Fill the blank cell. |
| `person assignment is missing assignee_login` | Enter the Helix login of the assignee. |
| `open Review item (Review!row N)` | Answer the question, then set the Review row's status to `Resolved`. |
| `applicability is unresolved` | Set `Always` or `Selected`. |
| `Duplicate task for ...` | Two enabled rows with the same resource and task text; disable one. |
| `Matrix row rejected - ...` | Fix the named cell (invalid lifecycle, sequence, enabled or applicability value). |
| `person assignment ... cannot be executed: the TMS:Task individual-assignee fields have not been ... configured` | Not a workbook problem: set `TMS_ASSIGNEE_NAME_FIELD=Assignee` and `TMS_ASSIGNEE_LOGIN_FIELD="Assigned To"` and restart. |

**Verify:** preview again (the workbook reloads automatically).

## R3. Could not sign in to Helix

**What happened:** the login call failed before anything was created.
The submission token was released, so the operator can retry the same
preview. Log: `event=helix_login_failed error=RuntimeError`.

**Diagnose:** open *Technical details* on the error page. It shows the
HTTP status and response from `/api/jwt/login`.

- 401 / "authentication failed": wrong password. If `HELIX_PASSWORD` is
  configured, rotate it; if prompted, the operator mistyped it.
- Connection error / timeout: the server cannot reach
  `HELIX_BASE_URL`. Check egress, DNS, proxy settings for the `misoc`
  user.
- TLS error: a certificate problem. Do **not** set
  `HELIX_VERIFY_SSL=false` in production (it is refused). Fix the CA
  bundle on the host.

**Verify:** the operator presses the execute button again.

## R4. Failed, no CRQ created

**What happened:** one of two different things. The *Errors* card
(open *Technical details*) tells you which, and they are recovered
differently.

- **Case A, Helix rejected the request.** The error starts
  `Change Request creation failed` with an HTTP status and the AR error
  text. The POST was refused. Nothing exists in Helix.
- **Case B, the interface entry was created but no number came back.**
  The error says `Change interface entry was created, but ...` (no
  `Location` header, the interface record could not be retrieved, or
  `an Infrastructure Change ID was not populated` after ten reads). The
  POST **succeeded** and Helix's asynchronous workflow was started. A
  CRQ may already exist, or may appear shortly, even though the
  application never received its number. Treat this as *unknown*, never
  as *nothing was created*. It has not been observed in production.

**Diagnose (case A):** the AR error text and the payload sent are in the
technical details. Common causes: a routing value changed on the Helix
side (a support group renamed), a field the interface no longer
accepts, the API account lost permissions.

**Recover (case A):** address the AR error. If the fixed values in
`app/services/provisioning.py` are implicated (Change Manager,
Coordinator, group), that is a code change; see the developer guide.
Validate with `scripts.diagnostics.validate_crq_routing` before
reopening live execution. Then the operator previews and executes
again. No duplicate risk: the request was refused.

**Recover (case B):** do **not** let the operator run the request again
until the interface entry is reconciled.

1. In Helix, search `CHG:Infrastructure Change` for a Change Request
   whose summary matches the plan (`MiSOC onboard - Jane Doe`) created
   at or after the record's `started_at`. The technical details include
   the interface entry URL; the Helix team can look the entry up
   directly and see whether workflow produced a CRQ.
2. If a CRQ exists, continue with **R5** (it exists with no tasks):
   add the tasks by hand against it, or cancel it, before anything
   else.
3. Only when the Helix team confirms that no CRQ resulted and none will
   may the operator preview and execute again.

## R5. Failed, CRQ shown

**What happened:** the CRQ was created and its number recorded, but
reading it back (to obtain the `InstanceId` tasks need) failed or the
`InstanceId` was still empty after 6 attempts over about 12 seconds. No
tasks were created.

**Recover:**

1. Open the CRQ in Helix. It exists in Draft.
2. Either create the tasks by hand against it (titles are on the
   result page; for each task's full notes and routing, preview the
   same request again in the application and read *Task notes* and
   *Routed to*, then leave the preview without executing), or, if the
   read-back failure was transient and the CRQ should not be used,
   cancel the CRQ in Helix and let the operator run the request again.
3. Do not run the request again without first deciding what happens to
   the existing CRQ; the application cannot attach tasks to an existing
   CRQ.

**Follow up:** if this recurs, Helix's assignment workflow is slower
than the read-back allows. The retry count and delay are constructor
arguments of `RealHelixClient` (`change_retrieval_attempts=6`,
`change_retrieval_delay=2.0`); raising them is a one-line change in
`default_client_factory` in `app/webapp.py`.

## R6. Partially completed

**What happened:** the CRQ and N tasks exist. Task N+1 failed; tasks
after it were not attempted. The run stopped by design; nothing was
retried or rolled back. Log: `event=task_failed ... sequence=N+1`.

**Recover:**

1. Open the result page (History if the operator closed it). Note the
   CRQ and every TAS listed as *Created*.
2. Read the failed task's error. Typical: an Assignee Group that Helix
   does not recognise (a workbook routing problem), a field length, a
   permission.
3. **Reconcile before creating anything.** Open the CRQ in Helix and
   compare its task list with the record. A task the record marks
   *Failed* may nevertheless exist in Helix: the executor marks a task
   failed when Helix accepted it but returned no `Task ID`, when the
   returned task was linked to a different parent (its TAS id is shown
   on the page), or when the request timed out after Helix had accepted
   it. Any TAS under the CRQ that the record does not list as *Created*
   is one of those cases; do not create it a second time. If a task
   was linked to the wrong parent, ask the Helix team to re-parent or
   cancel it.
4. Create only the tasks that are genuinely missing (the failed one if
   it is absent, and every *Not attempted* one) by hand under the same
   CRQ. Titles are on the result page. For each task's full notes and
   routing, preview the same request again in the application (same
   employee details, lifecycle and resources), read *Task notes* and
   *Routed to* for those tasks, and leave the preview without
   executing. The execution record and plain-text summary hold
   identifiers, titles, statuses and errors only; they do not hold the
   notes or routing.
5. Fix the root cause (workbook routing via R11, or escalate to the
   Helix team).
6. Tell the operator **not** to resubmit the request.

## R7. Did not finish

**What happened:** the worker died mid-run (restart, OOM, timeout). The
record was checkpointed before the first write, after the CRQ number,
and after every task, so it lists everything created up to the moment
it stopped.

**Recover:**

1. Check the log around the time for the cause (Gunicorn worker
   timeout, restart).
2. Open the CRQ in Helix and compare its tasks with the record. A task
   may exist in Helix that the record does not list if the process died
   between Helix accepting it and the checkpoint; the CRQ's task list
   in Helix is authoritative.
3. Complete the missing tasks by hand as in R6.
4. If the cause was the Gunicorn timeout, raise `--timeout`.

## R8. Preview expired / plan changed

**Preview expired:** the browser session no longer holds the preview
(browser restarted, cookie cleared, secret key rotated, or the preview
was already executed). Preview again. Not an incident.

**Plan changed since preview:** the workbook was modified between
preview and execute, or the posted form was altered. Preview again and
review the new plan. If this happens with no workbook change, someone
is editing the form in the browser; the application refused correctly.

## R9. Operator cannot execute in live mode

| Message | Cause | Fix |
|---|---|---|
| *no AUTHORIZED_OPERATORS are configured* | The list is empty. | Set it and restart. |
| *requires an identified operator* | No login reached the app. | The proxy is not setting the header / `REMOTE_USER`, or `TRUSTED_PROXY_IPS` is set and the request did not come from a listed address. Check the proxy config and the address Gunicorn sees. |
| *Operator "x" is not authorized* | Login not in the list, or spelled differently from what the proxy sends. | Add the login exactly as shown top right. |

Log: `event=execution_denied operator=...` on each refused execute.

## R10. Form session expired on every POST

**Cause:** the session cookie is not coming back. In production the
cookie is `Secure`, so the browser only sends it over HTTPS; a proxy
serving HTTP, or a proxy on one hostname and the app on another, drops
it. Also check the proxy forwards `Cookie` headers.

**Fix:** serve over HTTPS end to end at the browser; use one hostname.

## R11. Helix rejects a support group

**Confirm:** a task failed with an AR error about the Assignee Group,
or `inspect_support_groups` reports NOT FOUND / NOT ENABLED / MULTIPLE.

**Fix:**

```
python -m scripts.diagnostics.inspect_support_groups
```

For each group not reported `OK`, the script prints groups with a
similar name and the company / organization Helix actually has them
under. Correct the workbook row to match exactly, re-run until every
group is `OK`.

## R12. Service will not start

Check `journalctl -u misoc-provisioning`. Startup errors are explicit:

| Error | Fix |
|---|---|
| `SECRET_KEY must be set when APP_ENV=production` | Set it. |
| `FLASK_DEBUG must not be enabled when APP_ENV=production` | Unset `FLASK_DEBUG`. |
| `HELIX_VERIFY_SSL=false is not allowed in production with HELIX_ENABLED=true` | Set it to true and fix the certificate chain instead. |
| `ModuleNotFoundError` | The virtualenv is missing packages: `pip install -r requirements.txt`. |
| Permission denied on `EXECUTION_STORE_DIR` | `chown misoc:misoc` the directory. |

## R13. Suspected duplicate CRQ

The application prevents duplicates in three ways: a submission token
claimed on disk before the first Helix call, the per-session preview
binding, and the executor's own refusal to run a plan twice. A genuine
duplicate therefore means two separate requests were previewed and
executed.

**Confirm:** search the records:

```
grep -l '"user_full_name": "Jane Doe"' $STORE/*.json
```

Each file has its own `plan_id`, `operator` and `started_at`. Two files
with different `plan_id` values are two deliberate submissions.

**Fix:** cancel the surplus CRQ in Helix. Remind operators to check
History before resubmitting.

## R14. Execution finished but could not be recorded

**What happened:** the run completed but the final `store.save` failed
(disk full, permissions). The error page shows the plain-text summary
with every identifier, and the log has
`event=execution_record_failed execution_id=... crq=...`. The
checkpoints written during the run may still exist as a partial record.

**Recover:**

1. Save the identifiers from the error page or log.
2. Fix the storage problem.
3. If the partial record exists, it is accurate up to its last
   checkpoint; the summary from the error page is the complete truth.
   Store it alongside the records for the audit trail.
