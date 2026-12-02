"""ADR-176: testers accept, decline and claim allocated work; allocation templates."""

from datetime import date, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.test_repository_allocation import (  # noqa: F401
    A,
    World,
    _enough_seats,
    _ok,
)
from tests.test_repository_approval import R

API = "/api/v1"
ITEMS = f"{R}/allocation-items"
TEMPLATES = f"{R}/allocation-templates"


def one(key: str, w: World) -> dict:
    return {"strategy": "round_robin", "assignee_ids": [w.uid(key)]}


def inbox(client: TestClient, kind: str) -> list[dict]:
    data = _ok(client.get(f"{API}/notifications"))
    items = data["items"] if isinstance(data, dict) else data
    return [n for n in items if n["type"] == kind]


# --- accept and decline --------------------------------------------------------------------------


def test_the_assignee_accepts_and_others_cannot(client: TestClient, platform_admin: dict) -> None:
    w = World(client, platform_admin, "Self One", "self1")
    ids = [c["id"] for c in w.cases(2)]
    made = w.allocate(name="Regression", test_case_ids=ids, assignment=one("t1", w))
    rc = made["items"][0]["run_case_id"]
    t1, t2 = w.testers["t1"][0], w.testers["t2"][0]

    mine = _ok(t1.get(f"{API}/my-work/run-cases"))["items"]
    row = next(i for i in mine if i["id"] == rc)
    assert row["allocation_id"] == made["id"] and row["accepted"] is False
    assert row["can_decline"] is True

    assert t2.post(f"{ITEMS}/{rc}/accept").status_code == 403  # not theirs
    assert w.manager.post(f"{ITEMS}/{rc}/accept").status_code == 403  # a manager is not the tester
    done = _ok(t1.post(f"{ITEMS}/{rc}/accept"))
    assert done["accepted_at"] and done["assigned_to"] == w.uid("t1")
    again = _ok(t1.post(f"{ITEMS}/{rc}/accept"))  # idempotent
    assert again["accepted_at"] == done["accepted_at"]
    mine = _ok(t1.get(f"{API}/my-work/run-cases"))["items"]
    assert next(i for i in mine if i["id"] == rc)["accepted"] is True
    # a run case that is not an allocated one is not found
    assert t1.post(f"{ITEMS}/{uuid4()}/accept").status_code == 404


def test_declining_gives_the_case_back_with_a_reason(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Self Two", "self2")
    ids = [c["id"] for c in w.cases(2)]
    made = w.allocate(name="Regression", test_case_ids=ids, assignment=one("t1", w))
    first, second = (i["run_case_id"] for i in made["items"])
    t1 = w.testers["t1"][0]

    assert t1.post(f"{ITEMS}/{first}/decline", json={"reason": "no"}).status_code == 422
    assert t1.post(f"{ITEMS}/{first}/decline", json={}).status_code == 422
    assert (
        w.testers["t2"][0].post(f"{ITEMS}/{first}/decline", json={"reason": "not mine"}).status_code
        == 403
    )
    done = _ok(t1.post(f"{ITEMS}/{first}/decline", json={"reason": "On leave that week"}))
    assert done["assigned_to"] is None

    detail = _ok(w.manager.get(f"{A}/{made['id']}"))
    by = {i["run_case_id"]: i for i in detail["items"]}
    assert by[first]["assignee_id"] is None and by[second]["assignee_name"] == "t1"
    history = _ok(w.manager.get(f"{A}/{made['id']}/history"))
    ended = next(h for h in history if h["end_reason"] == "declined")
    assert ended["reason"] == "On leave that week"
    told = inbox(w.manager, "allocation_released")
    assert len(told) == 1 and "On leave that week" in told[0]["body"]
    # it can be given to someone else
    moved = _ok(w.manager.post(f"{A}/{made['id']}/assign", json={"assignment": one("t2", w)}))
    assert moved["changed"] == 1

    # a case already started cannot be declined
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "update test_run_cases set status = 'in_progress', started_at = now() "
                "where id = :i"
            ),
            {"i": second},
        )
    refused = t1.post(f"{ITEMS}/{second}/decline", json={"reason": "Changed my mind"})
    assert refused.status_code == 409 and "already started" in refused.text


def test_nothing_can_be_declined_once_the_allocation_is_over(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Self Three", "self3")
    ids = [c["id"] for c in w.cases(1)]
    made = w.allocate(name="Regression", test_case_ids=ids, assignment=one("t1", w))
    _ok(w.manager.post(f"{A}/{made['id']}/cancel"))
    rc = made["items"][0]["run_case_id"]
    t1 = w.testers["t1"][0]
    assert t1.post(f"{ITEMS}/{rc}/accept").status_code == 409
    assert t1.post(f"{ITEMS}/{rc}/decline", json={"reason": "Too late"}).status_code == 409


# --- claiming ------------------------------------------------------------------------------------


def test_testers_claim_unassigned_cases_up_to_the_cap(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Self Four", "self4")
    ids = [c["id"] for c in w.cases(3)]
    made = w.allocate(name="Pool", test_case_ids=ids, allow_claim=True, claim_cap=1)
    assert made["allow_claim"] is True and made["claim_cap"] == 1
    t1, t2, t3 = (w.testers[k][0] for k in ("t1", "t2", "t3"))

    pool = _ok(t1.get(f"{R}/claimable"))
    assert len(pool) == 3 and {p["claim_cap"] for p in pool} == {1}
    first, second, third = (p["run_case_id"] for p in pool)

    claimed = _ok(t1.post(f"{ITEMS}/{first}/claim"))
    assert claimed["assigned_to"] == w.uid("t1") and claimed["accepted_at"]
    # the cap is one open case each
    capped = t1.post(f"{ITEMS}/{second}/claim")
    assert capped.status_code == 409 and "already hold 1 open" in capped.text
    assert _ok(t1.get(f"{R}/claimable")) == []  # nothing offered to someone at the cap
    assert len(_ok(t2.get(f"{R}/claimable"))) == 2
    # nobody else can take what is taken
    assert t2.post(f"{ITEMS}/{first}/claim").status_code == 409
    _ok(t2.post(f"{ITEMS}/{second}/claim"))
    _ok(t3.post(f"{ITEMS}/{third}/claim"))
    assert _ok(t3.get(f"{R}/claimable")) == []

    detail = _ok(w.manager.get(f"{A}/{made['id']}"))
    assert {i["assignee_name"] for i in detail["items"]} == {"t1", "t2", "t3"}
    history = _ok(w.manager.get(f"{A}/{made['id']}/history"))
    assert {h["reason"] for h in history} == {"claimed by the tester"}
    assert {h["assigned_by_name"] for h in history} == {"t1", "t2", "t3"}  # they took it themselves


def test_claiming_is_refused_where_it_is_not_allowed(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Self Five", "self5")
    ids = [c["id"] for c in w.cases(2)]
    closed = w.allocate(name="Closed pool", test_case_ids=ids[:1])  # claiming off
    rc = closed["items"][0]["run_case_id"]
    t1 = w.testers["t1"][0]
    refused = t1.post(f"{ITEMS}/{rc}/claim")
    assert refused.status_code == 403 and "cannot be claimed" in refused.text
    assert _ok(t1.get(f"{R}/claimable")) == []

    # someone outside the project neither sees nor claims it
    open_pool = w.allocate(name="Open pool", test_case_ids=ids[1:], allow_claim=True)
    outsider = w.org.user("out", "tester")
    assert _ok(outsider.get(f"{R}/claimable")) == []
    assert outsider.post(f"{ITEMS}/{open_pool['items'][0]['run_case_id']}/claim").status_code == 404

    # a cancelled allocation can no longer be claimed
    _ok(w.manager.post(f"{A}/{open_pool['id']}/cancel"))
    assert t1.post(f"{ITEMS}/{open_pool['items'][0]['run_case_id']}/claim").status_code == 409


def test_a_tester_cannot_claim_what_they_already_hold_open(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Self Six", "self6")
    ids = [c["id"] for c in w.cases(1)]
    w.allocate(name="Assigned", test_case_ids=ids, assignment=one("t1", w))
    pool = w.allocate(name="Pool", test_case_ids=ids, allow_claim=True)
    refused = w.testers["t1"][0].post(f"{ITEMS}/{pool['items'][0]['run_case_id']}/claim")
    assert refused.status_code == 409 and "already have this test case open" in refused.text
    _ok(w.testers["t2"][0].post(f"{ITEMS}/{pool['items'][0]['run_case_id']}/claim"))


def test_claiming_can_be_switched_on_and_off_later(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Self Seven", "self7")
    ids = [c["id"] for c in w.cases(1)]
    made = w.allocate(name="Later", test_case_ids=ids)
    rc = made["items"][0]["run_case_id"]
    t1 = w.testers["t1"][0]
    assert t1.post(f"{ITEMS}/{rc}/claim").status_code == 403
    on = _ok(w.manager.patch(f"{A}/{made['id']}", json={"allow_claim": True, "claim_cap": 2}))
    assert on["allow_claim"] is True and on["claim_cap"] == 2
    off = _ok(w.manager.patch(f"{A}/{made['id']}", json={"allow_claim": False}))
    assert off["allow_claim"] is False
    assert t1.post(f"{ITEMS}/{rc}/claim").status_code == 403


def test_two_testers_cannot_claim_the_same_case(client: TestClient, platform_admin: dict) -> None:
    import threading

    w = World(client, platform_admin, "Self Eight", "self8")
    ids = [c["id"] for c in w.cases(1)]
    pool = w.allocate(name="Race", test_case_ids=ids, allow_claim=True)
    rc = pool["items"][0]["run_case_id"]
    results: list[int] = []
    sessions = [w.testers["t1"][0], w.testers["t2"][0]]

    def go(session: TestClient) -> None:
        results.append(session.post(f"{ITEMS}/{rc}/claim").status_code)

    threads = [threading.Thread(target=go, args=(s,)) for s in sessions]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [200, 409]


# --- templates -----------------------------------------------------------------------------------


def test_a_template_is_saved_and_run_again(client: TestClient, platform_admin: dict) -> None:
    w = World(client, platform_admin, "Self Nine", "self9")
    ids = [c["id"] for c in w.cases(3)]
    body = {
        "project_id": w.project,
        "priority": "High",
        "test_case_ids": ids,
        "assignment": {
            "strategy": "round_robin",
            "assignee_ids": [w.uid("t1"), w.uid("t2")],
        },
        "run_type": "Smoke",
    }
    made = _ok(
        w.manager.post(
            TEMPLATES, json={"name": "Weekly regression", "description": "Team A", "body": body}
        )
    )
    assert made["name"] == "Weekly regression" and made["body"]["priority"] == "High"
    assert [t["name"] for t in _ok(w.manager.get(TEMPLATES))] == ["Weekly regression"]
    assert _ok(w.qa.get(TEMPLATES))  # a QA Lead sees it too
    # a name is unique ignoring case
    dup = w.manager.post(TEMPLATES, json={"name": "weekly REGRESSION", "body": body})
    assert dup.status_code == 409
    # a template needs something to allocate
    empty = {**body, "test_case_ids": [], "suites": []}
    assert w.manager.post(TEMPLATES, json={"name": "Nothing", "body": empty}).status_code == 422
    # testers neither list nor save templates
    assert w.testers["t1"][0].get(TEMPLATES).status_code == 403
    assert (
        w.testers["t1"][0].post(TEMPLATES, json={"name": "Mine", "body": body}).status_code == 403
    )

    due = (date.today() + timedelta(days=7)).isoformat()
    first = _ok(
        w.manager.post(f"{TEMPLATES}/{made['id']}/use", json={"name": "Week 49", "due_date": due})
    )
    assert first["name"] == "Week 49" and first["due_date"] == due
    assert first["priority"] == "High" and first["progress"]["total"] == 3
    assert sorted(first["testers"]) == ["t1", "t2"]
    # the same template again: the cases are open with the same testers, so it is refused...
    again = w.manager.post(f"{TEMPLATES}/{made['id']}/use", json={"name": "Week 50"})
    assert again.status_code == 409 and "duplicate open work" in again.text
    # ... unless asked to leave those out, or given to someone else
    other = _ok(
        w.manager.post(
            f"{TEMPLATES}/{made['id']}/use",
            json={
                "name": "Week 50",
                "assignment": {"strategy": "round_robin", "assignee_ids": [w.uid("t3")]},
            },
        )
    )
    assert other["testers"] == ["t3"]

    _ok(w.manager.delete(f"{TEMPLATES}/{made['id']}"))
    assert _ok(w.manager.get(TEMPLATES)) == []
    assert w.manager.post(f"{TEMPLATES}/{made['id']}/use", json={"name": "Gone"}).status_code == 404


def test_a_template_for_everyone_makes_a_group_and_other_organizations_see_nothing(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Self Ten", "self10")
    ids = [c["id"] for c in w.cases(2)]
    body = {
        "test_case_ids": ids,
        "assignment": {"strategy": "each", "assignee_ids": [w.uid("t1"), w.uid("t2")]},
    }
    made = _ok(w.manager.post(TEMPLATES, json={"name": "Everyone", "body": body}))
    # the project is not in the template: it has to be named when it is used
    assert (
        w.manager.post(f"{TEMPLATES}/{made['id']}/use", json={"name": "Nowhere"}).status_code == 422
    )
    first = _ok(
        w.manager.post(
            f"{TEMPLATES}/{made['id']}/use", json={"name": "Together", "project_id": w.project}
        )
    )
    assert first["group_size"] == 2 and first["group_id"]

    foreign = World(TestClient(client.app), platform_admin, "Self Ten B", "self10b")
    assert _ok(foreign.admin.get(TEMPLATES)) == []
    assert foreign.admin.delete(f"{TEMPLATES}/{made['id']}").status_code == 404
    assert (
        foreign.admin.post(f"{TEMPLATES}/{made['id']}/use", json={"name": "Steal"}).status_code
        == 404
    )
