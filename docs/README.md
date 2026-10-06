# MiSOC Provisioning documentation

This directory is the complete handbook for the application. It is
written for people who did not build it and may never meet the people
who did. Start with the guide that matches your role.

| If you are... | Read | What it covers |
|---|---|---|
| An operator creating onboarding/offboarding requests | [OPERATOR_GUIDE.md](OPERATOR_GUIDE.md) | Using the web application step by step, reading every screen, what to do after a success, partial success or failure. |
| The administrator responsible for the running service | [ADMINISTRATOR_GUIDE.md](ADMINISTRATOR_GUIDE.md) | Installing, configuring, deploying behind the SSO proxy, adding operators, maintaining the lifecycle workbook, rotating the Helix password, backups, upgrades, monitoring, decommissioning. |
| On call when something goes wrong | [RUNBOOK.md](RUNBOOK.md) | Symptom-by-symptom diagnosis and recovery procedures, including partial Helix failures. |
| A developer changing the code | [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md) | Development environment, conventions, how to make the common kinds of change safely, testing, releasing. |
| A developer who needs to understand a specific module | [MODULE_REFERENCE.md](MODULE_REFERENCE.md) | The engineering behind every module under `app/` and `config/`: responsibilities, public functions, invariants, failure behaviour, tests, and how to change each one. |
| Anyone running a script | [SCRIPTS_REFERENCE.md](SCRIPTS_REFERENCE.md) | Every script in the repository (`wsgi.py`, the CLI, `scripts/`, `scripts/diagnostics/`): what it does, step-by-step usage, how to read its output, how to maintain, extend and fix it. |
| Deploying in containers with Entra ID sign-in | [../deploy/podman/README.md](../deploy/podman/README.md) | Containerfile, compose file, oauth2-proxy, step-by-step Entra Enterprise App registration, operating and troubleshooting. |
| Maintaining the lifecycle workbook | [MATRIX_SCHEMA.md](MATRIX_SCHEMA.md) | The exact workbook format the application reads. |
| Validating against production Helix | [LIVE_TEST_CHECKLIST.md](LIVE_TEST_CHECKLIST.md) | Which live behaviours have been proven, with the identifiers used, and which have not. |

The top-level [README.md](../README.md) is the short overview and quick
start. When the two disagree, the document in this directory is the
more detailed one; fix whichever is wrong.

## How to keep these documents accurate

Documentation that drifts from the code is worse than none. The rules
used while writing these are:

1. Every file, function, route, environment variable and log event
   named here exists in the repository at the time of writing. When you
   rename one, search `docs/` for the old name in the same change.
2. Behaviour is described from the code and the tests, not from
   memory. If you are unsure, read the module, then the test that
   covers it (each module reference names its tests).
3. Live Helix behaviour is only described as proven when
   `LIVE_TEST_CHECKLIST.md` records the identifier that proved it.
4. A pull request that changes behaviour updates the relevant guide in
   the same pull request. Reviewers should refuse one that does not.

## Terminology

| Term | Meaning |
|---|---|
| CRQ | A Helix Change Request (`CRQ000001234567`). One is created per provisioning request. |
| TAS | A Helix task (`TAS000001234567`), a child of the CRQ. One per applicable lifecycle task. |
| Lifecycle | `onboard` or `offboard`. The workbook has separate rows for each. |
| Lifecycle matrix / workbook | `config/misoc_lifecycle_matrix.xlsx`, the only source of task definitions and routing. |
| Resource | A system or item a task concerns (`adm_account`, `laptop`). Operators pick resources; the matrix maps them to tasks. |
| Plan | What would be written to Helix for a request, before anything is written. Shown on the preview page. |
| Fingerprint | A SHA-256 digest of a plan's content, used to prove the executed plan is the previewed one. |
| Execution record | The JSON file written during an execution, holding every identifier Helix returned. |
| Offline mode | `HELIX_ENABLED=false`. Executions use the built-in simulator. Nothing reaches Helix. |
| Live mode | `HELIX_ENABLED=true`. Executions create real CRQs and tasks. |
| Operator | The signed-in person using the application. Identity comes from the SSO proxy. |
| Queue assignment | A task routed to a support group (company / organization / group). |
| Person assignment | A task routed to a named individual, plus their group. |
