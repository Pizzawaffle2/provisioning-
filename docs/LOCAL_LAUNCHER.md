# Running on a workstation with the launcher

The launcher runs the same web application for one sitting on an
operator's own machine: double-click (or run) `launch.py`, the browser
opens on the application, you create and execute a request, press
**Finish and close the application**, and it is gone. No server, no
proxy, no sign-in page. Same screens, same safeguards, same records.

Use it when the team is small, operators have managed workstations,
and nobody wants to run a host. The hosted deployment
(`ADMINISTRATOR_GUIDE.md`, `deploy/podman/README.md`) remains available
if the organization later wants central sign-in, a secret store for the
Helix password, or one shared History.

## How it works

1. `launch.py` starts the application on `127.0.0.1` on a free port.
   Only programs on the same machine can connect.
2. It generates a random secret and opens the browser on
   `http://127.0.0.1:<port>/launch/<secret>`. That link marks the
   browser session as belonging to this launch; every other page
   refuses sessions that did not come through it, so another local user
   cannot borrow the running instance, and a cookie left by an earlier
   sitting does not carry over to the next one.
3. The operator identity is the workstation login (`getpass.getuser()`),
   passed to the application as `REMOTE_USER`. In live mode that is
   what `AUTHORIZED_OPERATORS` is checked against.
4. The application stops when you press **Finish and close the
   application** on a result page or **Close application** in the
   footer, after 30 minutes with no requests (`--idle-minutes`), or on
   Ctrl+C in the terminal. It never stops in the middle of an
   execution: time spent inside a request does not count as idle, and
   a close or Ctrl+C waits for any in-flight request to finish so every
   Helix identifier is checkpointed (a second Ctrl+C forces an exit).
   Records already written stay on disk.

## Setup (once per workstation)

Same as any checkout:

```
git clone https://github.com/Pizzawaffle2/provisioning-.git misoc-provisioning
cd misoc-provisioning
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`:

| Setting | Workstation value |
|---|---|
| `APP_ENV` | `production` once you go live (it refuses debug mode and marks cookies Secure; cookies over `127.0.0.1` still work in modern browsers). `development` while practising. |
| `SECRET_KEY` | any random string (`openssl rand -hex 32`); it only signs this machine's cookies. |
| `MATRIX_PATH` | the checkout's `config/misoc_lifecycle_matrix.xlsx`, kept current with `git pull`, or a shared read-only path. |
| `EXECUTION_STORE_DIR` | the default local folder is fine. Records are mainly a diagnostic trail (what was created, what failed, how to finish by hand); each workstation keeps its own. Point it at a shared folder only if you want one History across operators. The duplicate-submission guard works per workstation either way. |
| `HELIX_ENABLED` | `false` to practise, `true` to create real records. |
| `HELIX_PASSWORD` | leave unset; the confirmation panel asks for it each time and never stores it. |
| `AUTHORIZED_OPERATORS` | the workstation logins of the people allowed to execute, exactly as `whoami` prints them. |
| `TMS_ASSIGNEE_NAME_FIELD` / `TMS_ASSIGNEE_LOGIN_FIELD` | `Assignee` / `Assigned To`. |

## Running

```
. .venv/bin/activate
python launch.py
```

The terminal prints the mode, the operator it will use, and the link
(the browser opens it automatically). Options:

| Option | Effect |
|---|---|
| `--no-browser` | Print the link only; useful over SSH or when the default browser is wrong. |
| `--idle-minutes N` | Stop after N minutes without a request. `0` disables the timer. Default 30. |
| `--port N` | Use a fixed port instead of a free one. |

### A desktop shortcut

Linux (save as `~/.local/share/applications/misoc-provisioning.desktop`,
adjusting the paths):

```
[Desktop Entry]
Type=Application
Name=MiSOC Provisioning
Comment=Create a Helix onboarding or offboarding request
Exec=/home/you/misoc-provisioning/.venv/bin/python /home/you/misoc-provisioning/launch.py
Path=/home/you/misoc-provisioning
Terminal=true
Icon=system-users
Categories=Office;
```

`Terminal=true` keeps a window with the link and the log, which is
where a Helix error would appear; set it to `false` once you trust it.

Windows: a shortcut whose target is
`C:\path\to\misoc-provisioning\.venv\Scripts\python.exe launch.py` with
"Start in" set to the checkout works the same way; `getpass.getuser()`
returns the Windows login.

## Security notes

- The server binds to the loopback address only; nothing on the network
  can reach it, so there is no TLS and no proxy to configure.
- The one-time link stops other local accounts on a shared machine from
  using your running instance. It does not protect against someone who
  can already run programs as you; nothing can.
- Identity is the OS login. On a domain-joined, managed workstation
  that is a sound basis for `AUTHORIZED_OPERATORS`. On a shared or
  unmanaged machine it is not, and the hosted deployment with Entra ID
  should be used instead.
- The Helix password is typed per execution and held only for the
  duration of the sign-in, exactly as in the hosted deployment.
- All of the application's own protections (CSRF, preview binding,
  submission tokens, checkpointed records, production confirmation
  phrase) apply unchanged.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Browser shows "This application was started for one sitting" | You opened a page by URL instead of through the printed link, or the launcher was restarted (new secret). Click the link in the terminal. |
| "requires an identified operator" in live mode | Should not happen with the launcher; it always sets the operator. Check the terminal's *Operator* line. |
| "not authorized to execute" | Add the login shown on the *Operator* line to `AUTHORIZED_OPERATORS`. |
| The browser did not open | Use the printed link, or `--no-browser` and open it yourself. |
| It stopped by itself | The idle timer fired. Start it again; nothing was lost. |
| History shows only this workstation's runs | Expected: each workstation keeps its own records. Use a shared `EXECUTION_STORE_DIR` if one History is wanted. |
