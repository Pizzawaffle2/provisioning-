# Troubleshooting command reference

Copy-and-paste commands for diagnosing the service, grouped by what
you are trying to find out. Each command says what it tells you and
what to do with the answer. Nothing here writes to Helix.

Conventions: `$APP` is the install directory (`/srv/misoc-provisioning`
for systemd, the repository checkout for compose), `$STORE` is
`EXECUTION_STORE_DIR`. Commands prefixed `podman compose` run from
`deploy/podman/`. Replace `podman` with `docker` if that is what you use.

## Is it up?

```
# Health endpoint through the proxy (no sign-in needed). Expect {"mode":"live","status":"ok"}.
curl -sS https://provisioning.example.michigan.gov/healthz

# Health endpoint on the host, bypassing the proxy (systemd deployment).
curl -sS http://127.0.0.1:8000/healthz

# Service state (systemd).
sudo systemctl status misoc-provisioning
sudo journalctl -u misoc-provisioning -n 100 --no-pager

# Container state (compose). "healthy" on app means /healthz answered.
podman compose ps
podman compose logs --tail=100 app
podman compose logs --tail=100 auth
```

If `/healthz` answers but pages do not, the problem is in front of the
app: the proxy, TLS or sign-in. If `/healthz` does not answer, read the
service log; startup refusals are explicit (`SettingsError: ...`).

## Why will it not start?

```
# Show the exact startup error (systemd).
sudo journalctl -u misoc-provisioning -b --no-pager | grep -E "SettingsError|Error|Traceback" | tail -20

# Reproduce the settings parse by hand, as the service user, in the install directory.
sudo -u misoc bash -c 'cd $APP && .venv/bin/python -c "from config.settings import Settings, load_dotenv_if_present; load_dotenv_if_present(); print(Settings.from_env())"'

# Check the record directory is writable by the service user.
sudo -u misoc touch $STORE/.write-test && sudo -u misoc rm $STORE/.write-test && echo writable
```

Startup refusals and their fixes are in `RUNBOOK.md`, R12.

## Is the workbook loadable, and what would a request produce?

```
cd $APP && . .venv/bin/activate

# Load the workbook and plan an onboarding without touching Helix. Exit 0 valid, 1 validation failed, 2 unreadable.
python -m app.cli.plan --matrix config/misoc_lifecycle_matrix.xlsx --lifecycle onboard \
  --first Test --last User --username testu --email testu@michigan.gov --manager "Test Manager"

# Same for offboarding.
python -m app.cli.plan --matrix config/misoc_lifecycle_matrix.xlsx --lifecycle offboard \
  --first Test --last User --username testu --email testu@michigan.gov --manager "Test Manager"

# Only specific resources, and run the simulator afterwards.
python -m app.cli.plan --matrix config/misoc_lifecycle_matrix.xlsx --lifecycle onboard \
  --first Test --last User --username testu --email testu@michigan.gov --manager "M" \
  --tools adm_account,laptop --execute-fake

# Check a candidate workbook before deploying it (exit code only).
python -m app.cli.plan --matrix /path/to/new.xlsx --lifecycle onboard --first T --last U \
  --username tu --email tu@michigan.gov --manager M > /dev/null; echo "exit $?"
```

Every error line names the workbook sheet and row. Fix the workbook,
not the code.

## Which Helix groups does the workbook route to, and do they exist?

```
# Read-only: looks each company/organization/group up on CTM:Support Group. Prompts for the password unless HELIX_PASSWORD is set.
python -m scripts.diagnostics.inspect_support_groups
python -m scripts.diagnostics.inspect_support_groups --matrix /path/to/new.xlsx
```

Every group must print `OK`. For `NOT FOUND`, the script lists groups
with similar names and where Helix actually has them.

## Finding an execution

```
# Newest records first, with status, employee and CRQ.
ls -t $STORE/*.json | head -20 | xargs -I{} sh -c 'python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(d[\"started_at\"], d[\"status\"], d[\"user_full_name\"], d.get(\"crq_number\"), d[\"execution_id\"])" {}'

# The record for a CRQ.
grep -l '"crq_number": "CRQ000001234567"' $STORE/*.json

# Every record for an employee.
grep -l '"user_full_name": "Jane Doe"' $STORE/*.json

# Records that did not finish (no finished_at).
grep -L '"finished_at": "' $STORE/*.json

# Pretty-print one record.
python3 -m json.tool $STORE/<execution_id>.json

# In the container deployment, the volume is inside the app container:
podman compose exec app ls -t /data/executions
podman compose exec app cat /data/executions/<execution_id>.json
```

The same information is on the History page and the result page
(`/result/<execution_id>`); the plain-text summary there lists the
tasks still to be created by hand, with their routing and notes.

## Following an execution in the log

```
# Everything about one execution.
sudo journalctl -u misoc-provisioning --no-pager | grep 'execution_id=<execution_id>'
podman compose logs app | grep 'execution_id=<execution_id>'

# All failures today.
sudo journalctl -u misoc-provisioning --since today --no-pager | grep -E 'event=(crq_failed|task_failed|helix_login_failed|execution_record_failed|unhandled_error)'

# Who was refused live execution, and why (operator name is in the line).
sudo journalctl -u misoc-provisioning --no-pager | grep 'event=execution_denied'

# Sign-ins and denials at the Entra proxy (compose deployment).
podman compose logs auth | grep -Ei 'authenticated|403|error'
```

Event names and meanings are listed in `ADMINISTRATOR_GUIDE.md`,
section 10. Passwords and tokens never appear in the log.

## Identity and authorization

```
# What identity the app sees for a request (systemd deployment, run on the host; replace the header with yours).
curl -sS -H 'X-Remote-User: someone' http://127.0.0.1:8000/ | grep -o 'class="operator"[^<]*<'

# The operators currently allowed (systemd).
sudo grep AUTHORIZED_OPERATORS $APP/.env
# (compose)
grep AUTHORIZED_OPERATORS deploy/podman/app.env
```

The top-right corner of any page shows the identity exactly as the
proxy supplies it; `AUTHORIZED_OPERATORS` must use that form.

## Helix connectivity

```
# Can the host reach Helix at all? Expect an HTTP status line, not a connection error.
curl -sS -o /dev/null -w '%{http_code}\n' https://somremedy-restapi.fed.onbmc.com/api/jwt/login

# From inside the app container.
podman compose exec app python -c "import urllib.request; print(urllib.request.urlopen('https://somremedy-restapi.fed.onbmc.com/api/jwt/login', timeout=10).status)" 2>&1 | tail -1
```

A `405` or `400` from the login URL is fine (it expects a POST); a
timeout or TLS error is the problem.

## Re-validating Helix behaviour (creates real records)

```
# Creates one Draft test CRQ and checks its routing. Type CREATE-PROD when asked.
python -m scripts.diagnostics.validate_crq_routing

# Creates one test TAS under the CRQ named at the top of the script. Type CREATE-TASK-PROD when asked.
python -m scripts.diagnostics.validate_single_task

# Read-only: confirm the person-assignee field names on an existing task you assigned by hand.
python -m scripts.diagnostics.inspect_tms_task_fields TAS000008806608 --login rearickm --name "Moniqua Rearick"
```

Record every identifier created in `LIVE_TEST_CHECKLIST.md` and cancel
test CRQs in Helix afterwards.

## Tests and code health

```
cd $APP && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q                 # whole suite, offline, seconds
python -m pytest -q tests/test_webapp.py -k execute
python -m pyflakes app config scripts tests wsgi.py
```

All tests must pass before deploying a new version.

## Containers

```
cd deploy/podman
podman compose build                 # rebuild the app image after a code update
podman compose up -d                 # start or apply configuration changes
podman compose up -d app             # recreate only the app (after app.env changes)
podman compose restart auth          # after replacing the TLS certificate
podman compose down                  # stop (records stay in the volume)
podman volume ls | grep executions   # find the records volume
podman volume export <volume> > executions-$(date +%F).tar   # back it up
```

## Regenerating the documentation book

```
cd $APP && . .venv/bin/activate
python -m scripts.build_bookstack_export            # writes docs/bookstack/misoc-provisioning-bookstack.zip
```

Import the ZIP in BookStack (Shelves or Books, Import). The script
also refreshes `docs/CODE_INDEX.md` from the source code.
