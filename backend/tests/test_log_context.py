"""Stage 2 (5.1): log lines carry the tenant and user of the request, and no email addresses.

Two things the audit found missing from the JSON logs: who the line is about (only a request id
was there) and a filter for personal data that gets written into a message by accident.
"""

import json
import logging

from fastapi.testclient import TestClient

from app.core import logging as app_logging
from tests.test_comments import _setup_case

TENANT = "11111111-1111-1111-1111-111111111111"
USER = "22222222-2222-2222-2222-222222222222"


def _format(message: str, *args: object) -> dict:
    record = logging.LogRecord("qtesthub", logging.INFO, __file__, 1, message, args, None)
    return json.loads(app_logging.JsonFormatter().format(record))


def test_actor_ids_are_added_when_bound_and_left_out_when_not() -> None:
    assert "tenant_id" not in _format("plain")
    token = app_logging.actor_var.set({})
    try:
        app_logging.bind_actor(TENANT, USER)
        line = _format("hello")
    finally:
        app_logging.actor_var.reset(token)
    assert line["tenant_id"] == TENANT
    assert line["user_id"] == USER


def test_binding_outside_a_request_is_harmless() -> None:
    app_logging.bind_actor("t", "u")  # no holder set: nothing to bind to, must not raise
    assert "tenant_id" not in _format("after")


def test_email_addresses_are_removed_from_the_message() -> None:
    line = _format("login failed for %s from %s", "jo.smith+qa@corp.example.com", "10.0.0.1")
    assert line["message"] == "login failed for [email] from 10.0.0.1"


def test_email_addresses_are_removed_from_an_exception_text() -> None:
    try:
        raise ValueError("no such user: ada@example.org")
    except ValueError:
        import sys

        record = logging.LogRecord(
            "qtesthub", logging.ERROR, __file__, 1, "failed", (), sys.exc_info()
        )
    line = json.loads(app_logging.JsonFormatter().format(record))
    assert "ada@example.org" not in line["exception"]
    assert "[email]" in line["exception"]


def test_the_access_log_line_of_a_signed_in_request_names_tenant_and_user(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id, _, _ = _setup_case(client, platform_admin)
    me = client.get("/api/v1/auth/me").json()["data"]
    user_id = me["user_id"]
    assert me["tenant_id"] == tenant_id

    lines: list[dict] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(json.loads(app_logging.JsonFormatter().format(record)))

    handler = Capture()
    log = logging.getLogger("qtesthub")
    previous, was_disabled = log.level, log.disabled
    log.disabled = False  # alembic's fileConfig (run by the test session's migrations) mutes it
    log.setLevel(logging.INFO)
    log.addHandler(handler)
    try:
        client.get("/api/v1/auth/me")
    finally:
        log.removeHandler(handler)
        log.setLevel(previous)
        log.disabled = was_disabled

    access = [ln for ln in lines if ln["message"].startswith("GET /api/v1/auth/me")]
    assert access, lines
    assert access[-1]["tenant_id"] == tenant_id
    assert access[-1]["user_id"] == user_id
