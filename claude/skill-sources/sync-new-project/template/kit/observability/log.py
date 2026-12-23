"""Structured logging: one JSON object per line on stdout, sensitive fields redacted."""

import json
import logging
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TextIO

_SENSITIVE = (
    "authorization",
    "token",
    "secret",
    "password",
    "key",
    "cookie",
    "payload",
    "body",
    "headers",
)
_MASK = "***"


def redact(fields: Mapping[str, object]) -> dict[str, object]:
    """Mask the values of sensitive keys.

    A key is sensitive when it contains one of the sensitive words, whatever its case.
    Only the top-level keys are inspected.

    Args:
        fields: Structured fields about to be logged.

    Returns:
        A copy of the fields with every sensitive value replaced by a mask.
    """
    return {
        name: _MASK if any(word in name.lower() for word in _SENSITIVE) else value
        for name, value in fields.items()
    }


class _JsonFormatter(logging.Formatter):
    """Render a record as a JSON object holding the event and its redacted fields."""

    def format(self, record: logging.LogRecord) -> str:
        base: dict[str, object] = {
            "event": record.getMessage(),
            "level": record.levelname,
            "logger": record.name,
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
        }
        fields: Mapping[str, object] = getattr(record, "fields", {})
        # base comes twice: first for the key order, last so that no field overrides it.
        return json.dumps({**base, **redact(fields), **base}, default=str)


class _StdoutHandler(logging.StreamHandler[TextIO]):
    """Write to whatever `sys.stdout` is when the record is emitted."""

    def emit(self, record: logging.LogRecord) -> None:
        self.stream = sys.stdout
        super().emit(record)


def get_logger(name: str) -> logging.Logger:
    """Return a logger that writes JSON lines on stdout.

    Structured fields are passed as `extra={"fields": {...}}`.

    Args:
        name: Logger name.

    Returns:
        The configured logger; calling again with the same name adds no handler.
    """
    logger = logging.getLogger(name)
    if not any(isinstance(handler, _StdoutHandler) for handler in logger.handlers):
        handler = _StdoutHandler()
        handler.setFormatter(_JsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger
