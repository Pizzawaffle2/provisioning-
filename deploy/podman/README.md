# Running in containers with Microsoft Entra ID sign-in

This directory runs the application under Podman (or Docker) with
Microsoft Entra ID providing sign-in, so that only people in your
tenant, and only those you assign, can reach it, and so that every live
execution is recorded against a verified Entra username.

The application itself is unchanged: it still reads the operator from a
request header. What this adds is the component that puts a verified
value in that header, [oauth2-proxy](https://oauth2-proxy.github.io/oauth2-proxy/),
a small, widely used OpenID Connect reverse proxy.

```
browser  --HTTPS-->  auth (oauth2-proxy)  --HTTP, internal network-->  app (Gunicorn)
                      signs in with Entra                                 reads X-Forwarded-Preferred-Username
                      sets X-Forwarded-Preferred-Username                 checks AUTHORIZED_OPERATORS on execute
```

Only the `auth` container has a published port. The `app` container is
reachable solely over the compose network, so nothing outside can send
it a forged identity header.

## Prerequisites

- A host on the internal network with Podman 4 or newer (or Docker)
  and the `compose` provider (`podman compose` or `podman-compose`).
- A decision about how the stack binds port 443. Rootless Podman cannot
  publish ports below 1024 on a default Linux host. Pick one:
  1. **Run the stack as root** (a system service), which can bind 443.
  2. **Allow unprivileged binding** and stay rootless:
     `sudo sysctl -w net.ipv4.ip_unprivileged_port_start=443`, made
     permanent in `/etc/sysctl.d/90-podman-443.conf`.
  3. **Publish a high port instead:** create `deploy/podman/.env`
     containing `PUBLISHED_PORT=8443`, use
     `https://provisioning.example.michigan.gov:8443` everywhere a URL
     appears below (including the Entra redirect URI), or put the
     organization's load balancer in front on 443.
- oauth2-proxy **v7.8.0 or newer** (the compose file pins a current
  stable release); older versions do not have the `entra-id` provider.
- A DNS name for the service, for example
  `provisioning.example.michigan.gov`, pointing at the host.
- An HTTPS certificate for that name (internal CA is fine).
- Permission to create an app registration in Entra ID, or someone who
  has it.
- The lifecycle workbook checked out at `config/misoc_lifecycle_matrix.xlsx`.

## Step 1: register the application in Entra ID

In the Azure portal, **Microsoft Entra ID → App registrations → New
registration**:

| Field | Value |
|---|---|
| Name | `MiSOC Provisioning` |
| Supported account types | Accounts in this organizational directory only (single tenant) |
| Redirect URI | **Web**, `https://provisioning.example.michigan.gov/oauth2/callback` |

After creating it, note from **Overview**:

- **Application (client) ID** → `OAUTH2_PROXY_CLIENT_ID`
- **Directory (tenant) ID** → the `<TENANT_ID>` in `OAUTH2_PROXY_OIDC_ISSUER_URL`

## Step 2: create a client secret

**Certificates & secrets → Client secrets → New client secret.** Choose
an expiry your policy allows (set a calendar reminder; when it expires
nobody can sign in). Copy the secret **Value** immediately → it is
`OAUTH2_PROXY_CLIENT_SECRET`. The value is shown once.

## Step 3: permissions

**API permissions** should contain Microsoft Graph delegated
`openid`, `profile`, `email` and `User.Read` (the default `User.Read`
is enough; add the others if your tenant requires explicit consent).
Click **Grant admin consent** if your tenant does not allow user
consent.

## Step 4 (recommended): restrict who can sign in

Two layers; use both.

1. **Enterprise applications → MiSOC Provisioning → Properties →
   Assignment required? = Yes.** Then **Users and groups → Add
   user/group** and assign the security group of MiSOC operators and
   viewers. Entra now refuses sign-in for everyone else before the
   request ever reaches the proxy.
2. Optionally, make oauth2-proxy check the group too. In the app
   registration, **Token configuration → Add groups claim → Security
   groups**, with **Group ID** as the claim value for ID tokens. Then
   set `OAUTH2_PROXY_ALLOWED_GROUPS` to the group's Object ID in
   `oauth2-proxy.env`. (If a user belongs to more than 200 groups,
   Entra omits the claim and oauth2-proxy fetches the list from
   Microsoft Graph instead; that needs the delegated `User.Read`
   permission from step 3, which the default registration already has.
   Without it such a user signs in with no groups and is refused.)

Remember that signing in only grants access to the pages. Executing in
live mode additionally requires the user's UPN to be in
`AUTHORIZED_OPERATORS` in `app.env`.

## Step 5: configure the containers

```
cd deploy/podman
cp app.env.example app.env
cp oauth2-proxy.env.example oauth2-proxy.env
chmod 600 app.env oauth2-proxy.env
```

Edit `app.env` (the application settings; see `.env.example` at the
repository root for every variable) and `oauth2-proxy.env` (the Entra
values from steps 1 and 2, the redirect URL, a cookie secret, and the
allowed domain or group).

Put the certificate in `tls/fullchain.pem` and `tls/privkey.pem`.

`AUTHORIZED_OPERATORS` must use the form oauth2-proxy passes, which is
the user principal name, for example `makidonb1@michigan.gov`. After
the first sign-in, the top-right corner of every page shows the exact
value; copy from there if unsure.

## Step 6: build and start

```
podman compose build
podman compose up -d
podman compose logs -f auth app
```

Then open `https://provisioning.example.michigan.gov/`. You are sent to
the Microsoft sign-in page, then back to the application with your
username in the top-right corner.

## Verifying

1. `curl -k https://provisioning.example.michigan.gov/healthz` returns
   `{"mode":"live","status":"ok"}` without a sign-in (that route is
   exempt for the load balancer).
2. Signed in as an authorized operator, preview a request: the red
   **Create in production Helix** panel appears.
3. Signed in as a user who is **not** in `AUTHORIZED_OPERATORS`: the
   preview shows *Execution not available* naming your UPN.
4. A user not assigned to the Enterprise App gets Entra's "you do not
   have access" page and never reaches the proxy.
5. From the host, `podman exec` into the `auth` container is the only
   way to reach `app:8000`; `curl http://localhost:8000` on the host
   fails because the port is not published.

## Operating

| Task | How |
|---|---|
| Update the workbook | Edit `config/misoc_lifecycle_matrix.xlsx` in the checkout; it is bind-mounted read-only and the app reloads on change. |
| Add an operator | Add the UPN to `AUTHORIZED_OPERATORS` in `app.env`, then `podman compose up -d app` (recreates only the app). |
| Rotate the Helix password | Update `HELIX_PASSWORD` in `app.env`, `podman compose up -d app`. |
| Rotate the Entra client secret | New secret in the portal, update `oauth2-proxy.env`, `podman compose up -d auth`. |
| Rotate the cookie secret | Update `OAUTH2_PROXY_COOKIE_SECRET`; everyone signs in again. |
| Upgrade the application | `git pull`, `podman compose build`, `podman compose up -d`. |
| Back up records | The named volume `executions`; `podman volume export podman_executions > executions.tar` (volume name is prefixed by the compose project name). |
| Read logs | `podman compose logs app` (application events) and `podman compose logs auth` (sign-ins, denials). |
| Renew the certificate | Replace the files in `tls/`, `podman compose restart auth`. |

## Why this design

- **No credentials in the application.** Passwords, MFA, conditional
  access and lockout are Entra's job; the app only ever sees a verified
  username.
- **The header cannot be forged.** The app is not published; the proxy
  overwrites any `X-Forwarded-*` headers the client sends.
- **Two containers, no database.** Records stay in a volume; the
  workbook stays a file in git.
- **Standard parts.** oauth2-proxy is a single binary with first-class
  Entra ID support (`--provider=entra-id`), and the compose file is
  plain Compose, so it also runs under Docker unchanged.

## Alternatives considered

- **Entra Application Proxy** with header-based single sign-on also
  works and needs no public certificate on the host, but it requires
  the Private Network Connector agent and Entra ID P1 licensing, and
  the header name it sets must then be put in
  `OPERATOR_IDENTITY_HEADER`.
- **OpenID Connect inside the Flask app** would remove the proxy at the
  cost of a dependency and session code in the application, which the
  design deliberately keeps out.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Entra: `AADSTS50011` reply URL mismatch | The redirect URI in Entra must equal `OAUTH2_PROXY_REDIRECT_URL` exactly, including `https://` and `/oauth2/callback`. |
| Entra: `AADSTS7000215` invalid client secret | Wrong or expired secret value. Create a new one. |
| Entra: `AADSTS50105` user not assigned | Assignment required is on and the user is not in an assigned group. |
| Proxy: `403 Forbidden` after sign-in | Email domain or group check failed (`OAUTH2_PROXY_EMAIL_DOMAINS`, `OAUTH2_PROXY_ALLOWED_GROUPS`); see `podman compose logs auth`. |
| App shows "requires an identified operator" | The proxy is not passing the header: confirm `OAUTH2_PROXY_PASS_USER_HEADERS=true` and that `OPERATOR_IDENTITY_HEADER` is `X-Forwarded-Preferred-Username`. |
| App shows "not authorized" with the right person | `AUTHORIZED_OPERATORS` holds a short login instead of the UPN shown top right. |
| Browser loop between proxy and Entra | Cookie not set: certificate not trusted, hostname mismatch, or `OAUTH2_PROXY_COOKIE_SECRET` is not valid base64 of 16/24/32 bytes. |
| `app` container unhealthy | `podman compose logs app`: usually a `SettingsError` (missing `SECRET_KEY`, bad path) or the workbook mount is missing. |
| `auth` fails: `bind: permission denied` on port 443 | Rootless Podman cannot bind ports below 1024. Apply one of the three options under *Prerequisites*. |
| `auth` fails at startup with a TLS / `permission denied` reading the key | The certificate files are not readable by UID 65532; see `tls/README.md`. |
| `auth` fails: unknown provider `entra-id` | The image is older than v7.8.0; use the pinned version from the compose file. |
