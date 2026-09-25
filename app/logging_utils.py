# =====================================================================
# FILE: app/logging_utils.py
# =====================================================================
"""
Small structured-logging helper.

Events are logged as "event=<name> key=value ..." so they can be
grepped or parsed. Callers must never pass passwords or JWTs.
"""

import json
import logging
from typing import Any

_SENSITIVE_KEYS = {"password", "token", "jwt", "authorization", "secret"}


def configure_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def _format_value(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    if any(ch.isspace() for ch in text) or text == "":
        return json.dumps(text)
    return text


def log_event(
    logger: logging.Logger,
    event: str,
    level: int = logging.INFO,
    **fields: Any,
) -> None:
    parts = [f"event={event}"]
    for key, value in fields.items():
        if key.lower() in _SENSITIVE_KEYS:
            value = "<redacted>"
        parts.append(f"{key}={_format_value(value)}")
    logger.log(level, " ".join(parts))
