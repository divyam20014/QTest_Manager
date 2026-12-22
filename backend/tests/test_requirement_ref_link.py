"""The "Requirement / User Story ID" typed on a test case is resolved to a real link when it
names a requirement of the same project (by display ID), on create, edit and CSV import."""

import io

from fastapi.testclient import TestClient

from tests.test_csv_import import DEFAULT_DESCRIPTION, HEADER
from tests.test_requirement_details import _requirement
from tests.test_task_planning import _ok
from tests.test_test_case_standard import STRICT, create_case, setup_env

API = "/api/v1"


def _linked_case_ids(client: TestClient, requirement: dict) -> list[str]:
    detail = _ok(client.get(f"{API}/requirements/{requirement['id']}"))
    return [link["test_case_id"] for link in detail["linked_test_cases"]]


def test_a_new_test_case_naming_a_requirement_is_linked_to_it(
    client: TestClient, platform_admin: dict
) -> None:
    env = setup_env(client, platform_admin)
    requirement = _requirement(client, env["project_id"], "Claims are validated")

    case = create_case(client, env, requirement_ref=requirement["display_id"].lower())

    assert _linked_case_ids(client, requirement) == [case["id"]]


def test_naming_a_requirement_on_edit_links_it_and_naming_it_twice_links_once(
    client: TestClient, platform_admin: dict
) -> None:
    env = setup_env(client, platform_admin)
    requirement = _requirement(client, env["project_id"], "Claims are validated")
    case = create_case(client, env)
    assert _linked_case_ids(client, requirement) == []

    for _ in range(2):
        response = client.patch(
            f"{API}/test-cases/{case['id']}",
            json={
                "requirement_ref": f"{requirement['display_id']}, TBD-9",
                "row_version": _ok(client.get(f"{API}/test-cases/{case['id']}"))["row_version"],
            },
            headers=STRICT,
        )
        assert response.status_code == 200, response.text

    assert _linked_case_ids(client, requirement) == [case["id"]]


def test_an_unknown_reference_is_kept_as_text_and_links_nothing(
    client: TestClient, platform_admin: dict
) -> None:
    env = setup_env(client, platform_admin)
    requirement = _requirement(client, env["project_id"], "Claims are validated")

    case = create_case(client, env, requirement_ref="JIRA-1234")

    assert case["requirement_ref"] == "JIRA-1234"
    assert _linked_case_ids(client, requirement) == []


def test_a_csv_import_links_the_requirement_named_in_a_row(
    client: TestClient, platform_admin: dict
) -> None:
    env = setup_env(client, platform_admin)
    project = _ok(client.get(f"{API}/projects/{env['project_id']}"))
    requirement = _requirement(client, env["project_id"], "Claims are validated")
    row = (
        f'"Imported case","Claims","","{project["name"]}","Medium","Draft",'
        f'"{DEFAULT_DESCRIPTION}","","","User exists","user=alice","","Do it|Done",'
        f'"{requirement["display_id"]}","User is signed in"\n'
    )
    csv_text = HEADER + ",Requirement ID,Expected Result\n" + row
    files = {"file": ("i.csv", io.BytesIO(csv_text.encode()), "text/csv")}
    response = client.post(f"{API}/test-cases/import", files=files)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["created_count"] == 1, response.json()["data"]

    assert len(_linked_case_ids(client, requirement)) == 1
