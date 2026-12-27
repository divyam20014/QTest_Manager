"""ADR-168 / Repository phase 4B: allocation of repository test cases and suites to projects and
testers, assignment history, reassignment and workload."""

import threading
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.test_repository_approval import Org, R, _decide, _ok, _submit
from tests.test_repository_suites import S, suite

A = f"{R}/allocations"
API = "/api/v1"


@pytest.fixture(autouse=True)
def _enough_seats(owner_engine):
    """The Trial plan allows 5 users; these scenarios need a manager, a QA Lead and testers."""
    with owner_engine.begin() as conn:
        saved = conn.execute(text("select id, seat_limit from plans")).all()
        conn.execute(text("update plans set seat_limit = null"))
    yield
    with owner_engine.begin() as conn:
        for plan_id, limit in saved:
            conn.execute(
                text("update plans set seat_limit = :l where id = :i"), {"l": limit, "i": plan_id}
            )


def me(client: TestClient) -> str:
    return _ok(client.get(f"{API}/auth/me"))["user_id"]


def project(org: Org, name: str = "Apex Motor") -> str:
    return _ok(
        org.admin.post(
            f"{API}/projects",
            json={
                "name": name,
                "domain": "Motor",
                "priority": "High",
                "manager_name": "M",
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
                "budget": "1.00",
                "region": "NA",
            },
        )
    )["id"]


def member(org: Org, project_id: str, user_id: str) -> None:
    _ok(org.admin.post(f"{API}/projects/{project_id}/members", json={"user_id": user_id}))


class World:
    """An organization with a project, three testers in it, a manager and approved cases."""

    def __init__(self, client: TestClient, platform_admin: dict, name: str, slug: str) -> None:
        self.org = Org(client, platform_admin, name, slug)
        self.admin = self.org.admin
        self.project = project(self.org)
        self.testers: dict[str, tuple[TestClient, str]] = {}
        for key in ("t1", "t2", "t3"):
            session = self.org.user(key, "tester")
            uid = me(session)
            member(self.org, self.project, uid)
            self.testers[key] = (session, uid)
        self.manager = self.org.user("mgr", "manager")
        member(self.org, self.project, me(self.manager))
        self.qa = self.org.user("qa", "qa_lead")

    def uid(self, key: str) -> str:
        return self.testers[key][1]

    def cases(self, n: int, prefix: str = "Allocated case") -> list[dict]:
        out = []
        for i in range(n):
            case = self.org.case(self.admin, f"{prefix} {i + 1:02d}")
            _submit(self.admin, case["id"])
            _decide(self.qa, case["id"], "approve")
            out.append(case)
        return out

    def allocate(self, client=None, **body) -> dict:
        payload = {"project_id": self.project, "name": "Sprint allocation", **body}
        return _ok((client or self.manager).post(A, json=payload))

    def raw(self, client=None, **body):
        payload = {"project_id": self.project, "name": "Sprint allocation", **body}
        return (client or self.manager).post(A, json=payload)


def rr(*keys, world: "World") -> dict:
    return {"strategy": "round_robin", "assignee_ids": [world.uid(k) for k in keys]}


def assigned(detail: dict) -> dict[str | None, int]:
    out: dict = {}
    for item in detail["items"]:
        out[item["assignee_name"]] = out.get(item["assignee_name"], 0) + 1
    return out


# --- allocating ----------------------------------------------------------------------------------


def test_allocating_cases_creates_project_copies_a_run_and_assignments(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Alloc One", "allocone")
    cases = w.cases(4)
    due = (date.today() + timedelta(days=10)).isoformat()
    detail = w.allocate(
        test_case_ids=[c["id"] for c in cases],
        assignment=rr("t1", "t2", world=w),
        priority="High",
        start_date=date.today().isoformat(),
        due_date=due,
        note="Release 4 regression",
    )
    assert (
        detail["status"] == "active" and detail["priority"] == "High" and detail["due_date"] == due
    )
    assert detail["progress"]["total"] == 4 and detail["progress"]["pending"] == 4
    assert detail["progress"]["unassigned"] == 0
    assert (detail["copies_created"], detail["copies_refreshed"]) == (4, 0)
    assert assigned(detail) == {"t1": 2, "t2": 2}  # dealt out in turn
    assert [i["assignee_name"] for i in detail["items"]] == ["t1", "t2", "t1", "t2"]
    assert all(i["due_date"] == due and i["repo_case_version"] == 1 for i in detail["items"])
    assert sorted(detail["testers"]) == ["t1", "t2"]

    # The project has its own approved copies that remember where they came from.
    with owner_engine.connect() as conn:
        rows = conn.execute(
            text(
                "select p.status, p.scope, p.source_repo_version, r.display_id, p.display_id "
                "from test_cases p join test_cases r on r.id = p.source_repo_case_id "
                "where p.project_id = :p order by r.display_seq"
            ),
            {"p": w.project},
        ).all()
    assert len(rows) == 4 and {(r[0], r[1], r[2]) for r in rows} == {("approved", "project", 1)}
    assert [r[3] for r in rows] == [c["display_id"] for c in cases]
    assert all(r[4] and r[4] != r[3] for r in rows)  # the copy has its own id

    # Execution is the existing run: the tester sees their cases in it.
    run = _ok(w.testers["t1"][0].get(f"{API}/test-runs/{detail['test_run_id']}"))
    mine = [c for c in run["cases"] if c["assigned_to"] == w.uid("t1")]
    assert len(run["cases"]) == 4 and len(mine) == 2
    assert run["project_id"] == w.project and run["name"] == "Sprint allocation"
    # ... and the repository cases themselves were not touched.
    assert _ok(w.admin.get(f"{R}/test-cases/{cases[0]['id']}"))["status"] == "approved"
    # The testers were told once each.
    mailbox = _ok(w.testers["t1"][0].get(f"{API}/notifications"))
    items = mailbox["items"] if isinstance(mailbox, dict) else mailbox
    assert any("2 test cases" in n["body"] and "Sprint allocation" in n["body"] for n in items)
    # History: one open assignment per item.
    history = _ok(w.admin.get(f"{A}/{detail['id']}/history"))
    assert len(history) == 4 and all(h["ended_at"] is None for h in history)

    # Allocating again does not copy again: the copies are reused (same version).
    again = w.allocate(name="Second allocation", test_case_ids=[cases[0]["id"]])
    assert (again["copies_created"], again["copies_refreshed"]) == (0, 0)
    assert again["progress"]["unassigned"] == 1  # strategy none: given to nobody yet


def test_suites_whole_partial_and_bulk(client: TestClient, platform_admin: dict) -> None:
    w = World(client, platform_admin, "Alloc Two", "alloctwo")
    c = w.cases(6)
    ids = [x["id"] for x in c]
    s1 = suite(w.org, "Pack one", ids[:3])
    s2 = suite(w.org, "Pack two", ids[2:5])  # overlaps pack one on case 3
    # Whole suite.
    whole = w.allocate(name="Whole pack", suites=[{"suite_id": s1["id"]}])
    assert [i["repo_case_id"] for i in whole["items"]] == ids[:3]
    assert {(i["suite_id"], i["suite_version"], i["suite_name"]) for i in whole["items"]} == {
        (s1["id"], 1, "Pack one")
    }
    # Part of a suite.
    part = w.allocate(
        name="Part of a pack", suites=[{"suite_id": s2["id"], "test_case_ids": [ids[3], ids[4]]}]
    )
    assert [i["repo_case_id"] for i in part["items"]] == [ids[3], ids[4]]
    # Several suites and loose cases at once: one allocation, no case twice.
    bulk = w.allocate(
        name="Bulk allocation",
        suites=[{"suite_id": s1["id"]}, {"suite_id": s2["id"]}],
        test_case_ids=[ids[5], ids[0]],
        assignment=rr("t1", "t2", "t3", world=w),
    )
    assert sorted(i["repo_case_id"] for i in bulk["items"]) == sorted(ids)
    assert len(bulk["items"]) == 6
    by_case = {i["repo_case_id"]: i for i in bulk["items"]}
    assert by_case[ids[2]]["suite_id"] == s1["id"]  # the first suite that listed it
    assert by_case[ids[5]]["suite_id"] is None  # a loose case
    assert assigned(bulk) == {"t1": 2, "t2": 2, "t3": 2}

    # The suite version at allocation time is remembered, even if the suite changes later.
    _ok(w.admin.put(f"{S}/{s1['id']}/cases", json={"test_case_ids": ids[:2], "note": "Trimmed"}))
    old = _ok(w.admin.get(f"{A}/{whole['id']}"))
    assert {i["suite_version"] for i in old["items"]} == {1}
    assert (
        w.raw(
            name="Stale subset", suites=[{"suite_id": s1["id"], "test_case_ids": [ids[2]]}]
        ).status_code
        == 422
    )  # not in v2
    # Archived, unknown and empty selections.
    _ok(w.admin.post(f"{S}/{s2['id']}/archive"))
    assert w.raw(name="Archived pack", suites=[{"suite_id": s2["id"]}]).status_code == 409
    assert w.raw(name="Unknown pack", suites=[{"suite_id": str(uuid.uuid4())}]).status_code == 404
    assert w.raw(name="Nothing chosen").status_code == 422
    empty = suite(w.org, "Empty pack")
    assert w.raw(name="Empty pack run", suites=[{"suite_id": empty["id"]}]).status_code == 422


def test_only_approved_live_cases_can_be_allocated(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Alloc Three", "allocthree")
    good, archived, deleted = w.cases(3)
    draft = w.org.case(w.admin, "Never approved case")
    _ok(w.admin.post(f"{R}/test-cases/{archived['id']}/archive"))
    _ok(w.admin.delete(f"{R}/test-cases/{deleted['id']}"))
    everything = [good["id"], archived["id"], deleted["id"], draft["id"]]

    refused = w.raw(test_case_ids=everything)
    assert refused.status_code == 409 and "approved" in refused.text
    for text_ in (archived["display_id"], draft["display_id"]):
        assert text_ in refused.text
    # Nothing was created by the refusal.
    assert _ok(w.admin.get(A))["total"] == 0

    skipped = w.allocate(test_case_ids=everything, skip_unavailable=True)
    assert [i["repo_case_id"] for i in skipped["items"]] == [good["id"]]
    messages = {p["display_id"]: p["message"] for p in skipped["excluded"]}
    assert "Archived" in messages[archived["display_id"]]
    assert "Not approved yet (draft)" in messages[draft["display_id"]]
    assert (
        w.raw(name="Only bad", test_case_ids=[draft["id"]], skip_unavailable=True).status_code
        == 422
    )
    assert (
        w.raw(
            name="Foreign id", test_case_ids=[str(uuid.uuid4())], skip_unavailable=True
        ).status_code
        == 422
    )


def test_preview_shows_what_would_happen_and_saves_nothing(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Alloc Four", "allocfour")
    cases = w.cases(3)
    body = {
        "project_id": w.project,
        "name": "Dry run",
        "test_case_ids": [c["id"] for c in cases],
        "assignment": rr("t1", "t2", world=w),
        "duplicates": "allow",  # the same cases are allocated again on purpose below
    }
    shown = _ok(w.manager.post(f"{A}/preview", json=body))
    assert shown["dry_run"] is True and shown["case_count"] == 3
    assert (shown["copies_to_create"], shown["copies_to_refresh"], shown["copies_reused"]) == (
        3,
        0,
        0,
    )
    assert {t["name"]: t["given"] for t in shown["testers"]} == {"t1": 2, "t2": 1}
    assert shown["unassigned"] == 0 and shown["modules_to_create"] >= 1
    with owner_engine.connect() as conn:
        counts = [
            conn.execute(text(f"select count(*) from {t}")).scalar_one()
            for t in ("test_allocations", "test_allocation_items", "test_runs", "test_run_cases")
        ]
        copies = conn.execute(
            text("select count(*) from test_cases where source_repo_case_id is not null")
        ).scalar_one()
    assert counts == [0, 0, 0, 0] and copies == 0
    real = _ok(w.manager.post(A, json=body))
    assert real["progress"]["total"] == 3
    # A second preview now sees the copies as reusable.
    again = _ok(w.manager.post(f"{A}/preview", json={**body, "name": "Dry run two"}))
    assert (again["copies_to_create"], again["copies_reused"]) == (0, 3)
    # A preview enforces the same rules as the real thing.
    assert w.manager.post(f"{A}/preview", json={**body, "name": "x"}).status_code == 422


def test_assignment_strategies(client: TestClient, platform_admin: dict) -> None:
    w = World(client, platform_admin, "Alloc Five", "allocfive")
    c = w.cases(8)
    ids = [x["id"] for x in c]
    # t1 already has work, so least-loaded prefers the others.
    first = w.allocate(name="Busy t1", test_case_ids=ids[:4], assignment=rr("t1", world=w))
    assert assigned(first) == {"t1": 4}
    least = w.allocate(
        name="Spread the rest",
        test_case_ids=ids[4:],
        assignment={
            "strategy": "least_loaded",
            "assignee_ids": [w.uid("t1"), w.uid("t2"), w.uid("t3")],
        },
    )
    assert assigned(least) == {"t2": 2, "t3": 2}  # t1 (4 open) is never the least loaded here
    even = w.allocate(
        name="Even out",
        test_case_ids=ids[:2],
        duplicates="allow",
        assignment={
            "strategy": "least_loaded",
            "assignee_ids": [w.uid("t1"), w.uid("t2"), w.uid("t3")],
        },
    )
    assert sum(assigned(even).values()) == 2
    manual = w.allocate(
        name="By hand",
        test_case_ids=ids[:3],
        duplicates="allow",
        assignment={"strategy": "manual", "manual": {ids[0]: w.uid("t3"), ids[1]: w.uid("t3")}},
    )
    by_case = {i["repo_case_id"]: i["assignee_name"] for i in manual["items"]}
    assert by_case == {ids[0]: "t3", ids[1]: "t3", ids[2]: None}
    assert manual["progress"]["unassigned"] == 1 and any(
        "without a tester" in x for x in manual["warnings"]
    )
    none = w.allocate(name="Nobody yet", test_case_ids=ids[:1])
    assert none["progress"]["unassigned"] == 1 and none["testers"] == []
    # Invalid plans.
    for plan in (
        {"strategy": "round_robin", "assignee_ids": []},
        {"strategy": "manual", "manual": {}},
        {"strategy": "round_robin", "assignee_ids": [w.uid("t1"), w.uid("t1")]},
        {"strategy": "bogus"},
        {"strategy": "manual", "manual": {str(uuid.uuid4()): w.uid("t1")}},
    ):
        assert (
            w.raw(name="Bad plan", test_case_ids=ids[:1], assignment=plan).status_code == 422
        ), plan


def test_testers_must_belong_to_the_project_and_be_able_to_execute(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Alloc Six", "allocsix")
    (case,) = w.cases(1)
    outsider = w.org.user("outsider", "tester")  # in the organization, not in the project
    viewer = w.org.user("viewer", "viewer")
    member(w.org, w.project, me(viewer))  # a member, but a Viewer cannot execute
    inactive = w.org.user("gone", "tester")
    inactive_id = me(inactive)
    member(w.org, w.project, inactive_id)
    qa_id = me(w.qa)  # an organization-wide QA Lead who is not a member of the project

    def attempt(uid: str):
        return w.raw(
            test_case_ids=[case["id"]],
            assignment={"strategy": "round_robin", "assignee_ids": [uid]},
        )

    for uid, expected in (
        (me(outsider), "not a member"),
        (me(viewer), "cannot execute"),
        (qa_id, "not a member"),
        (str(uuid.uuid4()), "no such user"),
    ):
        refused = attempt(uid)
        assert refused.status_code == 422 and expected in refused.text, (expected, refused.text)
    _ok(w.admin.patch(f"{API}/users/{inactive_id}", json={"is_active": False}))
    assert "not active" in attempt(inactive_id).text
    # The other organization's users are not users here.
    foreign = Org(TestClient(client.app), platform_admin, "Alloc Six B", "allocsixb")
    assert attempt(me(foreign.admin)).status_code == 422
    assert _ok(w.admin.get(A))["total"] == 0  # none of the refusals left anything behind


def test_the_project_is_checked_on_the_server(client: TestClient, platform_admin: dict) -> None:
    w = World(client, platform_admin, "Alloc Seven", "allocseven")
    (case,) = w.cases(1)
    body = {"name": "Elsewhere", "test_case_ids": [case["id"]]}
    assert w.manager.post(A, json={**body, "project_id": str(uuid.uuid4())}).status_code == 404
    other_project = project(w.org, "Not for the manager")  # the manager is not a member of it
    assert (
        w.org.sessions["qa"].post(A, json={**body, "project_id": other_project}).status_code == 200
    )  # QA Lead sees all
    # A manager who is not on the project may still be an organization-wide manager (Admin/Manager
    # tier work everywhere); a tester-tier person with allocation rights may not.
    custom = _ok(
        w.admin.post(
            f"{API}/roles",
            json={
                "name": "Allocator",
                "permission_codes": ["allocation.view", "allocation.create", "repository.view"],
            },
        )
    )
    _ok(
        w.admin.post(
            f"{API}/users",
            json={
                "email": "alloc@allocseven.com",
                "name": "Alloc",
                "role_id": custom["id"],
                "password": "UserPassw0rd!",
            },
        )
    )
    allocator = TestClient(client.app)
    from tests.test_rls_isolation import _login_and_verify

    _login_and_verify(allocator, w.org.tenant_id, "alloc@allocseven.com", "UserPassw0rd!")
    refused = allocator.post(A, json={**body, "name": "Not a member", "project_id": w.project})
    assert refused.status_code == 403 and "not assigned" in refused.text
    member(w.org, w.project, me(allocator))
    assert (
        allocator.post(
            A, json={**body, "name": "Now a member", "project_id": w.project}
        ).status_code
        == 200
    )

    _ok(w.admin.post(f"{API}/projects/{w.project}/archive"))
    archived = w.manager.post(A, json={**body, "name": "Into archive", "project_id": w.project})
    assert archived.status_code == 409 and "archived" in archived.text


def test_dates_priority_and_names_are_validated(client: TestClient, platform_admin: dict) -> None:
    w = World(client, platform_admin, "Alloc Eight", "alloceight")
    (case,) = w.cases(1)
    today = date.today()
    for extra in (
        {"due_date": (today - timedelta(days=1)).isoformat()},
        {
            "start_date": (today + timedelta(days=5)).isoformat(),
            "due_date": (today + timedelta(days=2)).isoformat(),
        },
        {"priority": "Urgent"},
        {"name": "ab"},
        {"name": "x" * 121},
        {"run_type": "Nonsense"},
    ):
        assert w.raw(test_case_ids=[case["id"]], **extra).status_code == 422, extra
    ok = w.allocate(test_case_ids=[case["id"]], due_date=today.isoformat(), priority="Critical")
    assert ok["priority"] == "Critical"


# --- the project's copies ---------------------------------------------------------------------------


def test_a_revised_repository_case_refreshes_the_copy_without_touching_old_runs(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Alloc Nine", "allocnine")
    (case,) = w.cases(1)
    first = w.allocate(name="Version one", test_case_ids=[case["id"]], assignment=rr("t1", world=w))
    assert first["items"][0]["repo_case_version"] == 1

    # The repository case is revised and approved again: version 2.
    _ok(w.admin.patch(f"{R}/test-cases/{case['id']}", json={"expected_result": "A clearer result"}))
    _submit(w.admin, case["id"])
    _decide(w.qa, case["id"], "approve")
    stale = _ok(w.admin.get(f"{A}/{first['id']}"))
    assert (
        stale["items"][0]["repo_current_version"] == 2
        and stale["items"][0]["repo_case_version"] == 1
    )

    second = w.allocate(name="Version two", test_case_ids=[case["id"]])
    assert (second["copies_created"], second["copies_refreshed"]) == (0, 1)
    assert second["items"][0]["repo_case_version"] == 2
    with owner_engine.connect() as conn:
        versions = conn.execute(
            text(
                "select v.version_number, v.expected_result, v.approved_at is not null "
                "from test_case_versions v join test_cases p on p.id = v.test_case_id "
                "where p.project_id = :p order by 1"
            ),
            {"p": w.project},
        ).all()
        pinned = (
            conn.execute(
                text(
                    "select v.version_number from test_run_cases rc "
                    "join test_case_versions v on v.id = rc.test_case_version_id "
                    "join test_runs r on r.id = rc.test_run_id where r.id = :r"
                ),
                {"r": first["test_run_id"]},
            )
            .scalars()
            .all()
        )
    assert [(v[0], v[2]) for v in versions] == [(1, True), (2, True)]
    assert versions[1][1] == "A clearer result"
    assert pinned == [1]  # the first run still runs the text it was allocated with


def test_a_copy_changed_in_the_project_or_deprecated_is_reported(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Alloc Ten", "alloc10")
    a, b = w.cases(2)
    w.allocate(name="First", test_case_ids=[a["id"], b["id"]])
    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_cases set status = 'draft' where source_repo_case_id = :a"),
            {"a": a["id"]},
        )
        conn.execute(
            text("update test_cases set status = 'deprecated' where source_repo_case_id = :b"),
            {"b": b["id"]},
        )
    blocked = w.raw(name="Again", test_case_ids=[a["id"]])
    assert blocked.status_code == 409 and "approve it there first" in blocked.text
    assert "deprecated" in w.raw(name="Again two", test_case_ids=[b["id"]]).text


def test_copies_are_filed_under_modules_named_like_the_repository_position(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Alloc Eleven", "alloc11")
    (case,) = w.cases(1)  # Banking > Cards > Payments in the Org helper
    w.allocate(test_case_ids=[case["id"]])
    with owner_engine.connect() as conn:
        path = conn.execute(
            text(
                "select m.name, pm.name from test_cases p join test_modules m on m.id = p.module_id "
                "left join test_modules pm on pm.id = m.parent_id where p.project_id = :p"
            ),
            {"p": w.project},
        ).one()
    assert tuple(path) == ("Payments", "Cards")
    w.allocate(name="Again", test_case_ids=[case["id"]])
    with owner_engine.connect() as conn:
        modules = conn.execute(
            text("select count(*) from test_modules where project_id = :p"), {"p": w.project}
        ).scalar_one()
    assert modules == 2  # nothing duplicated


# --- changing an allocation ------------------------------------------------------------------------------


def test_assign_later_and_reassign_keep_the_history(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Alloc Twelve", "alloc12")
    c = w.cases(4)
    ids = [x["id"] for x in c]
    detail = w.allocate(test_case_ids=ids)
    aid = detail["id"]
    assert detail["progress"]["unassigned"] == 4

    # Nothing chosen is refused; then some are assigned.
    assert (
        w.manager.post(f"{A}/{aid}/assign", json={"assignment": {"strategy": "none"}}).status_code
        == 422
    )
    item_ids = [i["id"] for i in detail["items"]]
    done = _ok(
        w.manager.post(
            f"{A}/{aid}/assign", json={"item_ids": item_ids[:2], "assignment": rr("t1", world=w)}
        )
    )
    assert done["changed"] == 2 and assigned(done["allocation"]) == {"t1": 2, None: 2}
    # Already assigned items are skipped (use reassign); the rest of the call still works.
    mixed = _ok(w.manager.post(f"{A}/{aid}/assign", json={"assignment": rr("t2", world=w)}))
    assert mixed["changed"] == 2 and len(mixed["skipped"]) == 2
    assert all("use reassign" in s["message"] for s in mixed["skipped"])
    assert assigned(mixed["allocation"]) == {"t1": 2, "t2": 2}

    # Reassign everything of t1 to t3, with a reason.
    moved = _ok(
        w.manager.post(
            f"{A}/{aid}/reassign",
            json={
                "from_user_id": w.uid("t1"),
                "assignment": rr("t3", world=w),
                "reason": "t1 is on leave",
            },
        )
    )
    assert moved["changed"] == 2 and assigned(moved["allocation"]) == {"t3": 2, "t2": 2}
    history = _ok(w.admin.get(f"{A}/{aid}/history"))
    ended = [h for h in history if h["end_reason"]]
    assert len(ended) == 2 and {h["end_reason"] for h in ended} == {"reassigned"}
    assert {h["assignee_name"] for h in ended} == {"t1"} and len(history) == 6
    current = [h for h in history if h["ended_at"] is None]
    assert len(current) == 4 and {h["reason"] for h in history if h["assignee_name"] == "t3"} == {
        "t1 is on leave"
    }
    assert {h["assigned_by_name"] for h in history} == {"mgr"}
    # Same tester again: nothing to do. Unknown items and testers are refused.
    nothing = w.manager.post(
        f"{A}/{aid}/reassign", json={"from_user_id": w.uid("t3"), "assignment": rr("t3", world=w)}
    )
    assert nothing.status_code == 422 and "Nothing was moved" in nothing.text
    assert (
        w.manager.post(
            f"{A}/{aid}/reassign",
            json={"item_ids": [str(uuid.uuid4())], "assignment": rr("t1", world=w)},
        ).status_code
        == 422
    )
    assert (
        w.manager.post(f"{A}/{aid}/reassign", json={"assignment": rr("t1", world=w)}).status_code
        == 422
    )  # selects nothing
    outsider = me(w.org.user("late", "tester"))
    assert (
        w.manager.post(
            f"{A}/{aid}/reassign",
            json={
                "from_user_id": w.uid("t3"),
                "assignment": {"strategy": "round_robin", "assignee_ids": [outsider]},
            },
        ).status_code
        == 422
    )

    # Unassign by choosing "none".
    freed = _ok(
        w.manager.post(
            f"{A}/{aid}/reassign",
            json={"item_ids": item_ids[:1], "assignment": {"strategy": "none"}},
        )
    )
    assert freed["allocation"]["progress"]["unassigned"] == 1
    assert [
        h["end_reason"]
        for h in _ok(w.admin.get(f"{A}/{aid}/history"))
        if h["end_reason"] == "unassigned"
    ] == ["unassigned"]
    # The new tester was told.
    notes = _ok(w.testers["t3"][0].get(f"{API}/notifications"))
    items = notes["items"] if isinstance(notes, dict) else notes
    assert any("assigned to you" in n["body"] for n in items)
    old = _ok(w.testers["t1"][0].get(f"{API}/notifications"))
    old_items = old["items"] if isinstance(old, dict) else old
    assert any("given to someone else" in n["body"] for n in old_items)


def test_executed_cases_keep_their_tester(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Alloc Thirteen", "alloc13")
    c = w.cases(3)
    detail = w.allocate(test_case_ids=[x["id"] for x in c], assignment=rr("t1", world=w))
    done_item = detail["items"][0]
    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_run_cases set status = 'passed', executed_at = now() where id = :i"),
            {"i": done_item["run_case_id"]},
        )
    moved = _ok(
        w.manager.post(
            f"{A}/{detail['id']}/reassign",
            json={"from_user_id": w.uid("t1"), "assignment": rr("t2", world=w)},
        )
    )
    assert moved["changed"] == 2
    assert any("Already passed" in s["message"] for s in moved["skipped"])
    final = {i["id"]: i for i in moved["allocation"]["items"]}
    assert (
        final[done_item["id"]]["assignee_name"] == "t1"
        and final[done_item["id"]]["status"] == "passed"
    )
    assert moved["allocation"]["progress"]["passed"] == 1
    assert (
        w.manager.post(
            f"{A}/{detail['id']}/reassign",
            json={"item_ids": [done_item["id"]], "assignment": rr("t2", world=w)},
        ).status_code
        == 422
    )


def test_updating_and_cancelling(client: TestClient, platform_admin: dict, owner_engine) -> None:
    w = World(client, platform_admin, "Alloc Fourteen", "alloc14")
    c = w.cases(3)
    soon = (date.today() + timedelta(days=3)).isoformat()
    detail = w.allocate(
        test_case_ids=[x["id"] for x in c], assignment=rr("t1", "t2", world=w), due_date=soon
    )
    aid = detail["id"]
    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_run_cases set status = 'passed', executed_at = now() where id = :i"),
            {"i": detail["items"][0]["run_case_id"]},
        )
    later = (date.today() + timedelta(days=20)).isoformat()
    updated = _ok(
        w.manager.patch(
            f"{A}/{aid}",
            json={"name": "Renamed allocation", "priority": "Low", "due_date": later, "note": "n"},
        )
    )
    assert (updated["name"], updated["priority"], updated["due_date"]) == (
        "Renamed allocation",
        "Low",
        later,
    )
    dues = {i["status"]: i["due_date"] for i in updated["items"]}
    assert dues["pending"] == later and dues["passed"] == soon  # the executed one keeps its date
    assert (
        w.manager.patch(
            f"{A}/{aid}", json={"start_date": (date.today() + timedelta(days=30)).isoformat()}
        ).status_code
        == 422
    )
    assert w.manager.patch(f"{A}/{aid}", json={"priority": "Urgent"}).status_code == 422

    cancelled = _ok(w.manager.post(f"{A}/{aid}/cancel"))
    assert cancelled["status"] == "cancelled"
    progress = cancelled["progress"]
    assert (progress["passed"], progress["ignored"], progress["pending"]) == (1, 2, 0)
    assert w.manager.post(f"{A}/{aid}/cancel").status_code == 409
    assert w.manager.patch(f"{A}/{aid}", json={"name": "Too late"}).status_code == 409
    assert (
        w.manager.post(f"{A}/{aid}/assign", json={"assignment": rr("t1", world=w)}).status_code
        == 409
    )
    assert (
        w.manager.post(
            f"{A}/{aid}/reassign",
            json={"from_user_id": w.uid("t1"), "assignment": rr("t2", world=w)},
        ).status_code
        == 409
    )
    assert [a["status"] for a in _ok(w.admin.get(A, params={"status": "cancelled"}))["items"]] == [
        "cancelled"
    ]


# --- permissions, visibility and isolation --------------------------------------------------------------------


def test_permissions(client: TestClient, platform_admin: dict) -> None:
    w = World(client, platform_admin, "Alloc Fifteen", "alloc15")
    (case,) = w.cases(1)
    detail = w.allocate(test_case_ids=[case["id"]], assignment=rr("t1", world=w))
    aid = detail["id"]
    tester = w.testers["t1"][0]
    for method, path, body in [
        ("get", A, None),
        ("post", A, {"project_id": w.project, "name": "By tester", "test_case_ids": [case["id"]]}),
        (
            "post",
            f"{A}/preview",
            {"project_id": w.project, "name": "By tester", "test_case_ids": [case["id"]]},
        ),
        ("get", f"{A}/{aid}", None),
        ("patch", f"{A}/{aid}", {"name": "Hijacked"}),
        ("post", f"{A}/{aid}/cancel", None),
        ("post", f"{A}/{aid}/assign", {"assignment": rr("t2", world=w)}),
        (
            "post",
            f"{A}/{aid}/reassign",
            {"from_user_id": w.uid("t1"), "assignment": rr("t2", world=w)},
        ),
        ("get", f"{A}/{aid}/history", None),
        ("get", f"{A}/testers?project_id={w.project}", None),
        ("get", f"{R}/workload", None),
    ]:
        kwargs = {"json": body} if body is not None else {}
        assert getattr(tester, method)(path, **kwargs).status_code == 403, (method, path)
    assert TestClient(client.app).get(A).status_code == 401

    # A role that may create but not assign.
    role = _ok(
        w.admin.post(
            f"{API}/roles",
            json={
                "name": "Creator",
                "permission_codes": ["allocation.view", "allocation.create", "repository.view"],
            },
        )
    )
    _ok(
        w.admin.post(
            f"{API}/users",
            json={
                "email": "creator@alloc15.com",
                "name": "Creator",
                "role_id": role["id"],
                "password": "UserPassw0rd!",
            },
        )
    )
    creator = TestClient(client.app)
    from tests.test_rls_isolation import _login_and_verify

    _login_and_verify(creator, w.org.tenant_id, "creator@alloc15.com", "UserPassw0rd!")
    member(w.org, w.project, me(creator))
    assert (
        creator.post(
            A, json={"project_id": w.project, "name": "No tester", "test_case_ids": [case["id"]]}
        ).status_code
        == 200
    )
    denied = creator.post(
        A,
        json={
            "project_id": w.project,
            "name": "With tester",
            "test_case_ids": [case["id"]],
            "assignment": rr("t1", world=w),
        },
    )
    assert denied.status_code == 403 and "allocation.assign" in denied.text
    assert (
        creator.post(f"{A}/{aid}/assign", json={"assignment": rr("t1", world=w)}).status_code == 403
    )
    assert (
        creator.post(
            f"{A}/{aid}/reassign",
            json={"from_user_id": w.uid("t1"), "assignment": rr("t2", world=w)},
        ).status_code
        == 403
    )


def test_what_a_person_can_see_follows_the_projects_they_work_in(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Alloc Sixteen", "alloc16")
    (case,) = w.cases(1)
    other = project(w.org, "Second project")
    mine = w.allocate(name="In my project", test_case_ids=[case["id"]])
    hidden = _ok(
        w.admin.post(
            A, json={"project_id": other, "name": "Elsewhere", "test_case_ids": [case["id"]]}
        )
    )
    # A person with allocation rights who is not an organization-wide viewer sees the projects
    # they are assigned to and no others.
    role = _ok(
        w.admin.post(
            f"{API}/roles",
            json={
                "name": "Coordinator",
                "permission_codes": ["allocation.view", "repository.view"],
            },
        )
    )
    _ok(
        w.admin.post(
            f"{API}/users",
            json={
                "email": "coord@alloc16.com",
                "name": "Coord",
                "role_id": role["id"],
                "password": "UserPassw0rd!",
            },
        )
    )
    from tests.test_rls_isolation import _login_and_verify

    coordinator = TestClient(client.app)
    _login_and_verify(coordinator, w.org.tenant_id, "coord@alloc16.com", "UserPassw0rd!")
    member(w.org, w.project, me(coordinator))
    seen = {a["id"] for a in _ok(coordinator.get(A))["items"]}
    assert mine["id"] in seen
    assert hidden["id"] not in seen
    assert coordinator.get(f"{A}/{hidden['id']}").status_code == 404
    assert coordinator.get(f"{A}/{hidden['id']}/history").status_code == 404
    assert coordinator.get(A, params={"project_id": other}).json()["data"]["total"] == 0
    assert coordinator.get(f"{R}/workload", params={"project_id": other}).status_code == 403
    assert coordinator.get(f"{A}/testers", params={"project_id": other}).status_code == 403
    # Managers and QA Leads work organization-wide and see every project.
    assert hidden["id"] in {a["id"] for a in _ok(w.manager.get(A))["items"]}
    everything = {a["id"] for a in _ok(w.qa.get(A))["items"]}  # the QA Lead sees every project
    assert {mine["id"], hidden["id"]} <= everything
    # Filters.
    assert [a["id"] for a in _ok(w.admin.get(A, params={"project_id": other}))["items"]] == [
        hidden["id"]
    ]
    assert [a["id"] for a in _ok(w.admin.get(A, params={"search": "my proj"}))["items"]] == [
        mine["id"]
    ]
    assert _ok(w.admin.get(A, params={"search": "%"}))["total"] == 0
    assert w.admin.get(A, params={"status": "bogus"}).status_code == 422
    assigned_to_t1 = w.allocate(
        name="For t1", test_case_ids=[case["id"]], assignment=rr("t1", world=w)
    )
    mine_t1 = _ok(w.admin.get(A, params={"assignee_id": w.uid("t1")}))
    assert [a["id"] for a in mine_t1["items"]] == [assigned_to_t1["id"]]


def test_other_organizations_see_and_change_nothing(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Alloc Seventeen", "alloc17")
    (case,) = w.cases(1)
    detail = w.allocate(test_case_ids=[case["id"]], assignment=rr("t1", world=w))
    aid = detail["id"]
    foreign = World(TestClient(client.app), platform_admin, "Alloc Seventeen B", "alloc17b")
    (theirs,) = foreign.cases(1)
    assert _ok(foreign.admin.get(A))["total"] == 0
    for method, path in [
        ("get", ""),
        ("patch", ""),
        ("post", "/cancel"),
        ("post", "/assign"),
        ("post", "/reassign"),
        ("get", "/history"),
    ]:
        kwargs = (
            {
                "json": {
                    "name": "Nope nope",
                    "assignment": rr("t1", world=foreign),
                    "from_user_id": foreign.uid("t1"),
                }
            }
            if method in ("patch", "post")
            else {}
        )
        assert getattr(foreign.admin, method)(f"{A}/{aid}{path}", **kwargs).status_code == 404, path
    # Their project, our case; our project, their case; our tester in their project.
    assert (
        foreign.admin.post(
            A,
            json={
                "project_id": foreign.project,
                "name": "Cross one",
                "test_case_ids": [case["id"]],
            },
        ).status_code
        == 422
    )
    assert (
        foreign.admin.post(
            A, json={"project_id": w.project, "name": "Cross two", "test_case_ids": [theirs["id"]]}
        ).status_code
        == 404
    )
    assert (
        foreign.admin.post(
            A,
            json={
                "project_id": foreign.project,
                "name": "Cross three",
                "test_case_ids": [theirs["id"]],
                "assignment": rr("t1", world=w),
            },
        ).status_code
        == 422
    )
    assert _ok(foreign.admin.get(f"{R}/workload"))["testers"] == []
    assert _ok(w.admin.get(A))["total"] == 1


def test_allocations_obey_the_archived_project_guard_in_the_database(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Alloc Eighteen", "alloc18")
    (case,) = w.cases(1)
    detail = w.allocate(test_case_ids=[case["id"]])
    _ok(w.admin.post(f"{API}/projects/{w.project}/archive"))
    with owner_engine.connect() as conn, pytest.raises(DBAPIError, match="archived"):
        conn.execute(
            text("update test_allocations set note = 'changed' where id = :i"), {"i": detail["id"]}
        )


# --- testers and workload ------------------------------------------------------------------------------------------


def test_eligible_testers_and_workload(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Alloc Nineteen", "alloc19")
    c = w.cases(5)
    ids = [x["id"] for x in c]
    detail = w.allocate(
        test_case_ids=ids,
        assignment=rr("t1", "t2", world=w),
        due_date=(date.today() + timedelta(days=3)).isoformat(),
    )
    # The people who can be given work in this project, with what they already hold.
    testers = _ok(w.admin.get(f"{A}/testers", params={"project_id": w.project}))
    by_name = {t["name"]: t for t in testers}
    assert {"t1", "t2", "t3"} <= set(by_name) and "Viewer" not in by_name
    assert (
        by_name["t1"]["open_cases"],
        by_name["t2"]["open_cases"],
        by_name["t3"]["open_cases"],
    ) == (3, 2, 0)
    assert w.admin.get(f"{A}/testers", params={"project_id": str(uuid.uuid4())}).status_code == 404
    assert w.admin.get(f"{A}/testers").status_code == 422

    # Make some of it overdue and some finished; add work that did not come from an allocation.
    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_run_cases set due_date = current_date - 2 where id = :i"),
            {"i": detail["items"][0]["run_case_id"]},
        )
        conn.execute(
            text(
                "update test_run_cases set status = 'in_progress', started_at = now() where id = :i"
            ),
            {"i": detail["items"][2]["run_case_id"]},
        )
        conn.execute(
            text("update test_run_cases set status = 'passed', executed_at = now() where id = :i"),
            {"i": detail["items"][4]["run_case_id"]},
        )
    load = _ok(w.admin.get(f"{R}/workload", params={"project_id": w.project}))
    rows = {r["name"]: r for r in load["testers"]}
    assert load["warn_over"] == 40
    t1 = rows["t1"]
    assert (t1["open_cases"], t1["in_progress"], t1["overdue"], t1["completed_30d"]) == (2, 1, 1, 1)
    assert t1["due_this_week"] == 1 and t1["allocations"] == 1 and t1["projects"] == ["Apex Motor"]
    assert rows["t2"]["open_cases"] == 2 and rows["t3"]["open_cases"] == 0  # listed with no work
    assert [r["name"] for r in load["testers"]][:2] == ["t1", "t2"]  # busiest first
    assert _ok(w.admin.get(f"{R}/workload"))["testers"]  # across the visible projects
    assert w.admin.get(f"{R}/workload", params={"project_id": str(uuid.uuid4())}).status_code == 404
    # A finished run no longer counts as open work.
    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_runs set finished_at = now() where id = :r"),
            {"r": detail["test_run_id"]},
        )
    after = {
        r["name"]: r
        for r in _ok(w.admin.get(f"{R}/workload", params={"project_id": w.project}))["testers"]
    }
    assert after["t1"]["open_cases"] == 0


def test_a_heavy_workload_warns(client: TestClient, platform_admin: dict, monkeypatch) -> None:
    from app.services import allocation_service

    # The threshold is read in `planning` (allocation_service is a package).
    monkeypatch.setattr(allocation_service.planning, "WARN_OVER", 2)
    w = World(client, platform_admin, "Alloc Twenty", "alloc20")
    c = w.cases(3)
    detail = w.allocate(test_case_ids=[x["id"] for x in c], assignment=rr("t1", world=w))
    assert any("t1 would have 3 open test cases" in x for x in detail["warnings"])
    shown = _ok(
        w.manager.post(
            f"{A}/preview",
            json={
                "project_id": w.project,
                "name": "Preview warn",
                "test_case_ids": [c[0]["id"]],
                "duplicates": "allow",
                "assignment": rr("t1", world=w),
            },
        )
    )
    assert any("t1 would have 4" in x for x in shown["warnings"])


# --- concurrency -----------------------------------------------------------------------------------------------------------


def test_concurrent_reassignments_leave_one_current_tester(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    w = World(client, platform_admin, "Alloc TwentyOne", "alloc21")
    (case,) = w.cases(1)
    detail = w.allocate(test_case_ids=[case["id"]], assignment=rr("t1", world=w))
    item = detail["items"][0]["id"]
    managers = [w.manager]
    for i in range(2):
        extra = w.org.user(f"m{i}", "manager")
        member(w.org, w.project, me(extra))
        managers.append(extra)
    statuses: list[int] = []
    barrier = threading.Barrier(len(managers))
    targets = [w.uid("t2"), w.uid("t3"), w.uid("t2")]

    def go(session: TestClient, tester: str) -> None:
        barrier.wait()
        statuses.append(
            session.post(
                f"{A}/{detail['id']}/reassign",
                json={
                    "item_ids": [item],
                    "assignment": {"strategy": "round_robin", "assignee_ids": [tester]},
                },
            ).status_code
        )

    threads = [
        threading.Thread(target=go, args=(m, t)) for m, t in zip(managers, targets, strict=True)
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert set(statuses) <= {200, 422}, statuses
    with owner_engine.connect() as conn:
        current = conn.execute(
            text(
                "select count(*) from test_allocation_assignments where allocation_item_id = :i and ended_at is null"
            ),
            {"i": item},
        ).scalar_one()
        holder = conn.execute(
            text(
                "select rc.assigned_to, (select assignee_id from test_allocation_assignments a where a.allocation_item_id = i.id and a.ended_at is null) "
                "from test_allocation_items i join test_run_cases rc on rc.id = i.run_case_id where i.id = :i"
            ),
            {"i": item},
        ).one()
    assert current == 1 and holder[0] == holder[1]  # the run case and the history agree


def test_the_tenant_export_lists_the_allocation_tables() -> None:
    from app.services import export_service

    assert {"test_allocations", "test_allocation_items", "test_allocation_assignments"} <= set(
        export_service.exported_tables()
    )


def test_allocation_list_filters_by_suite(client: TestClient, platform_admin: dict) -> None:
    w = World(client, platform_admin, "Alloc Suite Filter", "allocsuitefilter")
    ids = [x["id"] for x in w.cases(3)]
    s1 = suite(w.org, "Pack one", ids[:2])
    s2 = suite(w.org, "Pack two", ids[2:])
    a1 = w.allocate(name="From pack one", suites=[{"suite_id": s1["id"]}])
    w.allocate(name="From pack two", suites=[{"suite_id": s2["id"]}])
    w.allocate(name="Loose", test_case_ids=[ids[0]])
    got = _ok(w.admin.get(f"{A}?suite_id={s1['id']}"))
    assert [x["id"] for x in got["items"]] == [a1["id"]]
    assert _ok(w.admin.get(f"{A}?suite_id={uuid.uuid4()}"))["total"] == 0


def test_allocate_a_whole_domain_product_or_module(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Alloc Scope", "allocscope")
    org = w.org
    in_payments = w.cases(3)  # approved, in Banking > Cards > Payments
    org.case(w.admin, "Still a draft")  # same module, not approved: never part of a scope
    loans = _ok(w.admin.post(f"{R}/products", json={"domain_id": org.domain, "name": "Loans"}))
    sub = _ok(w.admin.post(f"{R}/modules", json={"product_id": loans["id"], "name": "Approvals"}))
    other = org.case(
        w.admin, "Loan approval", repo_module_id=sub["id"], repo_product_id=loans["id"]
    )
    _submit(w.admin, other["id"])
    _decide(w.qa, other["id"], "approve")
    all_ids = sorted([c["id"] for c in in_payments] + [other["id"]])

    domain = w.allocate(name="Whole domain", scopes=[{"level": "domain", "id": org.domain}])
    assert sorted(i["repo_case_id"] for i in domain["items"]) == all_ids
    product = w.allocate(name="Whole product", scopes=[{"level": "product", "id": org.product}])
    assert sorted(i["repo_case_id"] for i in product["items"]) == sorted(
        c["id"] for c in in_payments
    )
    module = w.allocate(name="One module", scopes=[{"level": "module", "id": sub["id"]}])
    assert [i["repo_case_id"] for i in module["items"]] == [other["id"]]

    # A scope plus a loose case and a suite does not repeat a case, and is given to testers.
    mixed = w.allocate(
        name="Mixed",
        scopes=[{"level": "product", "id": org.product}, {"level": "module", "id": org.module}],
        test_case_ids=[other["id"]],
        assignment=rr("t1", "t2", world=w),
    )
    assert len(mixed["items"]) == 4
    assert sum(assigned(mixed).get(k, 0) for k in ("t1", "t2")) == 4

    # A node with nothing approved, or one that does not exist, is refused.
    empty = _ok(w.admin.post(f"{R}/products", json={"domain_id": org.domain, "name": "Empty"}))
    assert (
        w.raw(name="Nothing", scopes=[{"level": "product", "id": empty["id"]}]).status_code == 422
    )
    assert (
        w.raw(name="Unknown", scopes=[{"level": "module", "id": str(uuid.uuid4())}]).status_code
        == 404
    )


def test_a_tester_sees_only_the_repository_cases_allocated_to_them(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Alloc Scope", "allocscope")
    mine, other = w.cases(2, "Scoped case")
    w.allocate(test_case_ids=[mine["id"]], assignment=rr("t1", world=w))
    w.allocate(name="Other", test_case_ids=[other["id"]], assignment=rr("t2", world=w))
    t1, _ = w.testers["t1"]
    listed = _ok(t1.get(f"{R}/test-cases"))
    assert [c["id"] for c in listed["items"]] == [mine["id"]]
    assert t1.get(f"{R}/test-cases/{mine['id']}").status_code == 200
    assert t1.get(f"{R}/test-cases/{other['id']}").status_code == 404
    assert t1.get(f"{R}/test-cases/{other['id']}/versions").status_code == 404
    tree = _ok(t1.get(f"{R}/hierarchy"))
    assert [d["case_count"] for d in tree["domains"]] == [1]
    assert t1.get(f"{R}/approvals").status_code == 403
    assert t1.get(f"{R}/suites").status_code == 403
    # people who manage the repository still see everything
    assert len(_ok(w.qa.get(f"{R}/test-cases"))["items"]) == 2


# --- lineage shown in the project (audit F7) -----------------------------------------------------


def test_project_cases_and_runs_show_where_an_allocation_came_from(
    client: TestClient, platform_admin: dict
) -> None:
    w = World(client, platform_admin, "Alloc Lineage", "alloclineage")
    (case,) = w.cases(1, "Lineage case")
    detail = w.allocate(name="Release 5", test_case_ids=[case["id"]], assignment=rr("t1", world=w))
    t1, _ = w.testers["t1"]

    listed = _ok(t1.get(f"{API}/projects/{w.project}/test-cases?page_size=100"))["items"]
    copy = next(c for c in listed if c["title"] == "Lineage case 01")
    assert copy["source_repo_case_id"] == case["id"]
    assert copy["source_repo_display_id"] == case["display_id"]
    assert copy["source_repo_version"] == 1 and copy["repo_current_version"] == 1

    # The repository case is revised: the copy shows it is behind.
    _ok(w.admin.patch(f"{R}/test-cases/{case['id']}", json={"expected_result": "Changed"}))
    _submit(w.admin, case["id"])
    _decide(w.qa, case["id"], "approve")
    one = _ok(t1.get(f"{API}/test-cases/{copy['id']}"))
    assert one["source_repo_version"] == 1 and one["repo_current_version"] == 2

    # The run says which allocation it belongs to, in the list and in the detail.
    runs = _ok(t1.get(f"{API}/projects/{w.project}/test-runs"))
    runs = runs["items"] if isinstance(runs, dict) else runs
    run = next(r for r in runs if r["id"] == detail["test_run_id"])
    assert run["allocation_id"] == detail["id"] and run["allocation_name"] == "Release 5"
    full = _ok(t1.get(f"{API}/test-runs/{detail['test_run_id']}"))
    assert full["allocation_id"] == detail["id"] and full["allocation_name"] == "Release 5"
