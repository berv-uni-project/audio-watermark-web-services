"""Structured JSON logging with secret redaction (Requirements 2.4, 2.5).

Inside the ``api`` package this module is imported as ``api.logging``. It uses the absolute
``import logging`` for the standard library, so it does not shadow it, provided ``backend/api``
itself is never put on ``sys.path``.

Every record is written to standard output as one JSON object per line with ``timestamp``,
``level``, ``service`` and ``request_id`` / ``job_id`` taken from context variables.
``RedactingFilter`` removes bearer tokens, JWTs, Watermark_Keys and passwords from the message,
the arguments and the extra fields before formatting.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, TextIO

REDACTED = "[REDACTED]"

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)
job_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("job_id", default=None)

_SENSITIVE_NAME = (
    r"watermark[_\-\s]?keys?|passwords?|passwd|pwd|secret|client[_\-]?secret|"
    r"(?:access|refresh|id)[_\-]?token|token|authorization|api[_\-]?key"
)
_SENSITIVE_NAME_RE = re.compile(rf"^(?:{_SENSITIVE_NAME})$", re.IGNORECASE)
_SENSITIVE_SUBSTR_RE = re.compile(
    r"watermark[_\-]?key|password|passwd|secret|token|authorization|api[_\-]?key",
    re.IGNORECASE,
)

_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]*")
_BEARER_RE = re.compile(r"\b(Bearer)\s+[A-Za-z0-9._~+/\-]+=*", re.IGNORECASE)
_KEY_VALUE_RE = re.compile(
    rf"(?P<name>\b(?:{_SENSITIVE_NAME}))(?P<sep>[\"']?\s*[:=]\s*)"
    r"(?P<value>(?!\[REDACTED\])(?:\"[^\"]*\"|'[^']*'|Bearer\s+\S+|[^\s,;&}\])]+))",
    re.IGNORECASE,
)

_STANDARD_ATTRS = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys() | {"message", "asctime"}
)
_MAX_DEPTH = 8


def redact_text(text: str) -> str:
    """Remove JWTs, bearer tokens and sensitive ``name=value`` pairs from ``text``."""
    text = _KEY_VALUE_RE.sub(lambda m: f"{m['name']}{m['sep']}{REDACTED}", text)
    text = _BEARER_RE.sub(rf"\1 {REDACTED}", text)
    return _JWT_RE.sub(REDACTED, text)


def is_sensitive_name(name: object) -> bool:
    """Return True when a field or mapping key name denotes a secret."""
    text = str(name)
    return bool(_SENSITIVE_NAME_RE.match(text) or _SENSITIVE_SUBSTR_RE.search(text))


def redact_value(value: Any, depth: int = 0) -> Any:  # pylint: disable=too-many-return-statements
    """Redact a value of any type, recursing into mappings and sequences."""
    if depth > _MAX_DEPTH:
        return REDACTED
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, bytes | bytearray):
        return redact_text(bytes(value).decode("utf-8", errors="replace"))
    if isinstance(value, Mapping):
        return {
            k: REDACTED if is_sensitive_name(k) else redact_value(v, depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, list | tuple | set | frozenset):
        items = [redact_value(v, depth + 1) for v in value]
        return items if isinstance(value, list) else tuple(items)
    if value is None or isinstance(value, bool | int | float):
        return value
    return redact_text(str(value))


class RedactingFilter(logging.Filter):  # pylint: disable=too-few-public-methods
    """Redact secrets from a record's message, args and extra fields in place."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except (TypeError, ValueError):
            message = f"{record.msg} {record.args}"
        record.msg = redact_text(message)
        record.args = None
        for name, value in list(record.__dict__.items()):
            if name in _STANDARD_ATTRS:
                continue
            record.__dict__[name] = REDACTED if is_sensitive_name(name) else redact_value(value)
        if record.exc_text:
            record.exc_text = redact_text(record.exc_text)
        return True


class JsonFormatter(logging.Formatter):
    """Format records as one JSON object per line."""

    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        request_id = request_id_var.get()
        job_id = job_id_var.get()
        if request_id:
            payload["request_id"] = request_id
        if job_id:
            payload["job_id"] = job_id
        for name, value in record.__dict__.items():
            if name not in _STANDARD_ATTRS and name not in payload:
                payload[name] = REDACTED if is_sensitive_name(name) else redact_value(value)
        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))
        elif record.exc_text:
            payload["exception"] = redact_text(record.exc_text)
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(
    service: str, level: int | str = logging.INFO, stream: TextIO | None = None
) -> logging.Handler:
    """Install a redacting JSON handler (stdout by default) as the only root handler."""
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level)
    return handler
