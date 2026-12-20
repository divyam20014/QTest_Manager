"""ADR-216: sign-in without naming an organization (replaces the old POST /auth/identify,
which told anyone who typed an email which organizations used it). The server now finds the
organizations that accept the *password*, so nothing is revealed before it is right."""

from fastapi.testclient import TestClient

from app.core.rate_limit import limiter


def _bootstrap_tenant(
    client: TestClient, platform_admin: dict, tenant_name: str, admin_email: str
) -> dict:
    response = client.post(
        "/api/v1/platform/tenants",
        headers=platform_admin["headers"],
        json={
            "tenant_name": tenant_name,
            "admin_name": "Admin",
            "admin_email": admin_email,
            "admin_password": "AdminPassw0rd!",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _login(client: TestClient, email: str, password: str, tenant_id: str | None = None):
    body: dict = {"email": email, "password": password}
    if tenant_id is not None:
        body["tenant_id"] = tenant_id
    return client.post("/api/v1/auth/login", json=body)


def test_identify_endpoint_is_gone(client: TestClient) -> None:
    assert client.post("/api/v1/auth/identify", json={"email": "a@b.com"}).status_code == 404


def test_login_without_tenant_finds_the_single_organization(
    client: TestClient, platform_admin: dict
) -> None:
    _bootstrap_tenant(client, platform_admin, "Horizon Mutual", "admin@horizon.com")
    response = _login(client, "admin@horizon.com", "AdminPassw0rd!")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["mfa_required"] is True


def test_wrong_password_and_unknown_email_look_the_same(
    client: TestClient, platform_admin: dict
) -> None:
    _bootstrap_tenant(client, platform_admin, "Horizon Mutual", "admin@horizon.com")
    wrong = _login(client, "admin@horizon.com", "NotThePassword1!")
    unknown = _login(client, "nobody@example.com", "AdminPassw0rd!")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"] == unknown.json()["error"]


def test_organizations_are_named_only_after_the_password_is_right(
    client: TestClient, platform_admin: dict
) -> None:
    """The same email in two organizations (ADR-017): the picker appears only for the
    correct password, and the choice then signs in to the chosen one."""
    tenant_a = _bootstrap_tenant(client, platform_admin, "Tenant A", "shared@example.com")
    tenant_b = _bootstrap_tenant(TestClient(client.app), platform_admin, "Tenant B", "shared@example.com")

    wrong = _login(client, "shared@example.com", "NotThePassword1!")
    assert wrong.status_code == 401
    assert "Tenant" not in wrong.text

    right = _login(client, "shared@example.com", "AdminPassw0rd!")
    assert right.status_code == 200, right.text
    choices = right.json()["data"]["choose_tenant"]
    assert {c["tenant_id"] for c in choices} == {tenant_a["tenant"]["id"], tenant_b["tenant"]["id"]}
    assert {c["tenant_name"] for c in choices} == {"Tenant A", "Tenant B"}

    chosen = _login(client, "shared@example.com", "AdminPassw0rd!", tenant_a["tenant"]["id"])
    assert chosen.status_code == 200 and chosen.json()["data"]["mfa_required"] is True


def test_a_deactivated_user_cannot_sign_in_without_a_tenant(
    client: TestClient, platform_admin: dict
) -> None:
    bootstrap = _bootstrap_tenant(client, platform_admin, "Horizon Mutual", "admin@horizon.com")
    tenant_id = bootstrap["tenant"]["id"]
    login_response = _login(client, "admin@horizon.com", "AdminPassw0rd!", tenant_id)
    client.post("/api/v1/auth/mfa/verify", json={"code": login_response.json()["data"]["debug_code"]})
    created = client.post(
        "/api/v1/users",
        json={
            "email": "tester@horizon.com",
            "name": "Tester One",
            "role": "tester",
            "password": "TesterPassw0rd!",
        },
    )
    client.delete(f"/api/v1/users/{created.json()['data']['id']}")

    other = TestClient(client.app)
    assert _login(other, "tester@horizon.com", "TesterPassw0rd!").status_code == 401


def test_wrong_passwords_without_a_tenant_still_lock_the_account(
    client: TestClient, platform_admin: dict
) -> None:
    _bootstrap_tenant(client, platform_admin, "Horizon Mutual", "admin@horizon.com")
    for _ in range(5):
        assert _login(client, "admin@horizon.com", "NotThePassword1!").status_code == 401
    # Locked now: even the right password is refused, with the same generic error.
    locked = _login(client, "admin@horizon.com", "AdminPassw0rd!")
    assert locked.status_code == 401


def test_login_is_rate_limited_per_client(client: TestClient) -> None:
    limiter.enabled = True
    limiter.reset()
    try:
        responses = [_login(client, "nobody@example.com", "x") for _ in range(11)]
    finally:
        limiter.enabled = False
        limiter.reset()
    statuses = [r.status_code for r in responses]
    assert statuses[:10] == [401] * 10
    assert statuses[10] == 429
