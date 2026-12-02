"""
MiSOC Provisioning, terminal edition.

    python misoc.py

Starts the interactive console: prompts for the request inline,
previews the full plan, and executes it after the same confirmation
gates as the web application. Configuration is the same .env /
environment variables as every other way of running the application.
"""

import sys

from app.cli.console import Console
from app.logging_utils import configure_logging
from config.settings import Settings, SettingsError, load_dotenv_if_present


def main() -> int:
    load_dotenv_if_present()
    configure_logging()
    try:
        settings = Settings.from_env()
    except SettingsError as exc:
        print(f"Refusing to start: {exc}")
        return 2
    return Console(settings).run()


if __name__ == "__main__":
    sys.exit(main())
