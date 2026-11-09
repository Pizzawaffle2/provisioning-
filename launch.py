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
   link, so another local user cannot use your session, and a cookie
   from an earlier sitting does not carry over.
3. Uses your workstation login as the operator identity (REMOTE_USER),
   which is what AUTHORIZED_OPERATORS is compared against in live mode.
4. Stops when you press "Finish and close the application" on a result
   page, "Close application" in the footer, after --idle-minutes with
   no requests (default 30), or on Ctrl+C. It never stops while an
   execution is still talking to Helix: the idle timer ignores time
   spent inside a request, and shutdown waits for in-flight requests
   to finish so every identifier is checkpointed.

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
from werkzeug.wsgi import ClosingIterator

from app.logging_utils import configure_logging
from app.webapp import create_app
from config.settings import Settings, load_dotenv_if_present


class ActivityTracker:
    """
    Counts in-flight requests and remembers when the last one ended.

    idle_for() is the time since the last request finished, or 0 while
    any request is active, so a long Helix execution never counts as
    idle. wait_until_quiet() blocks until no request is active.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = 0
        self._last_finished = time.monotonic()
        self._quiet = threading.Condition(self._lock)

    def begin(self) -> None:
        with self._lock:
            self._active += 1

    def end(self) -> None:
        with self._lock:
            self._active = max(0, self._active - 1)
            self._last_finished = time.monotonic()
            if self._active == 0:
                self._quiet.notify_all()

    @property
    def active(self) -> int:
        with self._lock:
            return self._active

    def idle_for(self) -> float:
        with self._lock:
            if self._active:
                return 0.0
            return time.monotonic() - self._last_finished

    def wait_until_quiet(self, timeout: Optional[float] = None) -> bool:
        """Block until no request is active. Returns False on timeout."""

        with self._lock:
            return self._quiet.wait_for(lambda: self._active == 0, timeout)


def build_wsgi(
    settings: Settings,
    operator: str,
    launch_token: str,
    stop: threading.Event,
    client_factory=None,
) -> Tuple[Callable, dict]:
    """
    The application wrapped so every request carries the operator
    identity and is counted while it runs. Returns (wsgi_app, state)
    with state["tracker"] (an ActivityTracker) and state["app"].
    """

    app = create_app(
        settings,
        client_factory=client_factory,
        launch_token=launch_token,
        on_shutdown=stop.set,
    )
    tracker = ActivityTracker()
    state = {"tracker": tracker, "app": app}

    def wsgi(environ, start_response):
        environ["REMOTE_USER"] = operator
        tracker.begin()
        try:
            body = app(environ, start_response)
        except BaseException:
            tracker.end()
            raise
        # The request is active until the response body has been
        # fully sent, which is when the server closes the iterator.
        return ClosingIterator(body, tracker.end)

    return wsgi, state


def wait_for_exit(
    stop: threading.Event,
    tracker: ActivityTracker,
    idle_limit: float,
    poll: float = 2.0,
) -> str:
    """
    Block until the launcher should exit. Returns "stopped" when the
    operator closed the application, or "idle" when the idle limit
    passed with no request active. Never returns while a request is in
    flight.
    """

    while True:
        if stop.wait(poll):
            reason = "stopped"
            break
        if idle_limit and tracker.idle_for() > idle_limit:
            reason = "idle"
            break
    while not tracker.wait_until_quiet(timeout=5):
        print(f"Waiting for {tracker.active} request(s) to finish before stopping...")
    return reason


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
    tracker: ActivityTracker = state["tracker"]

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

    try:
        reason = wait_for_exit(stop, tracker, args.idle_minutes * 60)
        if reason == "idle":
            print("No activity; shutting down.")
    except KeyboardInterrupt:
        print("Interrupted; waiting for any active request, then shutting down.")
        try:
            while not tracker.wait_until_quiet(timeout=5):
                print(f"Waiting for {tracker.active} request(s) to finish...")
        except KeyboardInterrupt:
            print("Interrupted again; stopping immediately.")

    server.shutdown()
    print("Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
