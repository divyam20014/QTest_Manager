"""ADR-175: open allocated work is released when a tester leaves the project or is deactivated,
and testers (and whoever allocated) are reminded once about work that is due soon or overdue."""

from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.services import allocation_service
from tests.test_repository_allocation import (  # noqa: F401
    A,
    World,
    _enough_seats,
    _ok,
)

API = "/api/v1"


def one(key: str, w: World) -> dict:
    return {"strategy": "round_robin", "assignee_ids": [w.uid(key)]}


def inbox(client: TestClient, kind: str | None = None) -> list[dict]:
    data = _ok(client.get(f"{API}/notifications"))
    items = data["items"] if isinstance(data, dict) else data
    return [n for n in items if kind is None or n["type"] == kind]


def pass_case(owner_engine, run_case_id: str) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_run_cases set status = 'passed', executed_at = now() where id = :i"),
            {"i": run_case_id},
        )


# --- leaving ----------------------------------------------------------------------------------


def test_removing_a_member_releases_their_open_allocated_work(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Care One", "care1")
    ids = [c["id"] for c in w.cases(3)]
    mine = w.allocate(name="Regression", test_case_ids=ids, assignment=one("t1", w))
    theirs = w.allocate(name="Others", test_case_ids=ids[:1], assignment=one("t2", w))
    pass_case(owner_engine, mine["items"][0]["run_case_id"])

    _ok(w.admin.delete(f"{API}/projects/{w.project}/members/{w.uid('t1')}"))

    after = _ok(w.manager.get(f"{A}/{mine['id']}"))
    by_item = {i["id"]: i for i in after["items"]}
    done = by_item[mine["items"][0]["id"]]
    assert done["status"] == "passed" and done["assignee_name"] == "t1"  # executed: stays
    rest = [i for i in after["items"] if i["id"] != done["id"]]
    assert len(rest) == 2 and all(i["assignee_id"] is None for i in rest)
    assert after["progress"]["unassigned"] == 2
    # someone else's work is untouched
    assert _ok(w.manager.get(f"{A}/{theirs['id']}"))["items"][0]["assignee_name"] == "t2"
    # the history says why
    history = _ok(w.manager.get(f"{A}/{mine['id']}/history"))
    ended = [h for h in history if h["end_reason"] == "unassigned"]
    assert len(ended) == 2 and all("removed from the project" in h["reason"] for h in ended)
    # whoever allocated is told
    told = inbox(w.manager, "allocation_released")
    assert len(told) == 1 and "2 open test cases" in told[0]["body"] and "t1" in told[0]["body"]
    # and can give the cases to someone else
    moved = _ok(w.manager.post(f"{A}/{mine['id']}/assign", json={"assignment": one("t3", w)}))
    assert moved["changed"] == 2


def test_removing_a_member_with_no_open_work_changes_nothing(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Care Two", "care2")
    ids = [c["id"] for c in w.cases(2)]
    made = w.allocate(name="Regression", test_case_ids=ids, assignment=one("t1", w))
    _ok(w.admin.delete(f"{API}/projects/{w.project}/members/{w.uid('t3')}"))
    assert inbox(w.manager, "allocation_released") == []
    assert _ok(w.manager.get(f"{A}/{made['id']}"))["progress"]["unassigned"] == 0


def test_deactivating_a_user_releases_their_work_in_every_project(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Care Three", "care3")
    ids = [c["id"] for c in w.cases(2)]
    first = w.allocate(name="One", test_case_ids=ids[:1], assignment=one("t1", w))
    second = w.allocate(name="Two", test_case_ids=ids[1:], assignment=one("t1", w))
    _ok(w.admin.delete(f"{API}/users/{w.uid('t1')}"))
    for made in (first, second):
        got = _ok(w.manager.get(f"{A}/{made['id']}"))
        assert got["progress"]["unassigned"] == 1 and got["items"][0]["assignee_id"] is None
    assert len(inbox(w.manager, "allocation_released")) == 2
    history = _ok(w.manager.get(f"{A}/{first['id']}/history"))
    assert history[0]["reason"] == "the account was deactivated"


# --- reminders ---------------------------------------------------------------------------------


def test_testers_are_reminded_once_and_the_manager_hears_about_overdue_work(
    client: TestClient, platform_admin: dict, owner_engine, db_session
) -> None:
    w = World(client, platform_admin, "Care Four", "care4")
    ids = [c["id"] for c in w.cases(3)]
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    made = w.allocate(
        name="Due soon pack",
        test_case_ids=ids,
        assignment=one("t1", w),
        due_date=tomorrow,
    )
    t1 = w.testers["t1"][0]

    allocation_service.sweep_reminders(db_session)
    got = inbox(t1, "allocation_reminder")
    assert len(got) == 1 and "3 test cases" in got[0]["body"] and "due tomorrow" in got[0]["body"]
    assert inbox(w.manager, "allocation_reminder") == []  # not overdue yet

    # never twice
    allocation_service.sweep_reminders(db_session)
    assert len(inbox(t1, "allocation_reminder")) == 1

    # work that was executed is not chased
    pass_case(owner_engine, made["items"][0]["run_case_id"])
    yesterday = date.today() - timedelta(days=1)
    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_run_cases set due_date = :d where test_run_id = :r"),
            {"d": yesterday, "r": made["test_run_id"]},
        )
    allocation_service.sweep_reminders(db_session)
    overdue = [n for n in inbox(t1, "allocation_reminder") if "past due" in n["body"]]
    assert len(overdue) == 1 and "2 test cases" in overdue[0]["body"]
    told = [n for n in inbox(w.manager, "allocation_reminder") if "overdue" in n["body"]]
    assert len(told) == 1 and "2 test cases" in told[0]["body"] and "t1 2" in told[0]["body"]
    allocation_service.sweep_reminders(db_session)
    assert len(inbox(t1, "allocation_reminder")) == 2  # still just the two

    # a new due date starts the reminders again
    soon = (date.today() + timedelta(days=1)).isoformat()
    _ok(w.manager.patch(f"{A}/{made['id']}", json={"due_date": soon}))
    allocation_service.sweep_reminders(db_session)
    assert len([n for n in inbox(t1, "allocation_reminder") if "due tomorrow" in n["body"]]) == 2


def test_no_reminders_for_cancelled_unassigned_or_far_off_work(
    client: TestClient, platform_admin: dict, db_session
) -> None:
    w = World(client, platform_admin, "Care Five", "care5")
    ids = [c["id"] for c in w.cases(2)]
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    later = (date.today() + timedelta(days=20)).isoformat()
    cancelled = w.allocate(
        name="Cancelled", test_case_ids=ids[:1], assignment=one("t1", w), due_date=tomorrow
    )
    _ok(w.manager.post(f"{A}/{cancelled['id']}/cancel"))
    w.allocate(name="Nobody", test_case_ids=ids[1:], due_date=tomorrow)  # unassigned
    w.allocate(name="Far off", test_case_ids=ids[1:], assignment=one("t2", w), due_date=later)
    allocation_service.sweep_reminders(db_session)
    for key in ("t1", "t2", "t3"):
        assert inbox(w.testers[key][0], "allocation_reminder") == []
    assert inbox(w.manager, "allocation_reminder") == []


def test_a_moved_case_reminds_the_new_tester(
    client: TestClient, platform_admin: dict, db_session
) -> None:
    w = World(client, platform_admin, "Care Six", "care6")
    ids = [c["id"] for c in w.cases(1)]
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    made = w.allocate(
        name="Handover", test_case_ids=ids, assignment=one("t1", w), due_date=tomorrow
    )
    allocation_service.sweep_reminders(db_session)
    assert len(inbox(w.testers["t1"][0], "allocation_reminder")) == 1
    _ok(
        w.manager.post(
            f"{A}/{made['id']}/reassign",
            json={"from_user_id": w.uid("t1"), "assignment": one("t2", w)},
        )
    )
    allocation_service.sweep_reminders(db_session)
    assert len(inbox(w.testers["t2"][0], "allocation_reminder")) == 1
