"""
WSGI entry point.

    gunicorn --bind 0.0.0.0:8000 wsgi:app

Development:

    flask --app wsgi run --debug
"""

from app.logging_utils import configure_logging
from app.webapp import create_app
from config.settings import load_dotenv_if_present

load_dotenv_if_present()
configure_logging()

app = create_app()
