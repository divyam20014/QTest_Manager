"""Structured application logging setup (Tier 0 / ADR-052).

Configures the root logger once at process startup to emit one JSON object
per line (timestamp, level, logger name, message, and a request correlation
ID when available) rather than plain text -- so log lines are directly
machine-parseable by a log aggregator. Request-level access logs are emitted
by the ASGI middleware registered in app.main so every request is traceable
(method, path, status, duration) without relying on uvicorn's own access log
format.
"""

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

_CONFIGURED = False
_SERVICE_NAME = "qtesthub-api"

# Bound by the correlation-ID middleware in app.main for the lifetime of a
# single request; read here so every log line emitted while handling that
# request carries the same id without threading it through every call site.
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


# Who the request is for.  A holder dict, not the ids themselves: the sign-in check runs in a
# worker thread (a copied context), where setting a variable would be lost, but a dict created
# by the request's middleware is the same object there, so filling it in is seen everywhere.
actor_var: ContextVar[dict[str, str] | None] = ContextVar("log_actor", default=None)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def bind_actor(tenant_id: object, user_id: object) -> None:
    """Records the signed-in tenant and user for the log lines of this request (ids only)."""
    holder = actor_var.get()
    if holder is not None:
        holder["tenant_id"] = str(tenant_id)
        holder["user_id"] = str(user_id)


def scrub(text: str) -> str:
    """Email addresses are personal data; they must not end up in a log line by accident."""
    return _EMAIL_RE.sub("[email]", text)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "service": _SERVICE_NAME,
            "logger": record.name,
            "message": scrub(record.getMessage()),
        }
        request_id = request_id_var.get()
        if request_id is not None:
            payload["request_id"] = request_id
        actor = actor_var.get()
        if actor:
            payload.update(actor)
        if record.exc_info:
            payload["exception"] = scrub(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO", service_name: str | None = None) -> None:
    global _CONFIGURED, _SERVICE_NAME
    if service_name is not None:
        _SERVICE_NAME = service_name
    if _CONFIGURED:
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers = [handler]

    _CONFIGURED = True


logger = logging.getLogger("qtesthub")
