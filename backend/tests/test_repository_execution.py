"""ADR-169 / Repository phase 5: executing allocated work goes through the existing execution
workspace; the repository master record is never touched by it."""

from fastapi.testclient import TestClient

from tests.test_repository_allocation import A, API, World, _enough_seats, rr  # noqa: F401
from tests.test_repository_approval import R, _decide, _ok, _submit


def test_a_tester_executes_allocated_work_in_the_existing_workspace(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Exec One", "execone")
    (case,) = w.cases(1)
    detail = w.allocate(
        name="Smoke", test_case_ids=[case["id"]], assignment=rr("t1", world=w)
    )
    t1 = w.testers["t1"][0]
    run_case_id = detail["items"][0]["run_case_id"]

    # My Work lists it and says which allocation it came from.
    mine = _ok(t1.get(f"{API}/my-work/run-cases"))["items"]
    assert [m["id"] for m in mine] == [run_case_id]
    assert mine[0]["allocation_id"] == detail["id"] and mine[0]["allocation_name"] == "Smoke"

    # The console context carries the repository origin.
    ctx = _ok(t1.get(f"{API}/test-run-cases/{run_case_id}/context"))
    assert ctx["allocation_name"] == "Smoke"
    assert ctx["source_repo_version"] == 1 and ctx["repo_current_version"] == 1

    # Execute with the ordinary execution API.
    steps = _ok(t1.get(f"{API}/test-run-cases/{run_case_id}/steps"))
    for s in steps:
        _ok(t1.post(f"{API}/execution-steps/{s['id']}/verdict", json={"verdict": "pass"}))
    after = _ok(w.manager.get(f"{A}/{detail['id']}"))
    assert after["items"][0]["status"] == "passed" and after["progress"]["passed"] == 1

    # The repository master is untouched, and a tester has no way to change it.
    assert _ok(w.admin.get(f"{R}/test-cases/{case['id']}"))["status"] == "approved"
    assert t1.patch(f"{R}/test-cases/{case['id']}", json={"title": "Changed"}).status_code == 403
    assert t1.post(f"{R}/test-cases/{case['id']}/submit").status_code == 403

    # A revision in the repository is flagged on the context but does not change this work.
    _ok(w.admin.patch(f"{R}/test-cases/{case['id']}", json={"expected_result": "Newer"}))
    _submit(w.admin, case["id"])
    _decide(w.qa, case["id"], "approve")
    ctx = _ok(t1.get(f"{API}/test-run-cases/{run_case_id}/context"))
    assert ctx["source_repo_version"] == 1 and ctx["repo_current_version"] == 2


def test_other_testers_cannot_open_someone_elses_allocated_case(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Exec Two", "exectwo")
    (case,) = w.cases(1)
    detail = w.allocate(test_case_ids=[case["id"]], assignment=rr("t1", world=w))
    rc = detail["items"][0]["run_case_id"]
    t2 = w.testers["t2"][0]
    steps = _ok(w.testers["t1"][0].get(f"{API}/test-run-cases/{rc}/steps"))
    assert t2.post(
        f"{API}/execution-steps/{steps[0]['id']}/verdict", json={"verdict": "pass"}
    ).status_code in (403, 404)
