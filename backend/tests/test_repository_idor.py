"""ADR-186 / S2: a pen-test style sweep. A signed-in person from ANOTHER organization must not be
able to read, change or even confirm the existence of repository, suite or allocation records by
guessing their ids. Every probe must answer 404 (or an empty list), never 200 or 403."""

import pytest
from fastapi.testclient import TestClient

from tests.test_repository_allocation import World, rr
from tests.test_repository_approval import Org, R, _decide, _ok, _submit

A = f"{R}/allocations"


@pytest.fixture
def two_worlds(client: TestClient, platform_admin: dict, owner_engine):
    from sqlalchemy import text

    with owner_engine.begin() as conn:
        conn.execute(text("update plans set seat_limit = null"))
    owner = World(client, platform_admin, "Idor Owner", "idorowner")
    cases = owner.cases(2)
    suite = _ok(
        owner.admin.post(
            f"{R}/suites", json={"name": "Owner suite", "test_case_ids": [c["id"] for c in cases]}
        )
    )
    allocation = owner.allocate(
        test_case_ids=[c["id"] for c in cases], assignment=rr("t1", "t2", world=owner)
    )
    trashed = owner.org.case(owner.admin, "Deleted in the owner org")
    assert owner.admin.delete(f"{R}/test-cases/{trashed['id']}").status_code in (200, 204)
    other_client = TestClient(client.app)
    intruder = Org(other_client, platform_admin, "Idor Intruder", "idorintruder")
    return owner, intruder, cases, suite, allocation, trashed


def test_a_stranger_cannot_reach_another_organizations_repository_records(two_worlds) -> None:
    owner, intruder, cases, suite, allocation, trashed = two_worlds
    case_id, suite_id, alloc_id = cases[0]["id"], suite["id"], allocation["id"]
    probes = [
        ("get", f"/test-cases/{case_id}", None),
        ("patch", f"/test-cases/{case_id}", {"title": "Hijacked title"}),
        ("delete", f"/test-cases/{case_id}", None),
        ("post", f"/test-cases/{trashed['id']}/undelete", None),
        ("post", f"/test-cases/{case_id}/deprecate", {"reason": "Nope nope"}),
        ("post", f"/test-cases/{case_id}/restore", None),
        ("get", f"/test-cases/{case_id}/versions/compare?from=1&to=1", None),
        ("get", f"/suites/{suite_id}", None),
        ("patch", f"/suites/{suite_id}", {"name": "Hijacked suite"}),
        ("put", f"/suites/{suite_id}/cases", {"test_case_ids": [case_id]}),
        ("get", f"/suites/{suite_id}/versions", None),
        ("post", f"/suites/{suite_id}/archive", None),
        ("get", f"/allocations/{alloc_id}", None),
        ("patch", f"/allocations/{alloc_id}", {"name": "Hijacked allocation"}),
        ("post", f"/allocations/{alloc_id}/cancel", {}),
        ("get", f"/allocations/{alloc_id}/history", None),
    ]
    for method, path, body in probes:
        kwargs = {"json": body} if body is not None else {}
        response = getattr(intruder.admin, method)(f"{R}{path}", **kwargs)
        assert response.status_code in (404, 422), (
            method,
            path,
            response.status_code,
            response.text,
        )
        assert response.status_code != 200


def test_a_stranger_sees_empty_lists_and_cannot_move_the_owners_cases(two_worlds) -> None:
    owner, intruder, cases, suite, allocation, trashed = two_worlds
    for path in ("/test-cases", "/test-cases/trash", "/suites", "/allocations", "/approvals"):
        data = _ok(intruder.admin.get(f"{R}{path}"))
        total = (
            data["total"]
            if isinstance(data, dict) and "total" in data
            else len(data["items"] if isinstance(data, dict) else data)
        )
        assert total == 0, path
    # Bulk and import-by-id style routes quietly skip ids that are not theirs.
    bulk = intruder.admin.post(
        f"{R}/test-cases/bulk", json={"ids": [c["id"] for c in cases], "action": "delete"}
    )
    assert bulk.status_code in (200, 404, 422)
    for c in cases:
        assert owner.admin.get(f"{R}/test-cases/{c['id']}").status_code == 200
    # Nothing the owner has was changed by the probing above.
    assert _ok(owner.admin.get(f"{R}/suites/{suite['id']}"))["name"] == "Owner suite"
    assert _ok(owner.admin.get(f"{A}/{allocation['id']}"))["name"] == "Sprint allocation"


def test_a_stranger_cannot_allocate_the_owners_cases_or_suites(two_worlds, client) -> None:
    owner, intruder, cases, suite, allocation, trashed = two_worlds
    # The intruder has no project in the owner's organization; even with their own project the
    # owner's case ids must not resolve.
    from tests.test_repository_allocation import project

    own_project = project(intruder, "Intruder project")
    response = intruder.admin.post(
        A, json={"project_id": own_project, "name": "Steal", "test_case_ids": [cases[0]["id"]]}
    )
    assert response.status_code in (404, 409, 422), response.text
    response = intruder.admin.post(
        A, json={"project_id": own_project, "name": "Steal", "suites": [{"suite_id": suite["id"]}]}
    )
    assert response.status_code in (404, 409, 422), response.text
    _ = _decide, _submit
