"""An invite can name the projects the person joins, so they do not arrive to an empty
workspace (audit F9)."""

from uuid import uuid4

from fastapi.testclient import TestClient

from tests.test_csv_import import _create_project
from tests.test_user_invites import _setup_admin

API = "/api/v1"
PW = "NewHirePassw0rd!"


def _invite(client: TestClient, **extra):
    return client.post(
        f"{API}/users/invite",
        json={"email": "newhire@horizon.com", "name": "New Hire", "role": "tester", **extra},
    )


def _member_ids(client: TestClient, project_id: str) -> set[str]:
    rows = client.get(f"{API}/projects/{project_id}/members").json()["data"]
    return {r["user_id"] for r in rows}


def test_accepting_an_invite_adds_the_person_to_the_named_projects(
    client: TestClient, platform_admin: dict
) -> None:
    _setup_admin(client, platform_admin)
    named = _create_project(client, "Named project")
    other = _create_project(client, "Other project")

    invite = _invite(client, project_ids=[named["id"]])
    assert invite.status_code == 200, invite.text
    accept = client.post(
        f"{API}/users/invite/{invite.json()['data']['invite_token']}/accept", json={"password": PW}
    )
    assert accept.status_code == 200, accept.text
    user_id = accept.json()["data"]["id"]

    assert user_id in _member_ids(client, named["id"])
    assert user_id not in _member_ids(client, other["id"])


def test_an_invite_naming_an_unknown_project_is_refused_up_front(
    client: TestClient, platform_admin: dict
) -> None:
    _setup_admin(client, platform_admin)

    response = _invite(client, project_ids=[str(uuid4())])

    assert response.status_code in (404, 422), response.text
    # Nothing was created: the same email can still be invited properly.
    assert _invite(client).status_code == 200


def test_an_invite_without_projects_behaves_as_before(
    client: TestClient, platform_admin: dict
) -> None:
    _setup_admin(client, platform_admin)
    project = _create_project(client, "Some project")
    invite = _invite(client)
    accept = client.post(
        f"{API}/users/invite/{invite.json()['data']['invite_token']}/accept", json={"password": PW}
    )
    assert accept.status_code == 200
    assert accept.json()["data"]["id"] not in _member_ids(client, project["id"])
