# From a fresh clone to a production service

The end-to-end workflow for standing this application up from nothing:
a person with a Linux machine clones the repository, proves it works
offline, gets the workbook and identity pieces ready, deploys it on an
internal host behind Microsoft Entra ID sign-in, validates it against
production Helix, and hands it over. Each phase says who does it, what
they need, the exact commands, and how to know the phase is done.

Expect two to four working days of elapsed time, most of it waiting on
other people (workbook answers, the Entra registration, a host and a
certificate). The hands-on work is a few hours.

## Who is involved

| Role | Needs | Phases |
|---|---|---|
| **Administrator** (you, or your successor) | A Linux machine, git, Python 3.9+, later Podman on the host | all |
| **Workbook owner** (MiSOC lead) | Excel, knowledge of who does what | 2 |
| **Entra administrator** | Rights to create an app registration and Enterprise App | 3 |
| **Helix API account owner** | The `ircma` password, Smart IT access to check and cancel test records | 2, 6 |
| **Operators** | A browser on the domain | 5, 6 |

## Phase 1: clone and prove it works offline

On any Linux machine with network access to GitHub (a laptop is fine).

```
sudo apt-get install -y git python3 python3-venv          # Debian/Ubuntu
# sudo dnf install -y git python3                            # RHEL/Fedora

git clone https://github.com/Pizzawaffle2/provisioning-.git misoc-provisioning
cd misoc-provisioning
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # defaults: offline mode, the real workbook
pytest -q                       # expect every test to pass in a few seconds
```

Plan a request from the real workbook without touching Helix:

```
python -m app.cli.plan --lifecycle onboard --first Test --last User \
    --username testu --email testu@michigan.gov --manager "Test Manager"
```

Today this prints the full task list and ends with `Validation: FAIL`
and a list of errors. That is expected: the workbook still has blanks
(Phase 2). Read the list; it is the to-do list for the workbook owner.

Start the web application in offline mode and walk through it:

```
flask --app wsgi run --debug        # http://127.0.0.1:5000
```

Open it in a browser. The badge reads **Offline · Simulation**. Start a
request, preview it, and run the simulation; the result is recorded in
History with placeholder identifiers. To see a clean run before the
workbook is fixed, point `MATRIX_PATH` at a synthetic workbook:

```
python -m scripts.make_sample_matrix var/sample_matrix.xlsx
MATRIX_PATH=var/sample_matrix.xlsx flask --app wsgi run --debug
```

**Done when:** tests pass, the offline UI runs end to end, and you have
the dry-run error list for the workbook owner.

## Phase 2: make the workbook executable

The application never guesses routing, so the workbook must be complete
before a live plan can run. All edits are in
`config/misoc_lifecycle_matrix.xlsx` (format: `MATRIX_SCHEMA.md`).

1. **Person logins.** Every `Person` row needs `assignee_login` (the
   Helix login of the assignee). Today all 31 person rows are blank.
   The names are Moniqua Rearick, Charlie Smith, Carl McKissack, Bobby
   Corser and Brendan Makidon; confirm each login with
   `python -m scripts.diagnostics.inspect_person` (edit
   `PERSON_IDS_TO_TEST` first; read-only, needs the Helix password).
2. **Review items.** The `Review` sheet has 20 open questions blocking
   16 task rows. Answer each in the `Lifecycle` sheet, then set the
   Review row's `status` to `Resolved`.
3. **The "MiSOC tools" rows** (ONB-001, OFF-001) have an unresolved
   assignment type. Decide the routing or set `enabled` to `No`.
4. **Two groups under the wrong organization.** CIS Enterprise
   Monitoring is under CTO in Helix, MiSAP Keylight under CIP. Correct
   `support_organization` on those rows.
5. **Verify every group exists in Helix** (read-only, needs the Helix
   password):
   ```
   python -m scripts.diagnostics.inspect_support_groups
   ```
   Every group must print `OK`; the final line must read `13 of 13`.
6. **Verify the plan is valid** for both lifecycles with the dry-run
   command from Phase 1. Both must end `Validation: PASS`.
7. **Commit the workbook** through a pull request so the change is
   reviewed and the history is kept.

**Done when:** both dry runs pass and every group resolves in Helix.

## Phase 3: register the application in Entra ID

Done by the Entra administrator, in parallel with Phase 2. Full detail
with screenshots-level steps is in `deploy/podman/README.md`, steps 1
to 4. In short:

1. Decide the service hostname, for example
   `provisioning.example.michigan.gov`, and request DNS for it pointing
   at the host from Phase 4.
2. **App registrations → New registration**: single tenant, Web
   redirect URI `https://<hostname>/oauth2/callback`.
3. **Certificates & secrets**: new client secret; copy the value now
   and put an expiry reminder in the team calendar.
4. **Enterprise applications → Properties**: Assignment required = Yes.
   **Users and groups**: assign the MiSOC operators group.
5. Hand the administrator: tenant ID, application (client) ID, client
   secret value, and the group's object ID.

**Done when:** a member of the assigned group can reach the Microsoft
sign-in for the app (it will fail to redirect until Phase 4, which is
fine).

## Phase 4: deploy on the internal host

A Linux VM on the internal network, reachable only from the domain or
VPN. Rootless Podman is the default path; see the port note below.

```
# as root: packages and the service user
sudo apt-get install -y podman podman-compose git          # or dnf
sudo useradd --create-home --shell /bin/bash misoc
sudo loginctl enable-linger misoc                           # containers survive logout

# as misoc
sudo -iu misoc
git clone https://github.com/Pizzawaffle2/provisioning-.git
cd provisioning-/deploy/podman
cp app.env.example app.env
cp oauth2-proxy.env.example oauth2-proxy.env
chmod 600 app.env oauth2-proxy.env
```

Edit `app.env`:

| Variable | Value |
|---|---|
| `APP_ENV` | `production` |
| `SECRET_KEY` | output of `openssl rand -hex 32` |
| `HELIX_ENABLED` | `false` for now (Phase 5 runs offline first) |
| `HELIX_PASSWORD` | from the secret store, or omit to prompt operators |
| `TMS_ASSIGNEE_NAME_FIELD` / `TMS_ASSIGNEE_LOGIN_FIELD` | `Assignee` / `Assigned To` |
| `AUTHORIZED_OPERATORS` | the operators' UPNs, e.g. `first.last@michigan.gov` |

Edit `oauth2-proxy.env` with the values from Phase 3, the redirect URL,
a cookie secret (`python3 -c "import secrets,base64;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"`),
`OAUTH2_PROXY_EMAIL_DOMAINS=michigan.gov` and, optionally,
`OAUTH2_PROXY_ALLOWED_GROUPS=<group object id>`.

Certificate:

```
mkdir -p tls
# copy fullchain.pem and privkey.pem for the hostname into tls/
chmod 600 tls/privkey.pem
podman unshare chown 65532:65532 tls/privkey.pem tls/fullchain.pem
```

Port 443 under rootless Podman: pick one and do it once.

```
# Option A: allow unprivileged binding of 443 (as root)
echo 'net.ipv4.ip_unprivileged_port_start=443' | sudo tee /etc/sysctl.d/90-podman-443.conf
sudo sysctl --system
# Option B: publish 8443 instead; then every URL and the Entra redirect URI include :8443
echo 'PUBLISHED_PORT=8443' > .env
```

Build and start:

```
podman compose build
podman compose up -d
podman compose ps                 # app should become "healthy"
curl -sk https://localhost/healthz # {"mode":"offline","status":"ok"}
```

Make it start on boot (rootless):

```
podman generate systemd --new --files --name misoc-provisioning_app misoc-provisioning_auth 2>/dev/null \
  || echo "use: systemctl --user enable podman-restart.service"
systemctl --user enable podman-restart.service
```

(Newer Podman versions prefer Quadlet units; `podman-restart.service`
restarts containers marked `restart: unless-stopped`, which these are.)

**Done when:** `https://<hostname>/` sends you to Microsoft, back to the
application with your name top-right, and the badge reads **Offline ·
Simulation**. A user outside the assigned group is refused by Entra.

## Phase 5: run offline on the real host first

Leave `HELIX_ENABLED=false` for a few days.

- Operators sign in, create requests, preview and run simulations. They
  learn the screens with no risk.
- Confirm the workbook changes from Phase 2 produce the expected task
  lists: preview an onboarding and an offboarding and read every row.
- Confirm History fills, the records volume persists across
  `podman compose restart app`, and backups capture it:
  `podman volume export podman_executions > executions.tar`.
- Expect every signed-in user, authorized or not, to see the simulation
  panel. `AUTHORIZED_OPERATORS` is only enforced in live mode; in
  offline mode nothing can reach Helix, so the application lets anyone
  practise. The authorization check itself is verified in Phase 6.

**Done when:** operators are comfortable and the task lists are
agreed correct.

## Phase 6: go live and validate against Helix

1. Set `HELIX_ENABLED=true` in `app.env`; `podman compose up -d app`.
   The badge turns red: **Live · Production Helix**.
2. Before creating anything, verify authorization now that it is
   enforced: a signed-in user who is **not** in `AUTHORIZED_OPERATORS`
   previews a request and sees *Execution not available* naming their
   UPN; an authorized operator sees the red **Create in production
   Helix** panel. If the authorized operator is refused, compare the
   UPN shown top-right with the value in `app.env`.
3. Work through `LIVE_TEST_CHECKLIST.md` with a clearly labelled test
   user and small plans, recording every CRQ and TAS created. In
   order: one single-task onboarding to MCS Security Operations; an
   onboarding touching each distinct group; one person-assigned task;
   a full onboarding; a full offboarding; one deliberately failed task
   (a throwaway copy of the workbook with a bad group) to see the
   partial-failure page and its *Tasks to complete by hand* section.
4. Cancel the test CRQs in Helix afterwards.
5. Record results in the checklist and commit it.

**Done when:** every checklist item has a recorded result and the
first real request has been executed by an operator.

## Phase 7: hand over

- Import `docs/bookstack/misoc-provisioning-bookstack.zip` into
  BookStack (**Books → Import**) and link it from the team's landing
  page.
- Put three reminders in the team calendar: Entra client secret
  expiry, certificate renewal, Helix API password rotation.
- Schedule the records backup (the `executions` volume) with the
  existing backup tooling.
- Write down, in the team's runbook of record, the service hostname,
  the host, the service user, where `app.env` lives, and that
  `ADMINISTRATOR_GUIDE.md` and `RUNBOOK.md` are the procedures.
- Give at least one other person the administrator role in Entra for
  the app and access to the host.

## Keeping it running

| When | Do |
|---|---|
| Workbook changes | Edit, dry-run both lifecycles, run `inspect_support_groups` if routing changed, pull request, `git pull` on the host. No restart. |
| New operator | Add UPN to `AUTHORIZED_OPERATORS`, `podman compose up -d app`. Also assign them to the Entra group. |
| Application update | `git pull`, `podman compose build`, `podman compose up -d`, then the Phase 4 "done when" checks. Run `pytest` on a workstation first. |
| Something failed | `RUNBOOK.md` by symptom; `COMMANDS.md` for the commands. |
| Documentation change | Edit Markdown, `python -m scripts.build_bookstack_export`, commit, re-import the ZIP. |

## Alternative: no server at all

If the team is small and every operator has a managed workstation,
`LOCAL_LAUNCHER.md` describes running the application for one sitting
on the operator's own machine with `python launch.py`: no host, no
proxy, no Entra registration; the workstation login is the operator.
Phases 1, 2, 6 and 7 still apply; Phases 3 to 5 are replaced by
configuring `.env` on each workstation.

## Alternative: no containers

If Podman is not an option, `ADMINISTRATOR_GUIDE.md` section 4
describes the same service under systemd with Gunicorn behind the
organization's existing SSO reverse proxy. Phases 1, 2, 3, 5, 6 and 7
are unchanged; only Phase 4 differs.
