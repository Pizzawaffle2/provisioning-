# Configuration variables reference

Every environment variable the application reads, in one place. The
application reads configuration only through `config/settings.py`
(`Settings.from_env`), so this list is complete: if a variable is not
here, nothing reads it.

How values are loaded: the process environment first, then `.env` in
the repository root for anything not already set (`load_dotenv(override=False)`).
In the container deployment, `deploy/podman/app.env` plays the role of
`.env` and a few variables are fixed by the image and compose file (noted
below). Relative paths resolve against the repository root. Booleans
accept `1`, `true`, `yes`, `on` (case-insensitive); anything else is
false.

## Application

| Variable | Default | Type | Effect | Change safely |
|---|---|---|---|---|
| `APP_ENV` | `development` | `development` / `production` | `production` turns on the safety checks: the process refuses to start without `SECRET_KEY`, with `FLASK_DEBUG` set, or with `HELIX_VERIFY_SSL=false` while Helix is enabled; the session cookie is marked `Secure`; debug mode at runtime is refused per request. Shown in the page footer. | Set to `production` on every real deployment. Never leave a live-mode instance in `development`. |
| `SECRET_KEY` | `dev-only-not-secret` (development only) | string | Signs the session cookie that carries the CSRF token and the pending previews. | Generate with `openssl rand -hex 32`. Rotating it signs everyone out and invalidates pending previews, which is harmless. Use a different value per environment. |
| `FLASK_DEBUG` | unset | boolean | Flask's own debug flag. Refused in production. | Only on a developer machine. |
| `MATRIX_PATH` | unset | path | The lifecycle workbook. Unset means nothing can be planned; the Home page says so. Reloaded automatically when the file's modification time changes. | Point at the checked-out `config/misoc_lifecycle_matrix.xlsx`. In the container it is fixed to `/app/config/misoc_lifecycle_matrix.xlsx` and the file is bind-mounted. |
| `EXECUTION_STORE_DIR` | `var/executions` | path | Where execution records (`<id>.json`) and submission tokens (`tokens/`) are written. Must be writable by the service user and shared by all Gunicorn workers. | Put on persistent, backed-up storage. In the container it is fixed to `/data/executions` on the `executions` volume. |

## Helix

| Variable | Default | Type | Effect | Change safely |
|---|---|---|---|---|
| `HELIX_ENABLED` | `false` | boolean | `false`: offline mode, executions use the built-in simulator, nothing reaches Helix, no operator identity needed. `true`: live mode, real CRQs and tasks, authorized operators only. The badge, banner, confirmation panel and `/healthz` all reflect it. | Flip only with a restart and only after `AUTHORIZED_OPERATORS` and the proxy identity are confirmed working. |
| `HELIX_BASE_URL` | `https://somremedy-restapi.fed.onbmc.com` | URL | Base of the AR REST API. A trailing slash is removed. | Change only if BMC moves the tenant. The diagnostics scripts that hard-code the URL need editing too. |
| `HELIX_USERNAME` | `ircma` | string | The API account used to sign in. It is also the Submitter on tasks and the Customer on the CRQ (from fixed values in `app/services/provisioning.py`, not from this variable). | Changing the account means re-validating the CRQ payload live, because the customer fields are fixed to the `ircma` person. |
| `HELIX_PASSWORD` | unset | secret | If set, used for every live sign-in and operators see no password field. If unset, the confirmation panel asks for it per execution; it is used once and not kept. | Prefer setting it from the secret store. Never commit it. Never log it. Rotate by updating the secret and restarting. |
| `HELIX_VERIFY_SSL` | `true` | boolean | TLS certificate verification for Helix calls. | Keep `true`. Production refuses `false` with Helix enabled. Fix the CA bundle instead. |
| `TMS_ASSIGNEE_NAME_FIELD` | unset | string | The `TMS:Task` field that takes an individual assignee's full name. Confirmed live 2026-09-29 as `Assignee`. | Set both this and the login field, or neither. While unset, any plan containing a person-assigned task is blocked with an explanatory error. |
| `TMS_ASSIGNEE_LOGIN_FIELD` | unset | string | The `TMS:Task` field that takes the assignee's login. Confirmed live as `Assigned To`. | As above. Re-confirm with `scripts.diagnostics.inspect_tms_task_fields` after a Helix upgrade. |

## Operators and identity

| Variable | Default | Type | Effect | Change safely |
|---|---|---|---|---|
| `AUTHORIZED_OPERATORS` | empty | comma-separated logins | Who may execute in live mode. Compared case-insensitively against the operator identity. Empty means nobody can execute live (preview and history still work), which is the emergency switch. | Use the exact form the proxy supplies; it is shown top-right on every page. With Entra ID through oauth2-proxy that is the user principal name (`first.last@michigan.gov`). Restart (or `podman compose up -d app`) after changing. |
| `OPERATOR_IDENTITY_HEADER` | `X-Remote-User` | header name | Request header the SSO proxy sets with the operator login. Consulted only when `REMOTE_USER` is absent from the WSGI environment. | Must match the proxy exactly. The compose deployment fixes it to `X-Forwarded-Preferred-Username`. |
| `TRUSTED_PROXY_IPS` | empty | comma-separated IPs | If set, the identity header is honoured only when the request's peer address is in the list. If empty, the header is trusted from anywhere, so the proxy must strip client-supplied copies. | Set to the proxy's address in the systemd deployment. Not needed in the compose deployment because the app port is not published. |

## Variables the application does not read

These appear in deployment files but belong to other components:

| Variable | Belongs to | Where |
|---|---|---|
| `OAUTH2_PROXY_*` | oauth2-proxy | `deploy/podman/compose.yaml`, `deploy/podman/oauth2-proxy.env` |
| `PUBLISHED_PORT` | the compose file (host port for the auth container) | `deploy/podman/.env` |
| `PYTHONUNBUFFERED`, `PIP_*` | the container image build | `Containerfile` |

## Fixed values that are not variables

The following are deliberately **not** configurable, because they were
validated against production record by record and live in
`app/services/provisioning.py`: the DTMB company name, the MiSOC
support organization and group (`CIP` / `MCS Security Operations`,
`SGP000000012217`), the API customer person, the Change Manager
(`nevait`) and Change Coordinator (`belongan`) with their Person IDs,
the CRQ classification (Impact, Urgency, Risk Level, Change Type,
Timing, Draft status), and the 100-character Description limit.
Changing any of them is a code change that requires a live validation
run; see the developer guide.

## Checking what the running service sees

```
# systemd deployment: the environment the unit passes
sudo systemctl show misoc-provisioning -p Environment -p EnvironmentFiles

# container deployment: the app container's environment (secrets included; be careful where you run this)
podman compose exec app env | sort

# either: what Settings resolves to, without secrets
cd /srv/misoc-provisioning && .venv/bin/python -c "from config.settings import Settings, load_dotenv_if_present; load_dotenv_if_present(); print(Settings.from_env())"
```

`Settings.__repr__` hides `secret_key` and `helix_password`, so the last
command is safe to paste into a ticket.
