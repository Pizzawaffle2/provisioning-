"""
Run MiSOC Provisioning for one sitting on this workstation.

    python launch.py                 # start, open the browser, wait
    python launch.py --no-browser    # print the link instead of opening it
    python launch.py --idle-minutes 60

What it does:

1. Starts the same web application on 127.0.0.1 on a free port. Only
   this machine can reach it.
2. Opens your browser on a one-time link containing a random secret.
   Pages refuse any browser session that did not come through that
   link, so another local user cannot use your session.
3. Uses your workstation login as the operator identity (REMOTE_USER),
   which is what AUTHORIZED_OPERATORS is compared against in live mode.
4. Stops when you press "Finish and close the application" on a result
   page, "Close application" in the footer, after --idle-minutes with
   no requests (default 30), or on Ctrl+C.

Configuration is the same .env as every other way of running the
application. Records are written to EXECUTION_STORE_DIR on this
machine (a shared folder is optional).
"""

import argparse
import getpass
import secrets
import sys
import threading
import time
import webbrowser
from typing import Callable, List, Optional, Tuple

from werkzeug.serving import make_server

from app.logging_utils import configure_logging
from app.webapp import create_app
from config.settings import Settings, load_dotenv_if_present


def build_wsgi(
    settings: Settings,
    operator: str,
    launch_token: str,
    stop: threading.Event,
    client_factory=None,
) -> Tuple[Callable, dict]:
    """
    The application wrapped so every request carries the operator
    identity and refreshes the idle clock. Returns (wsgi_app, state)
    where state["last_activity"] is a monotonic timestamp.
    """

    app = create_app(
        settings,
        client_factory=client_factory,
        launch_token=launch_token,
        on_shutdown=stop.set,
    )
    state = {"last_activity": time.monotonic(), "app": app}

    def wsgi(environ, start_response):
        environ["REMOTE_USER"] = operator
        state["last_activity"] = time.monotonic()
        return app(environ, start_response)

    return wsgi, state


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run MiSOC Provisioning for one sitting on this machine."
    )
    parser.add_argument(
        "--port", type=int, default=0,
        help="Port on 127.0.0.1 (default: a free port chosen by the OS).",
    )
    parser.add_argument(
        "--idle-minutes", type=float, default=30,
        help="Shut down after this long with no requests (0 = never).",
    )
    parser.add_argument(
        "--no-browser", action="store_true",
        help="Do not open a browser; print the link instead.",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    load_dotenv_if_present()
    configure_logging()
    settings = Settings.from_env()

    operator = getpass.getuser()
    token = secrets.token_urlsafe(24)
    stop = threading.Event()
    wsgi, state = build_wsgi(settings, operator, token, stop)

    server = make_server("127.0.0.1", args.port, wsgi, threaded=True)
    url = f"http://127.0.0.1:{server.server_port}/launch/{token}"

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    print()
    print("MiSOC Provisioning is running for this sitting.")
    print(f"  Mode:      {'LIVE - production Helix' if settings.helix_enabled else 'offline simulation'}")
    print(f"  Operator:  {operator}")
    print(f"  Open:      {url}")
    if args.idle_minutes:
        print(f"  Stops after {args.idle_minutes:g} minutes without activity, or Ctrl+C.")
    print()

    if not args.no_browser:
        webbrowser.open(url)

    idle_limit = args.idle_minutes * 60
    try:
        while not stop.is_set():
            stop.wait(2)
            if idle_limit and time.monotonic() - state["last_activity"] > idle_limit:
                print("No activity; shutting down.")
                break
    except KeyboardInterrupt:
        print("Interrupted; shutting down.")

    # Give the "closed" page a moment to reach the browser.
    time.sleep(0.5)
    server.shutdown()
    print("Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
