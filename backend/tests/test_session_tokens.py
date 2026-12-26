"""5.4 (C10): the session cookie is a random secret whose SHA-256 is stored, not the row id.

Before, the cookie value was the `sessions.id` UUID itself: anyone who could read the table (a
backup, a replica, a SQL-injection) could sign in as any user, and the same id was listed back
by `GET /auth/sessions`. The id is now only a label; the credential is the cookie.
"""

import hashlib
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from tests.test_auth_flow import _bootstrap_tenant, _login_and_verify


def _signed_in(client: TestClient, platform_admin: dict) -> str:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    return tenant_id


def _current_session(client: TestClient) -> dict:
    sessions = client.get("/api/v1/auth/sessions").json()["data"]["sessions"]
    return next(s for s in sessions if s["is_current"])


def test_cookie_is_a_secret_not_the_session_id(client: TestClient, platform_admin: dict) -> None:
    _signed_in(client, platform_admin)
    cookie = client.cookies.get("qth_session")
    assert cookie
    assert cookie != _current_session(client)["id"]
    # It is not a UUID at all, and carries enough randomness (32 bytes, url-safe base64).
    try:
        UUID(cookie)
        raise AssertionError("cookie must not be a UUID")
    except ValueError:
        pass
    assert len(cookie) >= 43


def test_only_the_hash_of_the_cookie_is_stored(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    tenant_id = _signed_in(client, platform_admin)
    cookie = client.cookies.get("qth_session")
    expected = hashlib.sha256(cookie.encode()).hexdigest()
    with owner_engine.connect() as conn:
        hashes = (
            conn.execute(
                text(
                    "SELECT token_hash FROM sessions "
                    "WHERE tenant_id = :t AND revoked_at IS NULL AND mfa_verified"
                ),
                {"t": tenant_id},
            )
            .scalars()
            .all()
        )
        leaked = conn.execute(
            text("SELECT count(*) FROM sessions WHERE token_hash = :c OR id::text = :c"),
            {"c": cookie},
        ).scalar_one()
    assert hashes == [expected]
    assert leaked == 0


def test_session_id_is_not_a_credential(client: TestClient, platform_admin: dict) -> None:
    _signed_in(client, platform_admin)
    session_id = _current_session(client)["id"]
    other = TestClient(client.app)
    assert other.get("/api/v1/auth/me", cookies={"qth_session": session_id}).status_code == 401


def test_stored_hash_is_not_a_credential(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    tenant_id = _signed_in(client, platform_admin)
    with owner_engine.connect() as conn:
        stored = conn.execute(
            text("SELECT token_hash FROM sessions WHERE tenant_id = :t AND mfa_verified"),
            {"t": tenant_id},
        ).scalar_one()
    other = TestClient(client.app)
    assert other.get("/api/v1/auth/me", cookies={"qth_session": stored}).status_code == 401


def test_session_listed_by_id_can_still_be_revoked(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _signed_in(client, platform_admin)
    second = TestClient(client.app)
    _login_and_verify(second, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    other_id = next(
        s["id"]
        for s in client.get("/api/v1/auth/sessions").json()["data"]["sessions"]
        if not s["is_current"]
    )
    assert client.delete(f"/api/v1/auth/sessions/{other_id}").status_code == 200
    assert second.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 200


def test_session_from_before_the_upgrade_still_works_until_it_expires(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    """A row without a hash was issued by the old code, with its id as the cookie. It keeps
    working for its remaining life (at most the 24 h absolute limit) so a deploy does not sign
    everyone out. Remove this fallback, and this test, one release later."""
    tenant_id = _signed_in(client, platform_admin)
    session_id = _current_session(client)["id"]
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE sessions SET token_hash = NULL WHERE id = :i"), {"i": session_id})
    legacy = TestClient(client.app)
    assert legacy.get("/api/v1/auth/me", cookies={"qth_session": session_id}).status_code == 200
    assert tenant_id


def test_logout_ends_a_hashed_session(client: TestClient, platform_admin: dict) -> None:
    _signed_in(client, platform_admin)
    assert client.post("/api/v1/auth/logout").status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_default_idle_window_is_one_hour() -> None:
    assert get_settings().session_ttl_minutes == 60


def test_idle_session_expires_after_the_window(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    tenant_id = _signed_in(client, platform_admin)
    window = get_settings().session_ttl_minutes
    for minutes, expected in ((window - 1, 200), (window + 1, 401)):
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE sessions SET last_seen_at = now() - make_interval(mins => :m) "
                    "WHERE tenant_id = :t"
                ),
                {"m": minutes, "t": tenant_id},
            )
        assert client.get("/api/v1/auth/me").status_code == expected
