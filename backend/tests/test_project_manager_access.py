"""A project's linked manager account is a member of the project, so the person named as
its manager can open it (the form says they can sign in and see the project)."""

from fastapi.testclient import TestClient

from tests.test_notifications import (
    _bootstrap_tenant,
    _create_user,
    _login_and_verify,
)

API = "/api/v1"


def _project(client: TestClient, name: str, manager_user_id: str | None = None) -> dict:
    body = {
        "name": name,
        "domain": "Motor",
        "priority": "High",
        "manager_name": "Jane",
        "start_date": "2026-01-01",
        "end_date": "2026-12-31",
        "budget": "1000",
        "region": "NA",
    }
    if manager_user_id:
        body["manager_user_id"] = manager_user_id
    response = client.post(f"{API}/projects", json=body)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _member_ids(client: TestClient, project_id: str) -> list[str]:
    rows = client.get(f"{API}/projects/{project_id}/members").json()["data"]
    return [row["user_id"] for row in rows]


def _signed_in_admin(client: TestClient, platform_admin: dict) -> str:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    return tenant_id


def test_a_manager_linked_when_creating_a_project_becomes_a_member(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _signed_in_admin(client, platform_admin)
    manager_id = _create_user(client, "lead@horizon.com", "Lead", "tester", "LeadPassw0rd!!")

    project = _project(client, "Apex", manager_user_id=manager_id)

    assert manager_id in _member_ids(client, project["id"])
    lead = TestClient(client.app)
    _login_and_verify(lead, tenant_id, "lead@horizon.com", "LeadPassw0rd!!")
    visible = [p["id"] for p in lead.get(f"{API}/projects").json()["data"]["items"]]
    assert project["id"] in visible


def test_a_manager_linked_later_becomes_a_member_once(
    client: TestClient, platform_admin: dict
) -> None:
    _signed_in_admin(client, platform_admin)
    manager_id = _create_user(client, "lead@horizon.com", "Lead", "tester", "LeadPassw0rd!!")
    project = _project(client, "Apex")
    assert manager_id not in _member_ids(client, project["id"])

    for _ in range(2):  # saving the same manager again must not add a second row
        response = client.patch(
            f"{API}/projects/{project['id']}",
            json={
                "manager_user_id": manager_id,
                "expected_version": client.get(f"{API}/projects/{project['id']}").json()["data"][
                    "version"
                ],
            },
        )
        assert response.status_code == 200, response.text

    assert _member_ids(client, project["id"]).count(manager_id) == 1
