# Administrator guide

This guide is for whoever runs the service. It assumes Linux, Python
3.9 or newer, and an internal reverse proxy that performs single
sign-on. It is written so that a new administrator can take over
without talking to the previous one.

## 1. What you are responsible for

| Responsibility | Where it lives | Section |
|---|---|---|
| The running service (Gunicorn) | the host, a systemd unit | 3, 4 |
| Configuration and secrets | `.env` or the unit's environment | 3 |
| The lifecycle workbook | `MATRIX_PATH` | 6 |
| Who may execute in live mode | `AUTHORIZED_OPERATORS` | 5 |
| Execution records (the audit trail) | `EXECUTION_STORE_DIR` | 7 |
| The Helix API account password | the secret store | 8 |
| Upgrades | git tag + pip + restart | 9 |
| Monitoring | `/healthz` and the log | 10 |

## 2. Installation

```
sudo useradd --system --home /srv/misoc-provisioning --shell /usr/sbin/nologin misoc
sudo mkdir -p /srv/misoc-provisioning /var/lib/misoc-provisioning/executions
sudo chown -R misoc:misoc /srv/misoc-provisioning /var/lib/misoc-provisioning
sudo -u misoc git clone <repository url> /srv/misoc-provisioning
cd /srv/misoc-provisioning
sudo -u misoc python3 -m venv .venv
sudo -u misoc .venv/bin/pip install -r requirements.txt
```

`requirements.txt` is the production set (Flask, requests, openpyxl,
python-dotenv, gunicorn). `requirements-dev.txt` adds pytest and is only
needed to run the test suite.

Verify the install before configuring anything:

```
sudo -u misoc .venv/bin/python -m app.cli.plan --matrix config/misoc_lifecycle_matrix.xlsx \
    --lifecycle onboard --first Test --last User --username testu \
    --email testu@michigan.gov --manager "Test Manager"
```

It prints the plan from the committed workbook and exits 0 (valid) or 1
(validation failed; expected while the workbook has open review items).
Exit 2 means the workbook could not be read: fix that first.

## 3. Configuration

Configuration is environment variables only. Put them in
`/srv/misoc-provisioning/.env` (mode 600, owned by `misoc`) or in the
systemd unit. `.env.example` documents every variable; this is the
production checklist.

| Variable | Production value | Notes |
|---|---|---|
| `APP_ENV` | `production` | Turns on the safety checks: refuses to start without `SECRET_KEY`, with `FLASK_DEBUG`, or with TLS verification off while Helix is enabled; marks the session cookie `Secure`. |
| `SECRET_KEY` | `openssl rand -hex 32` | Signs the session cookie. Changing it logs everyone out and invalidates pending previews, which is harmless. Never reuse across environments. |
| `MATRIX_PATH` | absolute path to the workbook | See section 6. |
| `EXECUTION_STORE_DIR` | `/var/lib/misoc-provisioning/executions` | Persistent, backed up, shared by all workers. |
| `HELIX_ENABLED` | `true` | `false` for a training or staging instance. |
| `HELIX_BASE_URL` | `https://somremedy-restapi.fed.onbmc.com` | No trailing slash needed. |
| `HELIX_USERNAME` | `ircma` | The API account. |
| `HELIX_PASSWORD` | from the secret store, or omit | If omitted, operators type it on the confirmation panel. See section 8. |
| `HELIX_VERIFY_SSL` | `true` | Must be true in production live mode. |
| `TMS_ASSIGNEE_NAME_FIELD` | `Assignee` | Confirmed live 2026-09-29. |
| `TMS_ASSIGNEE_LOGIN_FIELD` | `Assigned To` | Confirmed live 2026-09-29. If either is unset, every plan containing a person-assigned task is blocked. |
| `AUTHORIZED_OPERATORS` | comma-separated logins | See section 5. |
| `OPERATOR_IDENTITY_HEADER` | header your proxy sets | Default `X-Remote-User`. |
| `TRUSTED_PROXY_IPS` | the proxy's address(es) | Strongly recommended. See section 4. |

Load order: the process environment wins over `.env`
(`load_dotenv(override=False)`).

To check what the service would see, run the dry-run CLI as the service
user from the install directory; it loads `.env` the same way.

## 4. Deployment behind the SSO proxy

There are two supported ways to run the service. Both put an
authenticating reverse proxy in front of Gunicorn; the application
never handles passwords itself.

- **Containers with Microsoft Entra ID sign-in (recommended when you
  have Entra).** `deploy/podman/` holds a Containerfile, a compose file
  and a step-by-step guide: oauth2-proxy signs users in with an Entra
  Enterprise App and passes the verified username to the app. See
  [deploy/podman/README.md](../deploy/podman/README.md). Sections 5 to
  11 of this guide still apply; where they say "restart the unit", use
  `podman compose up -d app`.
- **Gunicorn under systemd behind your existing SSO proxy**, described
  in the rest of this section.
- **No server at all: the workstation launcher.** `python launch.py`
  runs the application for one sitting on the operator's own machine
  and shuts down afterwards; identity is the workstation login. For
  small teams on managed workstations. See
  [LOCAL_LAUNCHER.md](LOCAL_LAUNCHER.md).

### Process

A systemd unit is the simplest reliable supervisor:

```
[Unit]
Description=MiSOC Provisioning
After=network.target

[Service]
User=misoc
Group=misoc
WorkingDirectory=/srv/misoc-provisioning
EnvironmentFile=/srv/misoc-provisioning/.env
ExecStart=/srv/misoc-provisioning/.venv/bin/gunicorn \
    --bind 127.0.0.1:8000 --workers 2 --threads 4 --timeout 300 \
    --access-logfile - --error-logfile - wsgi:app
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Why these numbers: a live execution holds one worker for the whole run
(CRQ creation, up to 12 seconds of InstanceId read-back retries, then
one call per task at up to 60 seconds each). Two workers with four
threads keep the UI responsive while an execution runs; the 300 second
timeout stops Gunicorn killing a long 30-task run. Do not set
`--workers 1` on a shared instance.

Bind to localhost only. Nothing but the proxy should reach Gunicorn.

### Proxy requirements

The application does not authenticate users itself. The proxy must:

1. Terminate TLS. The session cookie is marked `Secure` in production,
   so plain HTTP between browser and proxy breaks every POST with
   "form session expired".
2. Authenticate the user (SSO).
3. Pass the user's login to the application, either as `REMOTE_USER`
   in the WSGI environment (only possible when the proxy and app share
   a server, for example Apache + mod_wsgi, which this deployment does
   not use) or as the request header named by
   `OPERATOR_IDENTITY_HEADER`.
4. **Strip any copy of that header sent by the client.** Otherwise a
   user could claim any identity. Set `TRUSTED_PROXY_IPS` to the proxy's
   address as a second line of defence: the application then ignores
   the header unless the TCP peer is the proxy.
5. Forward `/healthz` for the load balancer; it is unauthenticated and
   reveals only the mode.

nginx example:

```
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Remote-User $sso_login;   # from your SSO module
    proxy_set_header X-Forwarded-Proto https;
}
```

The variable providing the login differs by SSO module; the important
part is that the header is *set* by the proxy, which replaces anything
the client sent.

### Verifying a deployment

1. `curl -s http://127.0.0.1:8000/healthz` returns
   `{"mode":"live","status":"ok"}` (or `offline`).
2. Open the site through the proxy as an authorized operator: the login
   appears top right and the badge says **Live · Production Helix**.
3. Preview a request: the red confirmation panel appears.
4. Open the site as a user **not** on the list: the preview shows
   *Execution not available* and the reason.
5. Run through `docs/LIVE_TEST_CHECKLIST.md` for anything not yet
   proven.

## 5. Managing operators

`AUTHORIZED_OPERATORS` is a comma-separated, case-insensitive list of
login names exactly as the proxy supplies them (check the top-right
corner of a page to see the form the proxy uses).

To add or remove an operator:

1. Edit `AUTHORIZED_OPERATORS` in `.env` (or the unit).
2. `sudo systemctl restart misoc-provisioning`.
3. Ask the person to open the site and preview a request; the
   confirmation panel appears for authorized logins only.

An empty list disables live execution for everyone, which is a safe
emergency switch that keeps preview and history available.

Every execution records the operator login in its JSON record and on
the result page; there is no separate audit log to maintain.

## 6. Maintaining the lifecycle workbook

The workbook is the source of truth for what gets created and where it
is routed. The application never defaults routing, so the workbook's
quality is the application's quality.

### Where it lives

`MATRIX_PATH`. Keep it under version control: the committed copy is
`config/misoc_lifecycle_matrix.xlsx`, and the deployment should point
at the checked-out file so that changes go through a pull request with
a reviewer. If the business insists on editing a copy elsewhere,
schedule a step that copies it into the repository.

### Making a change

1. Read `docs/MATRIX_SCHEMA.md` for the column meanings.
2. Edit the workbook in Excel. Common edits:
   - **Change a support group:** edit `support_company`,
     `support_organization`, `support_group` on the row. All three must
     match a single Enabled record in Helix.
   - **Assign a task to a person:** set `assignment_type` to `Person`,
     fill `assignee_name` and `assignee_login`, and keep the group
     columns filled (the person's group).
   - **Add a task:** add a row with a new unique `task_id`, the
     `lifecycle`, a `resource_key` (lower-case, underscores), the
     `task_name`, routing, and `enabled = Yes`. Set `sequence` to
     place it in the creation order.
   - **Retire a task:** set `enabled` to `No` rather than deleting the
     row, so history stays explainable.
   - **Close a review item:** set its `status` to `Resolved` once the
     question is answered in the Lifecycle sheet.
3. Save, then check it without touching Helix:
   ```
   .venv/bin/python -m app.cli.plan --matrix <path> --lifecycle onboard \
       --first Test --last User --username testu --email t@michigan.gov \
       --manager "M" 
   .venv/bin/python -m app.cli.plan --matrix <path> --lifecycle offboard ... 
   ```
   Both must print `Validation: PASS` (or only the errors you expect).
4. If any routing changed, verify it exists in Helix, read-only:
   ```
   .venv/bin/python -m scripts.diagnostics.inspect_support_groups --matrix <path>
   ```
   Every group must report `OK`.
5. Deploy the file. The running application notices the new
   modification time on the next request and reloads; no restart.
6. Preview a request in the UI and confirm the task list and routing
   are what you intended. In offline mode, run the simulation.

### What rejects a workbook outright

A missing Lifecycle sheet or a missing required column makes the whole
workbook unusable; the Home page shows *Unavailable* with the reason,
and previews return an error. Individual bad rows (no task text, an
invalid sequence) are reported on the Home page under *Rejected rows*
and block only their lifecycle.

## 7. Execution records and backups

Every execution writes `<EXECUTION_STORE_DIR>/<execution_id>.json`,
and every confirmation claims a token file under `tokens/`. These are
the audit trail and the recovery information after a partial failure.

- Back the directory up daily. The files are small (a few KB each).
- Never delete token files while the application is running; they are
  what stops a resubmitted form creating a second CRQ.
- To archive old records, move files older than your retention period
  elsewhere; History shows the newest 100 by file time.
- The files contain employee names, usernames, emails and manager names.
  Treat the directory as personal data.
- A file with no `finished_at` is a run that stopped mid-way. See the
  runbook.

To find the record for a CRQ from the shell:

```
grep -l '"crq_number": "CRQ000001234567"' /var/lib/misoc-provisioning/executions/*.json
```

## 8. The Helix API account password

The application signs in to Helix with `HELIX_USERNAME` and a password,
obtains a JWT, performs the run, and logs out. The password is never
written to disk, to logs, or to records.

Two ways to supply it:

- **Configured** (`HELIX_PASSWORD` in the environment). Operators never
  see a password field. Rotate by updating the secret and restarting.
- **Prompted** (unset). The confirmation panel shows a password field.
  Operators need the account password, which is a wider circle of
  people. Prefer the configured option.

When the password is rotated in Helix, update it before the next
execution; a stale password produces "Could not sign in to Helix" and
nothing is created.

## 9. Upgrading

1. Read the release notes or pull request description for the version.
2. `git fetch && git checkout <tag>` as the service user.
3. `.venv/bin/pip install -r requirements.txt`.
4. `.venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest -q`
   on the server or a staging copy. All tests must pass; they are
   offline and take seconds.
5. Compare `.env.example` with your `.env` for new variables.
6. `sudo systemctl restart misoc-provisioning`.
7. Run the deployment verification in section 4.

Roll back by checking out the previous tag and restarting. Execution
records are forward and backward compatible within a major version;
new fields are optional.

## 10. Monitoring and logs

- **Health:** `GET /healthz` returns 200 with the mode. Alert on
  non-200.
- **Log:** Gunicorn's stdout/stderr (journald). Application lines look
  like `event=task_created execution_id=... crq=CRQ... sequence=3
  task=TAS...`. Events worth alerting on:

| Event | Meaning |
|---|---|
| `matrix_unavailable` | The workbook cannot be loaded. Nothing can be planned. |
| `execution_denied` | A live execution was refused for authorization reasons. Repeated hits mean a misconfigured proxy or someone probing. |
| `helix_login_failed` | Wrong password or Helix unreachable. |
| `crq_failed` | Helix rejected a CRQ. |
| `task_failed` | A task failed; the run stopped; a partial result exists. |
| `execution_record_failed` | The record could not be written after a run. Identifiers were shown to the operator; find them in the log. |
| `debug_mode_refused` | Someone started the app in debug mode in production. |
| `unhandled_error` | A bug; the traceback follows. |

Passwords and tokens never appear in the log; `log_event` redacts any
field with those names.

## 11. Decommissioning

1. Set `AUTHORIZED_OPERATORS` empty and restart, so no live executions
   can start while you work.
2. Export `EXECUTION_STORE_DIR` to the records archive.
3. Stop and disable the unit; remove the proxy route.
4. Revoke or rotate the Helix API account password.
5. Keep the repository; it documents what was created and how.
