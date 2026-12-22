"""A run made from a suite takes the same context as any run: what it is run against and a due
date. Before this, an organization that requires an environment and build could never make a
run from a suite, because the request had nowhere to carry them."""

from fastapi.testclient import TestClient

from tests import test_run_context
from tests.test_run_context import API, _build, _ok, _require

# The fixture that creates the tenant, project, case and environment.
world = test_run_context.world


def _suite(client: TestClient, world: dict) -> dict:
    return _ok(
        client.post(
            f"{API}/projects/{world['project']}/test-suites",
            json={"name": "Smoke pack", "test_case_ids": [world["case"]]},
        )
    )


def test_a_run_from_a_suite_records_its_environment_build_and_due_date(
    client: TestClient,
    world: dict,
) -> None:
    suite = _suite(client, world)
    build = _build(client, world["project"])

    run = _ok(
        client.post(
            f"{API}/test-suites/{suite['id']}/create-run",
            json={
                "name": "Nightly smoke",
                "run_type": "Smoke",
                "environment_id": world["env"],
                "build_id": build["id"],
                "due_date": "2099-01-31",
            },
        )
    )

    assert (run["environment_name"], run["build_name"]) == ("Staging", "build-100")
    assert {c["due_date"] for c in run["cases"]} == {"2099-01-31"}


def test_a_run_from_a_suite_obeys_the_require_environment_and_build_setting(
    client: TestClient,
    world: dict,
) -> None:
    suite = _suite(client, world)
    _require(client)

    without = client.post(
        f"{API}/test-suites/{suite['id']}/create-run",
        json={"name": "No context", "run_type": "Smoke"},
    )
    assert without.status_code == 422, without.text

    build = _build(client, world["project"])
    with_context = client.post(
        f"{API}/test-suites/{suite['id']}/create-run",
        json={
            "name": "With context",
            "run_type": "Smoke",
            "environment_id": world["env"],
            "build_id": build["id"],
        },
    )
    assert with_context.status_code == 200, with_context.text
