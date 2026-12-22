"""The one-time sign-in code is returned in the login response only in development
and test, never in any other environment, even if the delivery mode is still
"simulated" (a missed setting must not hand the code to the person signing in)."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings


def _tenant(client: TestClient, platform_admin: dict) -> str:
    response = client.post(
        "/api/v1/platform/tenants",
        headers=platform_admin["headers"],
        json={
            "tenant_name": "Horizon Mutual",
            "admin_name": "Admin A",
            "admin_email": "admin@horizon.com",
            "admin_password": "AdminPassw0rd!",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["tenant"]["id"]


def _login(client: TestClient, tenant_id: str) -> dict:
    response = client.post(
        "/api/v1/auth/login",
        json={"tenant_id": tenant_id, "email": "admin@horizon.com", "password": "AdminPassw0rd!"},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_the_code_is_returned_in_development(client: TestClient, platform_admin: dict) -> None:
    tenant_id = _tenant(client, platform_admin)
    assert "debug_code" in _login(client, tenant_id)


def test_the_code_is_not_returned_outside_development(
    client: TestClient, platform_admin: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id = _tenant(client, platform_admin)
    monkeypatch.setattr(get_settings(), "environment", "production")
    assert "debug_code" not in _login(client, tenant_id)
