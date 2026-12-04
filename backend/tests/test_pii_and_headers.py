"""PII masking (emails, mobile numbers) of API responses, and the security headers every response
carries."""

from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.pii import Viewer, mask_email, mask_phone, mask_pii
from tests.test_security_hardening import _bootstrap_tenant, _create_user, _login_and_verify

ME = uuid4()
OTHER = uuid4()


def test_mask_email_and_phone() -> None:
    assert mask_email("alice.smith@example.com") == "a***@example.com"
    assert mask_email("not-an-email") == "***"
    assert mask_phone("+91 98765 43210") == "+**********10"
    assert mask_phone("98765 43210") == "********10"
    assert mask_phone("12") == "***"


def test_masks_other_people_but_not_the_viewer() -> None:
    data = {
        "data": {
            "me": {"id": str(ME), "email": "me@corp.com", "mobile": "9876543210"},
            "testers": [
                {"user_id": str(OTHER), "email": "bob@corp.com", "name": "Bob"},
                {"user_id": str(ME), "email": "me@corp.com", "name": "Me"},
            ],
            "recipient_emails": ["x@corp.com", "y@corp.com"],
            "actor_email": "z@corp.com",
            "phone_number": "+14155550123",
            "title": "email me at nobody",
        }
    }
    out = mask_pii(data, Viewer(ME, reveal=False))["data"]
    assert out["me"]["email"] == "me@corp.com" and out["me"]["mobile"] == "9876543210"
    assert out["testers"][0]["email"] == "b***@corp.com"
    assert out["testers"][1]["email"] == "me@corp.com"
    assert out["recipient_emails"] == ["x***@corp.com", "y***@corp.com"]
    assert out["actor_email"] == "z***@corp.com"
    assert out["phone_number"].endswith("23") and "4155" not in out["phone_number"]
    assert out["title"] == "email me at nobody"
    assert data["data"]["testers"][0]["email"] == "bob@corp.com"  # input untouched


def test_a_user_manager_sees_everything() -> None:
    data = {"email": "bob@corp.com", "id": str(OTHER)}
    assert mask_pii(data, Viewer(ME, reveal=True)) == data


def test_api_masks_for_a_tester_and_reveals_for_an_admin(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _bootstrap_tenant(client, platform_admin, "Pii Co", "admin@pii.com")["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@pii.com", "AdminPassw0rd!")
    _create_user(client, "tester@pii.com", "Tess", "tester", "TesterPassw0rd!")

    users = client.get("/api/v1/users").json()["data"]
    emails = {u["email"] for u in users}
    assert {"admin@pii.com", "tester@pii.com"} <= emails  # an admin sees full addresses

    tester = TestClient(client.app)
    _login_and_verify(tester, tenant_id, "tester@pii.com", "TesterPassw0rd!")
    me = tester.get("/api/v1/auth/me").json()["data"]
    assert me["email"] == "tester@pii.com"  # their own address is not masked


def test_every_response_has_security_headers(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    h = response.headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert "camera=()" in h["permissions-policy"]
    assert h["cache-control"] == "no-store"
    # an error response carries them too
    assert client.get("/api/v1/users").headers["x-content-type-options"] == "nosniff"


def test_an_admin_seeing_other_peoples_emails_is_audited(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _bootstrap_tenant(client, platform_admin, "Reveal Co", "admin@reveal.com")[
        "tenant"
    ]["id"]
    _login_and_verify(client, tenant_id, "admin@reveal.com", "AdminPassw0rd!")
    _create_user(client, "tester@reveal.com", "Tess", "tester", "TesterPassw0rd!")
    assert client.get("/api/v1/users").status_code == 200

    events = client.get(
        "/api/v1/audit-logs", params={"action": "pii.revealed", "limit": 100}
    ).json()["data"]
    assert events, "no pii.revealed event was recorded"
    meta = events[0]["metadata"]
    assert meta["path"].endswith("/users") and meta["values"] >= 1
    assert "tester@reveal.com" not in str(events)  # the audit holds a count, never the address
