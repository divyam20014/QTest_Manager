"""Security hardening round 2: login lockout, tenant-plane CSRF, service-token
format/expiry, privilege-escalation guard, self-service password change."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.errors import ForbiddenError
from tests.test_auth_flow import _bootstrap_tenant, _login_and_verify
from tests.test_service_tokens_and_ci import _setup_tenant_with_run

ADMIN = ("admin@horizon.com", "AdminPassw0rd!")


def _login_raw(client: TestClient, tenant_id: str, email: str, password: str):
    return client.post(
        "/api/v1/auth/login", json={"tenant_id": tenant_id, "email": email, "password": password}
    )


def test_account_locks_after_repeated_wrong_passwords(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    limit = get_settings().login_max_failed_attempts

    for _ in range(limit):
        assert _login_raw(client, tenant_id, ADMIN[0], "WrongPassw0rd!").status_code == 401

    # Locked: even the right password is refused, with the same generic error.
    locked = _login_raw(client, tenant_id, *ADMIN)
    assert locked.status_code == 401
    assert locked.json()["error"]["message"] == "Invalid tenant, email, or password"

    # The lock is temporary: once it lapses the right password works again.
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE users SET locked_until = :t WHERE email = :e"),
            {"t": datetime.now(UTC) - timedelta(minutes=1), "e": ADMIN[0]},
        )
    assert _login_raw(client, tenant_id, *ADMIN).status_code == 200


def test_successful_login_resets_the_failure_counter(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    limit = get_settings().login_max_failed_attempts
    for _ in range(limit - 1):
        assert _login_raw(client, tenant_id, ADMIN[0], "WrongPassw0rd!").status_code == 401
    assert _login_raw(client, tenant_id, *ADMIN).status_code == 200
    # Counter was cleared, so another limit-1 failures still do not lock the account.
    for _ in range(limit - 1):
        assert _login_raw(client, tenant_id, ADMIN[0], "WrongPassw0rd!").status_code == 401
    assert _login_raw(client, tenant_id, *ADMIN).status_code == 200


def test_foreign_origin_is_rejected_on_state_changing_tenant_calls(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, *ADMIN)

    evil = {"origin": "https://evil.example"}
    assert client.post("/api/v1/auth/logout", headers=evil).status_code == 403
    # Reads are never blocked, and an allowed or absent Origin is fine.
    assert client.get("/api/v1/auth/me", headers=evil).status_code == 200
    allowed = {"origin": get_settings().cors_allow_origins[0]}
    assert client.post("/api/v1/auth/change-password", headers=allowed, json={}).status_code == 422


def test_service_token_embeds_id_and_expires(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    tenant_id, _project, run = _setup_tenant_with_run(client, platform_admin)
    created = client.post("/api/v1/service-tokens", json={"name": "CI"}).json()["data"]
    raw, token_id = created["raw_value"], created["token"]["id"]
    assert raw.split(".", 1)[0] == token_id
    assert created["token"]["expires_at"] is not None

    url = f"/api/v1/ci/{tenant_id}/webhooks/test-results"
    body = {"results": [{"test_run_case_id": run["cases"][0]["id"], "status": "passed"}]}
    assert client.post(url, headers={"Authorization": f"Bearer {raw}"}, json=body).status_code == 200

    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE service_tokens SET expires_at = :t WHERE id = :i"),
            {"t": datetime.now(UTC) - timedelta(minutes=1), "i": token_id},
        )
    assert client.post(url, headers={"Authorization": f"Bearer {raw}"}, json=body).status_code == 401


def test_actor_cannot_grant_or_act_on_a_higher_role(
    client: TestClient, platform_admin: dict, db_session
) -> None:
    from sqlalchemy import select

    from app.core.db import set_tenant_context
    from app.models.identity import Role
    from app.services import user_service

    bootstrap = _bootstrap_tenant(client, platform_admin)
    tenant_id = bootstrap["tenant"]["id"]
    _login_and_verify(client, tenant_id, *ADMIN)
    manager_id = client.post(
        "/api/v1/users",
        json={"email": "m@horizon.com", "name": "M", "role": "manager", "password": "ManagerPassw0rd!"},
    ).json()["data"]["id"]

    set_tenant_context(db_session, tenant_id)
    admin_role = db_session.execute(select(Role.id).where(Role.code == "admin")).scalar_one()
    tester_role = db_session.execute(select(Role.id).where(Role.code == "tester")).scalar_one()
    # A manager may not hand out (or act on) the admin role ...
    with pytest.raises(ForbiddenError):
        user_service.ensure_actor_outranks(db_session, UUID(manager_id), role_id=admin_role)
    # ... but a role whose permissions they all hold is fine, and admins can do anything.
    user_service.ensure_actor_outranks(db_session, UUID(manager_id), role_id=tester_role)
    user_service.ensure_actor_outranks(
        db_session, UUID(bootstrap["admin_user_id"]), role_id=admin_role
    )


def test_change_password_signs_out_other_sessions(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, *ADMIN)
    other = TestClient(client.app)
    _login_and_verify(other, tenant_id, *ADMIN)

    bad = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "WrongPassw0rd!", "new_password": "NewPassw0rd!42"},
    )
    assert bad.status_code == 422
    ok = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": ADMIN[1], "new_password": "NewPassw0rd!42"},
    )
    assert ok.status_code == 200, ok.text

    assert client.get("/api/v1/auth/me").status_code == 200  # this session survives
    assert other.get("/api/v1/auth/me").status_code == 401  # the other one is gone
    assert _login_raw(TestClient(client.app), tenant_id, ADMIN[0], ADMIN[1]).status_code == 401
