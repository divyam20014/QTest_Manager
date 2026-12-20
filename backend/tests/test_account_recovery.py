"""ADR-216: emailed password-reset and verification links, forced password change after an
admin reset, and email verification at self-service signup."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.services import account_recovery_service
from tests.test_auth_flow import _bootstrap_tenant, _login_and_verify

PW = "AdminPassw0rd!"


@pytest.fixture
def sent(monkeypatch) -> list[dict]:
    """Captures what would be emailed instead of logging it."""
    captured: list[dict] = []

    def fake_send(db, recipient, subject, body, link):
        captured.append({"to": recipient, "subject": subject, "link": link})

    monkeypatch.setattr(account_recovery_service, "_send", fake_send)
    return captured


def _token(link: str) -> str:
    return link.rsplit("/", 1)[1]


def _sign_in_status(client: TestClient, tenant_id: str, email: str, password: str) -> int:
    return client.post(
        "/api/v1/auth/login", json={"tenant_id": tenant_id, "email": email, "password": password}
    ).status_code


def test_forgot_password_answers_the_same_for_known_and_unknown_addresses(
    client: TestClient, platform_admin: dict, sent: list[dict]
) -> None:
    _bootstrap_tenant(client, platform_admin)
    known = client.post("/api/v1/auth/forgot-password", json={"email": "admin@horizon.com"})
    unknown = client.post("/api/v1/auth/forgot-password", json={"email": "ghost@nowhere.com"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert [m["to"] for m in sent] == ["admin@horizon.com"]


def test_reset_link_sets_a_new_password_once(
    client: TestClient, platform_admin: dict, sent: list[dict]
) -> None:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    admin = TestClient(client.app)
    _login_and_verify(admin, tenant_id, "admin@horizon.com", PW)

    client.post("/api/v1/auth/forgot-password", json={"email": "admin@horizon.com"})
    token = _token(sent[0]["link"])
    done = client.post(
        "/api/v1/auth/reset-password", json={"token": token, "new_password": "BrandNewPassw0rd!"}
    )
    assert done.status_code == 200, done.text

    assert admin.get("/api/v1/auth/me").status_code == 401  # old sessions ended
    assert _sign_in_status(client, tenant_id, "admin@horizon.com", PW) == 401
    fresh = TestClient(client.app)
    _login_and_verify(fresh, tenant_id, "admin@horizon.com", "BrandNewPassw0rd!")

    again = client.post(
        "/api/v1/auth/reset-password", json={"token": token, "new_password": "AnotherPassw0rd!1"}
    )
    assert again.status_code == 422  # single use


def test_invalid_expired_and_tampered_links_are_refused(
    client: TestClient, platform_admin: dict, sent: list[dict], owner_engine
) -> None:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    client.post("/api/v1/auth/forgot-password", json={"email": "admin@horizon.com"})
    token = _token(sent[0]["link"])

    def attempt(value: str) -> int:
        return client.post(
            "/api/v1/auth/reset-password", json={"token": value, "new_password": "BrandNewPassw0rd!"}
        ).status_code

    assert attempt("not-a-token") == 422
    assert attempt(token[:-3] + "xyz") == 422  # wrong secret
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE users SET password_reset_expires_at = :t WHERE tenant_id = :id"),
            {"t": datetime.now(UTC) - timedelta(minutes=1), "id": tenant_id},
        )
    assert attempt(token) == 422  # expired


def test_admin_reset_forces_a_password_change_before_anything_else(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", PW)
    created = client.post(
        "/api/v1/users",
        json={"email": "tester@horizon.com", "name": "T", "role": "tester", "password": "TesterPassw0rd!"},
    )
    tester_id = created.json()["data"]["id"]
    assert (
        client.post(
            f"/api/v1/users/{tester_id}/reset-password", json={"new_password": "TempPassw0rd!1"}
        ).status_code
        == 200
    )

    tester = TestClient(client.app)
    _login_and_verify(tester, tenant_id, "tester@horizon.com", "TempPassw0rd!1")
    me = tester.get("/api/v1/auth/me")
    assert me.status_code == 200 and me.json()["data"]["must_change_password"] is True
    blocked = tester.get("/api/v1/projects")
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "password_change_required"

    changed = tester.post(
        "/api/v1/auth/change-password",
        json={"current_password": "TempPassw0rd!1", "new_password": "MyOwnPassw0rd!1"},
    )
    assert changed.status_code == 200, changed.text
    assert tester.get("/api/v1/projects").status_code == 200
    assert tester.get("/api/v1/auth/me").json()["data"]["must_change_password"] is False

    # And the next sign-in is no longer flagged.
    later = TestClient(client.app)
    _login_and_verify(later, tenant_id, "tester@horizon.com", "MyOwnPassw0rd!1")
    assert later.get("/api/v1/projects").status_code == 200


def test_signup_requires_the_emailed_link_before_the_admin_can_sign_in(
    client: TestClient, monkeypatch
) -> None:
    monkeypatch.setattr(get_settings(), "signup_require_email_verification", True)
    response = client.post(
        "/api/v1/auth/signup",
        json={
            "tenant_name": "Verify Co",
            "admin_name": "Jamie",
            "admin_email": "jamie@verify.example",
            "admin_password": "FoundingAdmin1!",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["verification_required"] is True and data["verification_token"]
    tenant_id = data["tenant"]["id"]

    refused = client.post(
        "/api/v1/auth/login",
        json={"tenant_id": tenant_id, "email": "jamie@verify.example", "password": "FoundingAdmin1!"},
    )
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "email_not_verified"
    # A wrong password still gets the generic answer, so this does not reveal the account.
    wrong = client.post(
        "/api/v1/auth/login",
        json={"tenant_id": tenant_id, "email": "jamie@verify.example", "password": "Wrong-Passw0rd!"},
    )
    assert wrong.status_code == 401

    verified = client.post("/api/v1/auth/verify-email", json={"token": data["verification_token"]})
    assert verified.status_code == 200, verified.text
    assert (
        client.post("/api/v1/auth/verify-email", json={"token": data["verification_token"]}).status_code
        == 422
    )
    _login_and_verify(client, tenant_id, "jamie@verify.example", "FoundingAdmin1!")


def test_resend_verification_is_silent_and_issues_a_new_link(
    client: TestClient, monkeypatch, sent: list[dict]
) -> None:
    monkeypatch.setattr(get_settings(), "signup_require_email_verification", True)
    client.post(
        "/api/v1/auth/signup",
        json={
            "tenant_name": "Resend Co",
            "admin_name": "Jamie",
            "admin_email": "jamie@resend.example",
            "admin_password": "FoundingAdmin1!",
        },
    )
    sent.clear()
    unknown = client.post("/api/v1/auth/resend-verification", json={"email": "no@one.example"})
    known = client.post("/api/v1/auth/resend-verification", json={"email": "jamie@resend.example"})
    assert unknown.json() == known.json()
    assert [m["to"] for m in sent] == ["jamie@resend.example"]
    verified = client.post("/api/v1/auth/verify-email", json={"token": _token(sent[0]["link"])})
    assert verified.status_code == 200


def test_invited_and_admin_created_users_need_no_verification(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", PW)
    client.post(
        "/api/v1/users",
        json={"email": "t@horizon.com", "name": "T", "role": "tester", "password": "TesterPassw0rd!"},
    )
    other = TestClient(client.app)
    _login_and_verify(other, tenant_id, "t@horizon.com", "TesterPassw0rd!")
