"""ADR-174: a tester is not given what they already hold open in the project, and an allocation is
completed when its test run finishes."""

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.test_repository_allocation import (  # noqa: F401
    A,
    World,
    _enough_seats,
    _ok,
    rr,
)

API = "/api/v1"


def one(key: str, w: World) -> dict:
    return {"strategy": "round_robin", "assignee_ids": [w.uid(key)]}


# --- duplicates ----------------------------------------------------------------------------------


def test_the_same_open_case_is_not_given_to_a_tester_twice(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Dup One", "dup1")
    cases = w.cases(3)
    ids = [c["id"] for c in cases]
    first = w.allocate(name="Sprint one", test_case_ids=ids[:2], assignment=one("t1", w))

    # default: refused, and nothing is saved
    refused = w.raw(name="Sprint two", test_case_ids=ids, assignment=one("t1", w))
    assert refused.status_code == 409
    assert "already has" in refused.text and "Sprint one" in refused.text
    assert _ok(w.manager.get(A))["total"] == 1
    preview = w.manager.post(
        f"{A}/preview",
        json={
            "project_id": w.project,
            "name": "Sprint two",
            "test_case_ids": ids,
            "assignment": one("t1", w),
        },
    )
    assert preview.status_code == 409  # the review shows the same refusal

    # a different tester is fine
    other = w.allocate(name="For t2", test_case_ids=ids[:2], assignment=one("t2", w))
    assert other["progress"]["total"] == 2

    # skip: the duplicates are left out (round-robin: they stay unassigned) and reported
    skipped = w.allocate(
        name="Sprint three", test_case_ids=ids, assignment=one("t1", w), duplicates="skip"
    )
    by_case = {i["repo_case_id"]: i["assignee_name"] for i in skipped["items"]}
    assert by_case == {ids[0]: None, ids[1]: None, ids[2]: "t1"}
    assert any("left out" in m for m in skipped["warnings"])

    # allow: given anyway, with a warning
    allowed = w.allocate(
        name="Sprint four", test_case_ids=ids[:1], assignment=one("t1", w), duplicates="allow"
    )
    assert allowed["items"][0]["assignee_name"] == "t1"
    assert any("duplicate" in m for m in allowed["warnings"])

    # once the first allocation is cancelled, the work is no longer open there
    _ok(w.manager.post(f"{A}/{first['id']}/cancel"))
    w.allocate(name="After cancel", test_case_ids=ids[1:2], assignment=one("t1", w))


def test_a_finished_case_or_run_is_not_a_duplicate(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Dup Two", "dup2")
    ids = [c["id"] for c in w.cases(2)]
    first = w.allocate(name="Round one", test_case_ids=ids, assignment=one("t1", w))
    done = first["items"][0]
    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_run_cases set status = 'passed', executed_at = now() where id = :i"),
            {"i": done["run_case_id"]},
        )
    # the executed case may be given again; the open one may not
    refused = w.raw(name="Round two", test_case_ids=ids, assignment=one("t1", w))
    assert refused.status_code == 409
    again = w.allocate(
        name="Round two", test_case_ids=[done["repo_case_id"]], assignment=one("t1", w)
    )
    assert again["progress"]["total"] == 1


def test_everyone_does_all_skips_testers_who_already_have_a_case(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Dup Three", "dup3")
    ids = [c["id"] for c in w.cases(2)]
    w.allocate(name="Solo", test_case_ids=ids[:1], assignment=one("t1", w))
    body = {
        "test_case_ids": ids,
        "assignment": {"strategy": "each", "assignee_ids": [w.uid("t1"), w.uid("t2")]},
    }
    assert w.raw(name="Everyone", **body).status_code == 409
    made = w.allocate(name="Everyone", duplicates="skip", **body)
    group = _ok(w.manager.get(f"{A}/groups/{made['group_id']}"))
    sizes = {m["testers"][0]: m["progress"]["total"] for m in group["members"]}
    assert sizes == {"t1": 1, "t2": 2}  # t1 keeps only the case they did not have
    # nothing left for anybody: refused
    nothing = w.raw(
        name="Again",
        test_case_ids=ids[:1],
        assignment={"strategy": "each", "assignee_ids": [w.uid("t1"), w.uid("t2")]},
        duplicates="skip",
    )
    assert nothing.status_code == 422


def test_assign_and_reassign_refuse_a_duplicate_for_the_new_tester(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Dup Four", "dup4")
    ids = [c["id"] for c in w.cases(2)]
    w.allocate(name="Held by t2", test_case_ids=ids, assignment=one("t2", w))
    mine = w.allocate(name="Open ones", test_case_ids=ids)  # unassigned
    # t2 already holds them in the other allocation
    refused = w.manager.post(f"{A}/{mine['id']}/assign", json={"assignment": one("t2", w)})
    assert refused.status_code == 422 and "already has it open" in refused.text
    # t3 does not
    done = _ok(w.manager.post(f"{A}/{mine['id']}/assign", json={"assignment": one("t3", w)}))
    assert done["changed"] == 2
    moved = w.manager.post(
        f"{A}/{mine['id']}/reassign",
        json={"from_user_id": w.uid("t3"), "assignment": one("t2", w)},
    )
    assert moved.status_code == 422 and "already has it open" in moved.text


# --- completion ----------------------------------------------------------------------------------


def _finish_all(w: World, run_id: str, owner_engine) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "update test_run_cases set status = 'passed', executed_at = now() "
                "where test_run_id = :r"
            ),
            {"r": run_id},
        )


def test_an_allocation_is_completed_when_its_run_finishes_and_active_again_on_reopen(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Done One", "done1")
    ids = [c["id"] for c in w.cases(2)]
    made = w.allocate(name="Finish me", test_case_ids=ids, assignment=one("t1", w))
    assert made["status"] == "active"

    _ok(w.admin.post(f"{API}/test-runs/{made['test_run_id']}/finish"))
    done = _ok(w.manager.get(f"{A}/{made['id']}"))
    assert done["status"] == "completed" and done["completed_at"]
    assert _ok(w.manager.get(A, params={"status": "completed"}))["total"] == 1
    assert _ok(w.manager.get(A, params={"status": "active"}))["total"] == 0
    # a completed allocation is read-only like a cancelled one
    assert w.manager.post(f"{A}/{made['id']}/cancel").status_code == 409
    assert w.manager.patch(f"{A}/{made['id']}", json={"note": "late"}).status_code == 409
    # and it no longer counts as open work: the same cases can be given to t1 again
    w.allocate(name="Next round", test_case_ids=ids, assignment=one("t1", w))

    _ok(w.admin.post(f"{API}/test-runs/{made['test_run_id']}/reopen"))
    assert _ok(w.manager.get(f"{A}/{made['id']}"))["status"] == "active"


def test_a_group_is_completed_when_every_member_is(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Done Two", "done2")
    ids = [c["id"] for c in w.cases(1)]
    made = w.allocate(
        name="Together",
        test_case_ids=ids,
        assignment={"strategy": "each", "assignee_ids": [w.uid("t1"), w.uid("t2")]},
    )
    group = _ok(w.manager.get(f"{A}/groups/{made['group_id']}"))
    first, second = group["members"]
    _ok(w.admin.post(f"{API}/test-runs/{first['test_run_id']}/finish"))
    group = _ok(w.manager.get(f"{A}/groups/{made['group_id']}"))
    assert group["status"] == "active"
    _ok(w.admin.post(f"{API}/test-runs/{second['test_run_id']}/finish"))
    group = _ok(w.manager.get(f"{A}/groups/{made['group_id']}"))
    assert group["status"] == "completed"
    assert w.manager.post(f"{A}/groups/{made['group_id']}/cancel").status_code == 409


def test_a_cancelled_allocation_stays_cancelled_when_its_run_finishes(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Done Three", "done3")
    ids = [c["id"] for c in w.cases(1)]
    made = w.allocate(name="Dropped", test_case_ids=ids, assignment=one("t1", w))
    _ok(w.manager.post(f"{A}/{made['id']}/cancel"))
    _ok(w.admin.post(f"{API}/test-runs/{made['test_run_id']}/finish"))
    assert _ok(w.manager.get(f"{A}/{made['id']}"))["status"] == "cancelled"
