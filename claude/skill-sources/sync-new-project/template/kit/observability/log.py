"""Structured logging: one JSON object per line on stdout, sensitive fields redacted."""

import json
import logging
import sys
import traceback
from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path, PurePath
from typing import TextIO
from uuid import UUID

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
    """Mask the values of sensitive keys, at any depth of mappings, lists and tuples.

    A key is sensitive when its string form contains one of the sensitive words, whatever
    its case. The whole value of a sensitive key is masked.

    Args:
        fields: Structured fields about to be logged.

    Returns:
        A copy of the fields with every sensitive value replaced by a mask.
    """
    return {name: _redact_entry(name, value) for name, value in fields.items()}


def _redact_entry(key: object, value: object) -> object:
    name = str(key).lower()
    if any(word in name for word in _SENSITIVE):
        return _MASK
    return _redact_value(value)


def _redact_value(value: object) -> object:
    if isinstance(value, tuple) and hasattr(value, "_asdict"):  # named tuple: keep field names
        value = value._asdict()
    if isinstance(value, Mapping):
        return {str(key): _redact_entry(key, item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_redact_value(item) for item in value]
    return value


def _serialize(value: object) -> str:
    """Render the values JSON cannot encode, never calling `str` on an unknown type."""
    if isinstance(value, date):  # datetime is a subclass of date
        return value.isoformat()
    if isinstance(value, Decimal | UUID | PurePath):
        return str(value)
    return f"<{type(value).__name__}>"


def _describe_exception(record: logging.LogRecord) -> dict[str, object]:
    """Give the type and call stack of a logged exception, never its message or locals."""
    if not isinstance(record.exc_info, tuple) or record.exc_info[0] is None:
        return {}
    error_type, _, trace = record.exc_info
    stack = [
        f"{Path(frame.filename).name}:{frame.lineno} in {frame.name}"
        for frame in traceback.extract_tb(trace)
    ]
    return {"error_type": error_type.__name__, "stack": stack}


def _format_failure(record: logging.LogRecord, error: Exception) -> str:
    """Report a record that could not be rendered, using nothing that could leak or raise."""
    event = record.msg if isinstance(record.msg, str) else f"<{type(record.msg).__name__}>"
    return json.dumps(
        {
            "event": event,
            "level": record.levelname,
            "logger": record.name,
            "format_error": type(error).__name__,
        }
    )


class _JsonFormatter(logging.Formatter):
    """Render a record as a JSON object holding the event and its redacted fields."""

    def format(self, record: logging.LogRecord) -> str:
        try:
            return self._render(record)
        except Exception as error:  # noqa: BLE001 (reported in the line itself)
            # Letting it reach `handleError` would print the logged exception, message included.
            return _format_failure(record, error)

    def _render(self, record: logging.LogRecord) -> str:
        base: dict[str, object] = {
            "event": record.getMessage(),
            "level": record.levelname,
            "logger": record.name,
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            **_describe_exception(record),
        }
        fields: Mapping[str, object] = getattr(record, "fields", {})
        # base comes twice: first for the key order, last so that no field overrides it.
        return json.dumps({**base, **redact(fields), **base}, default=_serialize)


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
        # A root handler would print the exception message and traceback.
        logger.propagate = False
    return logger
