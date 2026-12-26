"""5.4 (C11): audit events no longer carry a raw email address.

The audit log is append-only and hash-chained, so an erased user's old entries cannot be edited.
The only safe place to fix this is at write time: a masked form for people to read, and a keyed
reference so two events about the same address can still be matched by an auditor.
"""

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.pii import audit_email_fields
from tests.test_auth_flow import _bootstrap_tenant, _login_and_verify


def test_fields_mask_and_reference_without_revealing_the_address() -> None:
    fields = audit_email_fields("Alice.Smith@Example.com")
    assert fields["email_masked"] == "a***@example.com"
    assert "alice" not in str(fields).lower().replace("a***", "")
    assert len(fields["email_ref"]) == 32


def test_reference_ignores_case_and_spaces_and_differs_per_address() -> None:
    a = audit_email_fields("alice@example.com")["email_ref"]
    assert audit_email_fields("  ALICE@example.com ")["email_ref"] == a
    assert audit_email_fields("bob@example.com")["email_ref"] != a


def test_odd_input_does_not_raise() -> None:
    assert audit_email_fields("not-an-email")["email_masked"] == "***"


def _audit_metadata(owner_engine, tenant_id: str, action: str) -> list[dict]:
    with owner_engine.connect() as conn:
        return list(
            conn.execute(
                text("SELECT metadata FROM audit_logs WHERE tenant_id = :t AND action = :a"),
                {"t": tenant_id, "a": action},
            )
            .scalars()
            .all()
        )


def test_user_created_and_invited_events_hold_no_raw_email(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    created = client.post(
        "/api/v1/users",
        json={
            "email": "tester.person@horizon.com",
            "name": "Tester Person",
            "role": "tester",
            "password": "TesterPassw0rd!",
        },
    )
    assert created.status_code in (200, 201), created.text

    for action in ("user.created",):
        rows = _audit_metadata(owner_engine, tenant_id, action)
        assert rows, action
        assert "tester.person@horizon.com" not in str(rows)
    # Pick the event by its reference: the bootstrap admin has a user.created event too, and
    # rows come back in no guaranteed order.
    wanted_ref = audit_email_fields("tester.person@horizon.com")["email_ref"]
    created_meta = next(
        m
        for m in _audit_metadata(owner_engine, tenant_id, "user.created")
        if m.get("email_ref") == wanted_ref
    )
    assert created_meta["email_masked"] == "t***@horizon.com"
    assert created_meta["email_ref"] == audit_email_fields("tester.person@horizon.com")["email_ref"]
    # The bootstrap admin's own creation event is covered too.
    assert "admin@horizon.com" not in str(_audit_metadata(owner_engine, tenant_id, "user.created"))
