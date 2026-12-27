"""Onboarding: the role checklist and the bulk user invite."""

from fastapi.testclient import TestClient

from tests.test_execution import (
    _bootstrap_tenant,
    _create_project,
    _create_user,
    _login_and_verify,
    _sample_steps,
)

TESTER = ("tester@horizon.com", "TesterPassw0rd!")


def _admin(client: TestClient, platform_admin: dict) -> str:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    return tenant_id


def _as(client: TestClient, tenant_id: str, creds: tuple[str, str]) -> TestClient:
    other = TestClient(client.app)
    _login_and_verify(other, tenant_id, creds[0], creds[1])
    return other


def _bulk(client: TestClient, rows: list[dict], dry_run: bool = False):
    return client.post("/api/v1/users/invite/bulk", json={"rows": rows, "dry_run": dry_run})


def test_bulk_invite_reports_each_row_on_its_own(client: TestClient, platform_admin: dict) -> None:
    _admin(client, platform_admin)
    rows = [
        {"email": "dev1@horizon.com", "name": "Dev One", "role": "Developer"},
        {"email": "qa1@horizon.com", "name": "QA One", "role": "tester"},
        {"email": "pm1@horizon.com", "name": "PM One", "role": "PM"},
        {"email": "not-an-email", "name": "Broken", "role": "tester"},
        {"email": "qa1@horizon.com", "name": "QA Again", "role": "tester"},
        {"email": "who@horizon.com", "name": "Who", "role": "wizard"},
        {"email": "admin@horizon.com", "name": "Admin A", "role": "tester"},
        {"email": "noname@horizon.com", "name": "  ", "role": "tester"},
    ]
    response = _bulk(client, rows)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    statuses = [r["status"] for r in data["results"]]
    assert statuses == ["invited", "invited", "invited"] + ["error"] * 5
    assert data["invited"] == 3
    assert data["failed"] == 5
    messages = {r["row"]: r["message"] for r in data["results"] if r["status"] == "error"}
    assert messages[4] == "Invalid email"
    assert "Duplicate" in messages[5]
    assert "wizard" in messages[6]
    assert "already exists" in messages[7]
    assert messages[8] == "Name is required"

    # A token (simulated delivery) lets the invitee set a password and sign in.
    token = data["results"][0]["invite_token"]
    assert token
    accepted = client.post(
        f"/api/v1/users/invite/{token}/accept", json={"password": "NewPassw0rd!x"}
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["data"]["role"] == "tester"


def test_bulk_invite_dry_run_creates_nothing(client: TestClient, platform_admin: dict) -> None:
    _admin(client, platform_admin)
    rows = [
        {"email": "dev1@horizon.com", "name": "Dev One", "role": "developer"},
        {"email": "bad", "name": "Bad", "role": "tester"},
    ]
    preview = _bulk(client, rows, dry_run=True).json()["data"]
    assert [r["status"] for r in preview["results"]] == ["ready", "error"]
    assert all(r["invite_token"] is None for r in preview["results"])

    # Nothing was created, so the same row still goes through for real.
    real = _bulk(client, rows[:1]).json()["data"]
    assert real["results"][0]["status"] == "invited"

    # ...and a second upload now finds the pending invite.
    again = _bulk(client, rows[:1]).json()["data"]
    assert again["results"][0]["status"] == "error"
    assert "pending" in again["results"][0]["message"]


def test_bulk_invite_adds_people_to_the_projects_named_in_the_row(
    client: TestClient, platform_admin: dict
) -> None:
    _admin(client, platform_admin)
    apex = _create_project(client)
    rows = [
        {
            "email": "dev1@horizon.com",
            "name": "Dev One",
            "role": "tester",
            "projects": f"  {apex['name'].upper()} ; {apex['name']} ",  # case, spaces, repeats
        },
        {"email": "dev2@horizon.com", "name": "Dev Two", "role": "tester", "projects": "No Such"},
        {"email": "dev3@horizon.com", "name": "Dev Three", "role": "tester"},
    ]
    preview = _bulk(client, rows, dry_run=True).json()["data"]
    assert [r["status"] for r in preview["results"]] == ["ready", "error", "ready"]
    assert "No Such" in preview["results"][1]["message"]

    data = _bulk(client, rows).json()["data"]
    assert [r["status"] for r in data["results"]] == ["invited", "error", "invited"]

    accepted = client.post(
        f"/api/v1/users/invite/{data['results'][0]['invite_token']}/accept",
        json={"password": "NewPassw0rd!x"},
    )
    assert accepted.status_code == 200, accepted.text
    new_id = accepted.json()["data"]["id"]
    members = client.get(f"/api/v1/projects/{apex['id']}/members").json()["data"]
    assert new_id in {m["user_id"] for m in members}
    # The row without a projects column joins nothing.
    other = client.post(
        f"/api/v1/users/invite/{data['results'][2]['invite_token']}/accept",
        json={"password": "NewPassw0rd!x"},
    ).json()["data"]["id"]
    assert other not in {m["user_id"] for m in members}


def test_bulk_invite_needs_user_manage(client: TestClient, platform_admin: dict) -> None:
    tenant_id = _admin(client, platform_admin)
    _create_user(client, TESTER[0], "Tester One", "tester", TESTER[1])
    tester = _as(client, tenant_id, TESTER)
    response = _bulk(tester, [{"email": "x@horizon.com", "name": "X", "role": "tester"}])
    assert response.status_code == 403
    assert TestClient(client.app).post(
        "/api/v1/users/invite/bulk", json={"rows": []}
    ).status_code in (401, 422)


def test_bulk_invite_rejects_empty_and_oversized_uploads(
    client: TestClient, platform_admin: dict
) -> None:
    _admin(client, platform_admin)
    assert _bulk(client, []).status_code == 422
    too_many = [{"email": f"u{i}@horizon.com", "name": "U", "role": "tester"} for i in range(501)]
    assert _bulk(client, too_many).status_code == 422


def test_checklist_requires_sign_in(client: TestClient) -> None:
    assert client.get("/api/v1/onboarding/checklist").status_code == 401


def test_tester_checklist_follows_real_activity(client: TestClient, platform_admin: dict) -> None:
    tenant_id = _admin(client, platform_admin)
    project = _create_project(client)
    tester_id = _create_user(client, TESTER[0], "Tester One", "tester", TESTER[1])
    client.post(f"/api/v1/projects/{project['id']}/members", json={"user_id": tester_id})
    tester = _as(client, tenant_id, TESTER)

    start = tester.get("/api/v1/onboarding/checklist").json()["data"]
    assert start["role"] == "tester"
    assert [s["key"] for s in start["steps"]] == ["write_case", "run_test", "log_defect"]
    assert start["completed"] == 0 and start["is_complete"] is False

    created = tester.post(
        f"/api/v1/projects/{project['id']}/test-cases",
        json={"title": "First case", "priority": "High", "steps": _sample_steps()},
    )
    assert created.status_code == 200, created.text

    after = tester.get("/api/v1/onboarding/checklist").json()["data"]
    done = {s["key"]: s["done"] for s in after["steps"]}
    assert done == {"write_case": True, "run_test": False, "log_defect": False}
    assert after["completed"] == 1 and after["total"] == 3


def test_admin_checklist_has_its_own_steps(client: TestClient, platform_admin: dict) -> None:
    _admin(client, platform_admin)
    start = client.get("/api/v1/onboarding/checklist").json()["data"]
    assert start["role"] == "admin"
    assert [s["key"] for s in start["steps"]] == ["create_project", "invite_user", "write_case"]
    assert start["completed"] == 0

    _create_project(client)
    _bulk(client, [{"email": "dev1@horizon.com", "name": "Dev One", "role": "tester"}])
    after = client.get("/api/v1/onboarding/checklist").json()["data"]
    done = {s["key"]: s["done"] for s in after["steps"]}
    assert done == {"create_project": True, "invite_user": True, "write_case": False}


def test_checklist_steps_point_at_pages_that_exist() -> None:
    """Every role's steps link to the current routes (the repository lives at /test-repository)."""
    from app.services import onboarding_service as svc

    known = {
        "/test-repository",
        "/my-work",
        "/defects/new",
        "/test-runs",
        "/projects",
        "/admin/users",
    }
    for steps in (svc._TESTER, svc._MANAGER, svc._ADMIN):
        for key, _title, _hint, path, _check in steps:
            assert path in known, f"{key} points at {path}"
    assert not any(step[3] == "/test-cases" for step in svc._TESTER + svc._MANAGER + svc._ADMIN)
