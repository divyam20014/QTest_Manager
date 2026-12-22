"""A defect shows the requirements it puts at risk, and a requirement shows the defects
found against it. Both go through the test case the requirement is linked to."""

from fastapi.testclient import TestClient

from tests.test_defect_standard import make_defect
from tests.test_notifications import _login_and_verify
from tests.test_requirement_details import _requirement
from tests.test_task_planning import _ok
from tests.test_test_case_standard import create_case, setup_env

API = "/api/v1"


def _world(client: TestClient, platform_admin: dict) -> dict:
    env = setup_env(client, platform_admin)
    case = create_case(client, env)
    requirement = _requirement(client, env["project_id"], "Claims are validated in 48 hours")
    _ok(
        client.post(
            f"{API}/requirements/{requirement['id']}/test-cases",
            json={"test_case_id": case["id"]},
        )
    )
    return {**env, "case": case, "requirement": requirement}


def test_a_defect_lists_the_requirements_linked_to_its_test_case(
    client: TestClient, platform_admin: dict
) -> None:
    world = _world(client, platform_admin)
    defect = make_defect(client, world, test_case_id=world["case"]["id"])

    rows = _ok(client.get(f"{API}/defects/{defect['id']}/requirements"))

    assert [(r["id"], r["title"], r["project_id"]) for r in rows] == [
        (
            world["requirement"]["id"],
            "Claims are validated in 48 hours",
            world["project_id"],
        )
    ]


def test_a_defect_without_a_linked_requirement_lists_none(
    client: TestClient, platform_admin: dict
) -> None:
    world = _world(client, platform_admin)
    defect = make_defect(client, world)  # no test case

    assert _ok(client.get(f"{API}/defects/{defect['id']}/requirements")) == []


def test_a_requirement_lists_the_defects_found_through_its_test_cases(
    client: TestClient, platform_admin: dict
) -> None:
    world = _world(client, platform_admin)
    defect = make_defect(client, world, test_case_id=world["case"]["id"])
    make_defect(client, world, title="An unrelated defect")  # not through the test case

    rows = _ok(client.get(f"{API}/requirements/{world['requirement']['id']}/defects"))

    assert [(r["id"], r["status"], r["severity"]) for r in rows] == [
        (defect["id"], defect["status"], "Major")
    ]


def test_a_tester_not_on_the_project_cannot_read_a_defects_requirements(
    client: TestClient, platform_admin: dict
) -> None:
    world = _world(client, platform_admin)
    defect = make_defect(client, world, test_case_id=world["case"]["id"])
    response = client.post(
        f"{API}/users",
        json={
            "email": "outsider@std.example.com",
            "name": "Outsider",
            "role": "tester",
            "password": "TesterPassw0rd!",
        },
    )
    assert response.status_code == 200, response.text
    outsider = TestClient(client.app)
    _login_and_verify(outsider, world["tenant_id"], "outsider@std.example.com", "TesterPassw0rd!")

    assert outsider.get(f"{API}/defects/{defect['id']}/requirements").status_code in (403, 404)
