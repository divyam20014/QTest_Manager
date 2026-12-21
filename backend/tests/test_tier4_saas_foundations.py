"""Tier 4 / ADR-054: tenant branding, IP allowlist, data residency and tenant
data export (PV-11.3 through 11.6). SSO and SCIM were removed (ADR-160)."""

import io
import zipfile
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.services import job_service


def _bootstrap_tenant(client: TestClient, platform_admin: dict, **overrides) -> dict:
    payload = {
        "tenant_name": "Horizon Mutual",
        "admin_name": "Admin A",
        "admin_email": "admin@horizon.com",
        "admin_password": "AdminPassw0rd!",
    }
    payload.update(overrides)
    response = client.post(
        "/api/v1/platform/tenants",
        headers=platform_admin["headers"],
        json=payload,
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _login_and_verify(client: TestClient, tenant_id: str, email: str, password: str) -> None:
    login_response = client.post(
        "/api/v1/auth/login", json={"tenant_id": tenant_id, "email": email, "password": password}
    )
    assert login_response.status_code == 200, login_response.text
    code = login_response.json()["data"]["debug_code"]
    verify_response = client.post("/api/v1/auth/mfa/verify", json={"code": code})
    assert verify_response.status_code == 200, verify_response.text


def _setup_admin(client: TestClient, platform_admin: dict) -> str:
    bootstrap = _bootstrap_tenant(client, platform_admin)
    tenant_id = bootstrap["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    return tenant_id


# ---------------------------------------------------------------------------
# 1. Tenant branding (PV-11.4)
# ---------------------------------------------------------------------------


def _allow_rename(client: TestClient, platform_admin: dict, tenant_id: str, allowed: bool = True) -> None:
    response = client.patch(
        f"/api/v1/platform/tenants/{tenant_id}/brand-rename",
        headers=platform_admin["headers"],
        json={"allowed": allowed},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["brand_rename_allowed"] is allowed


def test_branding_name_is_locked_until_a_platform_admin_allows_it(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _setup_admin(client, platform_admin)
    assert client.get("/api/v1/settings/branding").json()["data"]["can_rename"] is False

    blocked = client.put("/api/v1/settings/branding", json={"display_name": "My Own Name"})
    assert blocked.status_code == 403, blocked.text
    assert client.get("/api/v1/settings/branding").json()["data"]["display_name"] is None

    # Colour is not the application name: still editable, and re-sending the unchanged name is fine.
    colour = client.put(
        "/api/v1/settings/branding", json={"display_name": "", "primary_color": "#112233"}
    )
    assert colour.status_code == 200, colour.text

    _allow_rename(client, platform_admin, tenant_id)
    allowed = client.put("/api/v1/settings/branding", json={"display_name": "My Own Name"})
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["data"]["can_rename"] is True
    assert allowed.json()["data"]["display_name"] == "My Own Name"

    # Switching it off again blocks further changes but keeps the saved name.
    _allow_rename(client, platform_admin, tenant_id, allowed=False)
    again = client.put("/api/v1/settings/branding", json={"display_name": "Another"})
    assert again.status_code == 403, again.text
    assert client.get("/api/v1/settings/branding").json()["data"]["display_name"] == "My Own Name"


def test_branding_round_trips(client: TestClient, platform_admin: dict) -> None:
    tenant_id = _setup_admin(client, platform_admin)
    _allow_rename(client, platform_admin, tenant_id)

    response = client.put(
        "/api/v1/settings/branding",
        json={"display_name": "Horizon Insurance Co.", "primary_color": "#1a2b3c"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["display_name"] == "Horizon Insurance Co."
    assert data["primary_color"] == "#1a2b3c"
    assert data["has_logo"] is False

    read_back = client.get("/api/v1/settings/branding").json()["data"]
    assert read_back["display_name"] == "Horizon Insurance Co."


def test_branding_update_requires_settings_manage_permission(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _setup_admin(client, platform_admin)
    client.post(
        "/api/v1/users",
        json={
            "email": "tester@horizon.com",
            "name": "Tester",
            "role": "tester",
            "password": "TesterPassw0rd!",
        },
    )
    _login_and_verify(client, tenant_id, "tester@horizon.com", "TesterPassw0rd!")

    # Any authenticated tenant member can READ branding (app shell needs
    # it for every user), but only tenant.settings.manage can write it.
    assert client.get("/api/v1/settings/branding").status_code == 200
    response = client.put("/api/v1/settings/branding", json={"display_name": "Should Not Apply"})
    assert response.status_code == 403, response.text


def test_branding_isolated_per_tenant(client: TestClient, platform_admin: dict) -> None:
    tenant_a = _setup_admin(client, platform_admin)
    _allow_rename(client, platform_admin, tenant_a)
    client.put("/api/v1/settings/branding", json={"display_name": "Tenant A Brand"})

    bootstrap_b = _bootstrap_tenant(
        client,
        platform_admin,
        tenant_name="Apex Insurance",
        admin_email="admin@apex.com",
    )
    _login_and_verify(client, bootstrap_b["tenant"]["id"], "admin@apex.com", "AdminPassw0rd!")
    tenant_b_branding = client.get("/api/v1/settings/branding").json()["data"]
    assert tenant_b_branding["display_name"] is None

    _login_and_verify(client, tenant_a, "admin@horizon.com", "AdminPassw0rd!")
    branding_a = client.get("/api/v1/settings/branding").json()["data"]
    assert branding_a["display_name"] == "Tenant A Brand"


def test_logo_upload_and_download_round_trip(client: TestClient, platform_admin: dict) -> None:
    _setup_admin(client, platform_admin)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
        b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    upload = client.post(
        "/api/v1/settings/branding/logo",
        files={"file": ("logo.png", png_bytes, "image/png")},
    )
    assert upload.status_code == 200, upload.text
    assert upload.json()["data"]["has_logo"] is True

    download = client.get("/api/v1/settings/branding/logo")
    assert download.status_code == 200
    assert download.content == png_bytes
    assert download.headers["content-type"] == "image/png"


def test_logo_upload_rejects_unsupported_type(client: TestClient, platform_admin: dict) -> None:
    _setup_admin(client, platform_admin)
    response = client.post(
        "/api/v1/settings/branding/logo",
        files={"file": ("payload.txt", b"not an image", "text/plain")},
    )
    assert response.status_code == 422, response.text


# ---------------------------------------------------------------------------
# 2. IP allowlist (PV-11.3)
# ---------------------------------------------------------------------------


def test_ip_allowlist_defaults_to_unrestricted(client: TestClient, platform_admin: dict) -> None:
    _setup_admin(client, platform_admin)
    assert client.get("/api/v1/settings").json()["data"]["ip_allowlist"] == []
    # TestClient's requests always look like the same loopback address --
    # with no allowlist set, every one of them must succeed, as asserted
    # throughout this whole test module already.


def test_ip_allowlist_blocks_requests_outside_it(client: TestClient, platform_admin: dict) -> None:
    _setup_admin(client, platform_admin)
    update = client.patch("/api/v1/settings", json={"ip_allowlist": ["10.0.0.0/8"]})
    assert update.status_code == 200, update.text

    # Starlette's TestClient reports a literal "testclient" host, not a
    # real IP -- patched here to exercise the actual CIDR-matching logic
    # end-to-end rather than only the "can't parse the caller's IP" path.
    with patch("app.core.auth.client_ip", return_value="203.0.113.5"):
        blocked = client.get("/api/v1/settings")
    assert blocked.status_code == 403, blocked.text
    assert "allowlist" in blocked.json()["error"]["message"]


def test_ip_allowlist_allows_matching_cidr(client: TestClient, platform_admin: dict) -> None:
    _setup_admin(client, platform_admin)
    update = client.patch("/api/v1/settings", json={"ip_allowlist": ["203.0.113.0/24"]})
    assert update.status_code == 200, update.text
    with patch("app.core.auth.client_ip", return_value="203.0.113.5"):
        assert client.get("/api/v1/settings").status_code == 200


def test_ip_allowlist_rejects_malformed_cidr(client: TestClient, platform_admin: dict) -> None:
    _setup_admin(client, platform_admin)
    response = client.patch("/api/v1/settings", json={"ip_allowlist": ["not-a-cidr"]})
    assert response.status_code == 422, response.text


def test_ip_allowlist_enforced_at_login_too(client: TestClient, platform_admin: dict) -> None:
    tenant_id = _setup_admin(client, platform_admin)
    client.patch("/api/v1/settings", json={"ip_allowlist": ["10.0.0.0/8"]})
    client.post("/api/v1/auth/logout")

    response = client.post(
        "/api/v1/auth/login",
        json={"tenant_id": tenant_id, "email": "admin@horizon.com", "password": "AdminPassw0rd!"},
    )
    assert response.status_code == 403, response.text


def test_ip_allowlist_is_isolated_per_tenant(client: TestClient, platform_admin: dict) -> None:
    _setup_admin(client, platform_admin)
    client.patch("/api/v1/settings", json={"ip_allowlist": ["10.0.0.0/8"]})

    bootstrap_b = _bootstrap_tenant(
        client, platform_admin, tenant_name="Apex Insurance", admin_email="admin@apex.com"
    )
    login_b = client.post(
        "/api/v1/auth/login",
        json={
            "tenant_id": bootstrap_b["tenant"]["id"],
            "email": "admin@apex.com",
            "password": "AdminPassw0rd!",
        },
    )
    # Tenant B has no allowlist of its own -- tenant A's restriction must
    # never leak across.
    assert login_b.status_code == 200, login_b.text


# ---------------------------------------------------------------------------
# 3. Data residency readiness (PV-11.6)
# ---------------------------------------------------------------------------


def test_data_region_set_at_creation(client: TestClient, platform_admin: dict) -> None:
    bootstrap = _bootstrap_tenant(client, platform_admin, data_region="eu")
    assert bootstrap["tenant"]["data_region"] == "eu"


def test_data_region_defaults_to_us(client: TestClient, platform_admin: dict) -> None:
    bootstrap = _bootstrap_tenant(client, platform_admin)
    assert bootstrap["tenant"]["data_region"] == "us"


def test_data_region_is_platform_admin_only(client: TestClient, platform_admin: dict) -> None:
    tenant_id = _setup_admin(client, platform_admin)
    # No tenant-facing endpoint exposes writing this -- only reading it
    # (via /settings, indirectly) and the platform-admin PATCH route can.
    response = client.patch(
        f"/api/v1/platform/tenants/{tenant_id}/data-region",
        json={"data_region": "apac"},
    )
    assert response.status_code == 401, response.text  # no platform Basic auth supplied

    admin_response = client.patch(
        f"/api/v1/platform/tenants/{tenant_id}/data-region",
        headers=platform_admin["headers"],
        json={"data_region": "apac"},
    )
    assert admin_response.status_code == 200, admin_response.text
    assert admin_response.json()["data"]["data_region"] == "apac"


# ---------------------------------------------------------------------------
# 4. Tenant-wide data export (PV-11.5)
# ---------------------------------------------------------------------------


def test_tenant_export_produces_a_valid_archive_with_expected_contents(
    client: TestClient, platform_admin: dict, db_session
) -> None:
    _setup_admin(client, platform_admin)
    client.post(
        "/api/v1/users",
        json={
            "email": "tester@horizon.com",
            "name": "Tester",
            "role": "tester",
            "password": "TesterPassw0rd!",
        },
    )

    enqueue = client.post("/api/v1/export")
    assert enqueue.status_code == 200, enqueue.text
    job_id = enqueue.json()["data"]["job_id"]

    claimed = job_service.run_once(db_session)
    assert claimed is True

    status = client.get(f"/api/v1/export/jobs/{job_id}").json()["data"]
    assert status["status"] == "succeeded"
    assert status["result"]["manifest"]["users"] == 2  # admin + tester

    download = client.get(f"/api/v1/export/jobs/{job_id}/download")
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"

    with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
        names = set(archive.namelist())
        assert "manifest.json" in names
        assert "users.json" in names
        users_payload = archive.read("users.json").decode()
        assert "tester@horizon.com" in users_payload
        assert "password_hash" not in users_payload  # never exported


def test_tenant_export_never_includes_another_tenants_data(
    client: TestClient, platform_admin: dict, db_session
) -> None:
    tenant_a = _setup_admin(client, platform_admin)

    bootstrap_b = _bootstrap_tenant(
        client, platform_admin, tenant_name="Apex Insurance", admin_email="admin@apex.com"
    )
    _login_and_verify(client, bootstrap_b["tenant"]["id"], "admin@apex.com", "AdminPassw0rd!")
    client.post(
        "/api/v1/users",
        json={
            "email": "apex-only@apex.com",
            "name": "Apex Only",
            "role": "tester",
            "password": "TesterPassw0rd!",
        },
    )

    _login_and_verify(client, tenant_a, "admin@horizon.com", "AdminPassw0rd!")
    job_id = client.post("/api/v1/export").json()["data"]["job_id"]
    job_service.run_once(db_session)

    download = client.get(f"/api/v1/export/jobs/{job_id}/download")
    with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
        users_payload = archive.read("users.json").decode()
    assert "apex-only@apex.com" not in users_payload


def test_export_requires_settings_manage_permission(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _setup_admin(client, platform_admin)
    client.post(
        "/api/v1/users",
        json={
            "email": "tester@horizon.com",
            "name": "Tester",
            "role": "tester",
            "password": "TesterPassw0rd!",
        },
    )
    _login_and_verify(client, tenant_id, "tester@horizon.com", "TesterPassw0rd!")
    assert client.post("/api/v1/export").status_code == 403
