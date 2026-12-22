"""A mention only notifies someone who can open the record it is on. The notification
carries the comment text, so telling a tester who is not on the project would show them
words from a project they are not allowed to see."""

from fastapi.testclient import TestClient

from tests.test_notifications import (
    _create_test_case,
    _create_user,
    _login_and_verify,
    _setup_admin_and_project,
)


def _inbox(client: TestClient, tenant_id: str, email: str, password: str) -> list[dict]:
    other = TestClient(client.app)
    _login_and_verify(other, tenant_id, email, password)
    return other.get("/api/v1/notifications").json()["data"]


def test_a_mention_of_someone_outside_the_project_sends_no_notification(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id, project_id = _setup_admin_and_project(client, platform_admin)
    case = _create_test_case(client, project_id, "Confidential settlement flow")
    outsider_id = _create_user(
        client, "outsider@horizon.com", "Outsider", "tester", "TesterPassw0rd!"
    )

    response = client.post(
        f"/api/v1/test-cases/{case['id']}/comments",
        json={"body": "Secret detail about the settlement", "mentioned_user_ids": [outsider_id]},
    )

    assert response.status_code == 200, response.text  # the comment itself is still saved
    assert _inbox(client, tenant_id, "outsider@horizon.com", "TesterPassw0rd!") == []


def test_a_mention_of_a_project_member_still_notifies(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id, project_id = _setup_admin_and_project(client, platform_admin)
    case = _create_test_case(client, project_id, "Verify settlement")
    member_id = _create_user(client, "member@horizon.com", "Member", "tester", "TesterPassw0rd!")
    client.post(f"/api/v1/projects/{project_id}/members", json={"user_id": member_id})

    client.post(
        f"/api/v1/test-cases/{case['id']}/comments",
        json={"body": "Please look", "mentioned_user_ids": [member_id]},
    )

    inbox = _inbox(client, tenant_id, "member@horizon.com", "TesterPassw0rd!")
    assert [n["type"] for n in inbox] == ["mention"]


def test_a_mention_of_a_project_member_with_a_custom_role_still_notifies(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id, project_id = _setup_admin_and_project(client, platform_admin)
    case = _create_test_case(client, project_id, "Verify settlement")
    role = client.post(
        "/api/v1/roles",
        json={"name": "Case Author", "permission_codes": ["testcase.create"]},
    ).json()["data"]
    response = client.post(
        "/api/v1/users",
        json={
            "email": "author@horizon.com",
            "name": "Author",
            "role_id": role["id"],
            "password": "AuthorPassw0rd!",
        },
    )
    assert response.status_code == 200, response.text
    author_id = response.json()["data"]["id"]
    client.post(f"/api/v1/projects/{project_id}/members", json={"user_id": author_id})

    client.post(
        f"/api/v1/test-cases/{case['id']}/comments",
        json={"body": "Please look", "mentioned_user_ids": [author_id]},
    )

    inbox = _inbox(client, tenant_id, "author@horizon.com", "AuthorPassw0rd!")
    assert [n["type"] for n in inbox] == ["mention"]
