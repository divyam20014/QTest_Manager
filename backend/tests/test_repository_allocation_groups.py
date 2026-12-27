"""ADR-173: the same set of test cases given in full to several testers ("everyone does all").
One allocation and test run per tester, tied together by a group."""

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.services import allocation_service
from tests.test_repository_allocation import A, World, _enough_seats, _ok, rr  # noqa: F401


def each(*keys, world: World) -> dict:
    return {"strategy": "each", "assignee_ids": [world.uid(k) for k in keys]}


def test_each_tester_gets_the_whole_set_in_their_own_run(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Group One", "group1")
    cases = w.cases(3)
    ids = [c["id"] for c in cases]
    body = {"test_case_ids": ids, "assignment": each("t1", "t2", "t3", world=w), "name": "Login"}

    preview = _ok(w.manager.post(f"{A}/preview", json={**body, "project_id": w.project}))
    assert preview["allocations"] == 3 and preview["case_count"] == 9
    assert preview["copies_to_create"] == 3  # the project's copies are made once
    assert {t["name"]: t["given"] for t in preview["testers"]} == {"t1": 3, "t2": 3, "t3": 3}
    assert preview["unassigned"] == 0

    first = w.allocate(**body)
    assert first["group_size"] == 3 and first["group_id"]
    assert first["copies_created"] == 3
    group = _ok(w.manager.get(f"{A}/groups/{first['group_id']}"))
    assert group["status"] == "active" and group["case_count"] == 3
    assert group["progress"]["total"] == 9 and group["progress"]["pending"] == 9
    members = {m["testers"][0]: m for m in group["members"]}
    assert set(members) == {"t1", "t2", "t3"}
    assert all(m["group_id"] == group["id"] for m in group["members"])
    assert all(m["name"].startswith("Login - ") for m in group["members"])
    assert len({m["test_run_id"] for m in group["members"]}) == 3  # a run each

    # Each tester has every case, in their own run, all assigned to them.
    for key, (session, uid) in w.testers.items():
        run = _ok(
            session.get(
                f"{A.replace('/repository/allocations', '')}/test-runs/"
                f"{members[key]['test_run_id']}"
            )
        )
        assert len(run["cases"]) == 3 and all(c["assigned_to"] == uid for c in run["cases"])

    # Results are independent: t1 passes a case, t2 and t3 still have it pending.
    t1_detail = _ok(w.manager.get(f"{A}/{members['t1']['id']}"))
    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_run_cases set status = 'passed', executed_at = now() where id = :i"),
            {"i": t1_detail["items"][0]["run_case_id"]},
        )
    group = _ok(w.manager.get(f"{A}/groups/{first['group_id']}"))
    by = {m["testers"][0]: m["progress"] for m in group["members"]}
    assert by["t1"]["passed"] == 1 and by["t1"]["pending"] == 2
    assert by["t2"]["passed"] == 0 and by["t3"]["pending"] == 3
    assert group["progress"]["passed"] == 1

    # Filtering the list by group gives the members only; an ordinary one has no group.
    listed = _ok(w.manager.get(A, params={"group_id": group["id"]}))
    assert listed["total"] == 3
    plain = w.allocate(
        name="Plain one", test_case_ids=ids[:1], assignment=rr("t1", world=w), duplicates="allow"
    )
    assert plain["group_id"] is None and plain["group_size"] == 1
    # A second set for the same testers reuses the copies.
    again = w.allocate(
        name="Again", test_case_ids=ids, assignment=each("t1", "t2", world=w), duplicates="allow"
    )
    assert again["copies_created"] == 0 and again["group_size"] == 2
    assert again["group_id"] != first["group_id"]


def test_each_is_validated_on_the_server(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    w = World(client, platform_admin, "Group Two", "group2")
    ids = [c["id"] for c in w.cases(2)]
    # at least one tester
    assert (
        w.raw(test_case_ids=ids, assignment={"strategy": "each", "assignee_ids": []}).status_code
        == 422
    )
    # a tester outside the project
    outsider = w.org.user("out", "tester")
    uid = _ok(outsider.get("/api/v1/auth/me"))["user_id"]
    refused = w.raw(test_case_ids=ids, assignment={"strategy": "each", "assignee_ids": [uid]})
    assert refused.status_code == 422 and "not a member" in refused.text
    assert _ok(w.manager.get(A))["total"] == 0  # nothing half-made
    # a tester cannot allocate or assign
    assert (
        w.raw(
            client=w.testers["t1"][0], test_case_ids=ids, assignment=each("t2", world=w)
        ).status_code
        == 403
    )
    # too many executions at once
    # The cap is read in `create` (allocation_service is a package).
    monkeypatch.setattr(allocation_service.create, "MAX_FAN_OUT", 3)
    big = w.raw(test_case_ids=ids, assignment=each("t1", "t2", world=w))
    assert big.status_code == 422 and "executions" in big.text
    assert _ok(w.manager.get(A))["total"] == 0


def test_a_group_member_is_changed_like_any_allocation(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Group Three", "group3")
    ids = [c["id"] for c in w.cases(2)]
    first = w.allocate(test_case_ids=ids, assignment=each("t1", "t2", world=w))
    group = _ok(w.manager.get(f"{A}/groups/{first['group_id']}"))
    t1 = next(m for m in group["members"] if m["testers"] == ["t1"])

    # 'each' only makes sense when creating
    for path in ("assign", "reassign"):
        r = w.manager.post(
            f"{A}/{t1['id']}/{path}",
            json={"from_user_id": w.uid("t1"), "assignment": each("t3", world=w)},
        )
        assert r.status_code == 422

    # t1 is away: the whole of their share goes to t3. t2's share is untouched.
    moved = _ok(
        w.manager.post(
            f"{A}/{t1['id']}/reassign",
            json={"from_user_id": w.uid("t1"), "assignment": rr("t3", world=w)},
        )
    )
    assert moved["changed"] == 2
    group = _ok(w.manager.get(f"{A}/groups/{first['group_id']}"))
    assert sorted(m["testers"][0] for m in group["members"]) == ["t2", "t3"]


def test_cancelling_a_member_or_the_whole_group(client: TestClient, platform_admin: dict) -> None:
    w = World(client, platform_admin, "Group Four", "group4")
    ids = [c["id"] for c in w.cases(2)]
    first = w.allocate(test_case_ids=ids, assignment=each("t1", "t2", "t3", world=w))
    gid = first["group_id"]
    group = _ok(w.manager.get(f"{A}/groups/{gid}"))

    _ok(w.manager.post(f"{A}/{group['members'][0]['id']}/cancel"))
    group = _ok(w.manager.get(f"{A}/groups/{gid}"))
    assert group["status"] == "active"
    assert sorted(m["status"] for m in group["members"]) == ["active", "active", "cancelled"]

    assert (
        w.testers["t1"][0].post(f"{A}/groups/{gid}/cancel").status_code == 403
    )  # allocation.create needed
    done = _ok(w.manager.post(f"{A}/groups/{gid}/cancel"))
    assert done["status"] == "cancelled"
    assert {m["status"] for m in done["members"]} == {"cancelled"}
    assert w.manager.post(f"{A}/groups/{gid}/cancel").status_code == 409


def test_a_group_is_seen_only_by_those_who_work_in_its_project(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Group Five", "group5")
    ids = [c["id"] for c in w.cases(1)]
    gid = w.allocate(test_case_ids=ids, assignment=each("t1", "t2", world=w))["group_id"]
    foreign = World(TestClient(client.app), platform_admin, "Group Five B", "group5b")
    assert foreign.admin.get(f"{A}/groups/{gid}").status_code == 404
    assert foreign.admin.post(f"{A}/groups/{gid}/cancel").status_code == 404
    assert _ok(w.admin.get(f"{A}/groups/{gid}"))["id"] == gid
