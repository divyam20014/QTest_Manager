"""1.11 (audit F15, F16): the people who need to know hear about a fix, a task given to them
and a signed release, without anyone having to go and look."""

from fastapi.testclient import TestClient

from tests.test_notifications import _create_user, _login_and_verify, _setup_admin_and_project

API = "/api/v1"


def _person(client: TestClient, project_id: str, email: str, role: str = "tester") -> tuple:
    password = "TesterPassw0rd!"
    user_id = _create_user(client, email, email.split("@")[0], role, password)
    client.post(f"{API}/projects/{project_id}/members", json={"user_id": user_id})
    return user_id, email, password


def _as(client: TestClient, tenant_id: str, email: str, password: str) -> TestClient:
    other = TestClient(client.app)
    _login_and_verify(other, tenant_id, email, password)
    return other


def _mine(c: TestClient) -> list[dict]:
    return c.get(f"{API}/notifications").json()["data"]


def test_the_reporter_hears_when_their_defect_is_fixed(client, platform_admin) -> None:
    tenant_id, project_id = _setup_admin_and_project(client, platform_admin)
    _, email, password = _person(client, project_id, "tester@horizon.com")
    tester = _as(client, tenant_id, email, password)
    defect = tester.post(
        f"{API}/defects", json={"project_id": project_id, "title": "Payout bug", "severity": "High"}
    ).json()["data"]

    for status in ("Open", "Fixed"):
        assert (
            client.patch(f"{API}/defects/{defect['id']}/status", json={"status": status})
        ).status_code == 200

    fixed = [n for n in _mine(tester) if n["type"] == "defect_fixed"]
    assert len(fixed) == 1
    assert fixed[0]["entity_type"] == "defect"
    assert fixed[0]["entity_id"] == defect["id"]
    assert "Payout bug" in fixed[0]["body"]


def test_fixing_your_own_defect_does_not_notify_you(client, platform_admin) -> None:
    _, project_id = _setup_admin_and_project(client, platform_admin)
    defect = client.post(
        f"{API}/defects", json={"project_id": project_id, "title": "Own bug", "severity": "Low"}
    ).json()["data"]
    for status in ("Open", "Fixed"):
        client.patch(f"{API}/defects/{defect['id']}/status", json={"status": status})
    assert _mine(client) == []


def test_a_task_given_to_someone_notifies_them_once(client, platform_admin) -> None:
    tenant_id, project_id = _setup_admin_and_project(client, platform_admin)
    user_id, email, password = _person(client, project_id, "dev@horizon.com")

    created = client.post(
        f"{API}/projects/{project_id}/tasks", json={"title": "Build login", "assignee_id": user_id}
    )
    assert created.status_code in (200, 201), created.text
    task = created.json()["data"]

    dev = _as(client, tenant_id, email, password)
    got = [n for n in _mine(dev) if n["type"] == "task_assigned"]
    assert len(got) == 1
    assert got[0]["entity_type"] == "task"
    assert got[0]["entity_id"] == task["id"]
    assert got[0]["project_id"] == project_id  # so the bell can link to it

    # Saving the same assignee again is not a new assignment.
    client.patch(
        f"{API}/tasks/{task['id']}", json={"assignee_id": user_id, "title": "Build login!"}
    )
    assert len([n for n in _mine(dev) if n["type"] == "task_assigned"]) == 1


def test_reassigning_a_task_notifies_the_new_assignee_only(client, platform_admin) -> None:
    tenant_id, project_id = _setup_admin_and_project(client, platform_admin)
    first_id, first_email, password = _person(client, project_id, "first@horizon.com")
    second_id, second_email, _ = _person(client, project_id, "second@horizon.com")
    task = client.post(
        f"{API}/projects/{project_id}/tasks", json={"title": "Build login", "assignee_id": first_id}
    ).json()["data"]

    client.patch(f"{API}/tasks/{task['id']}", json={"assignee_id": second_id})

    second = _as(client, tenant_id, second_email, password)
    assert [n["type"] for n in _mine(second)] == ["task_assigned"]
    first = _as(client, tenant_id, first_email, password)
    assert len([n for n in _mine(first) if n["type"] == "task_assigned"]) == 1  # the first one


def test_assigning_a_task_to_yourself_or_nobody_does_not_notify(client, platform_admin) -> None:
    _, project_id = _setup_admin_and_project(client, platform_admin)
    me = client.get(f"{API}/auth/me").json()["data"]["user_id"]
    client.post(f"{API}/projects/{project_id}/tasks", json={"title": "Mine", "assignee_id": me})
    client.post(f"{API}/projects/{project_id}/tasks", json={"title": "Nobody's"})
    assert _mine(client) == []


def test_the_project_manager_hears_when_a_release_is_signed_off(client, platform_admin) -> None:
    tenant_id, project_id = _setup_admin_and_project(client, platform_admin)
    manager_id, email, password = _person(client, project_id, "pm@horizon.com", "manager")
    updated = client.patch(f"{API}/projects/{project_id}", json={"manager_user_id": manager_id})
    assert updated.status_code == 200, updated.text
    release = client.post(f"{API}/projects/{project_id}/releases", json={"name": "1.0"}).json()[
        "data"
    ]

    signed = client.post(f"{API}/releases/{release['id']}/sign-off", json={})
    assert signed.status_code in (200, 201), signed.text

    pm = _as(client, tenant_id, email, password)
    got = [n for n in _mine(pm) if n["type"] == "release_signed_off"]
    assert len(got) == 1
    assert got[0]["entity_type"] == "release"
    assert got[0]["entity_id"] == release["id"]
    assert got[0]["project_id"] == project_id
    assert "1.0" in got[0]["body"]
