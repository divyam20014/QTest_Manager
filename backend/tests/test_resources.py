"""ADR-158 (Phase 6C): allocations, work logs, who sees time, and the workload view."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from tests.test_task_planning import (
    API,
    _bootstrap_tenant,
    _create_project,
    _create_user,
    _login_and_verify,
    _ok,
    _sign_in,
    _task,
)

PASSWORD = "UserPassw0rd!!"


@pytest.fixture
def world(client: TestClient, platform_admin: dict) -> dict:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    return {
        "tenant_id": tenant_id,
        "project": _create_project(client)["id"],
        "other": _create_project(client, "Other project")["id"],
    }


def _today():
    return datetime.now(UTC).date()


def _log(client: TestClient, task: dict, hours: float = 2, day=None, **extra):
    body = {"work_date": (day or _today()).isoformat(), "hours": hours, **extra}
    return client.post(f"{API}/tasks/{task['id']}/work-logs", json=body)


def _allocate(
    client: TestClient, project: str, user: str, hours=20, start="2026-12-07", end="2026-12-27"
):
    body = {"user_id": user, "hours_per_week": hours, "start_date": start, "end_date": end}
    return client.post(f"{API}/projects/{project}/allocations", json=body)


def _member(client: TestClient, world: dict, key: str, role: str) -> tuple[TestClient, str]:
    them = _sign_in(client, world, key, role)
    return them, _ok(them.get(f"{API}/auth/me"))["user_id"]


# --- work logs ----------------------------------------------------------------------------------


def test_time_is_logged_changed_and_removed_by_its_author(client, world) -> None:
    task = _task(client, world["project"], "Build it", estimate_hours=8)
    made = _ok(_log(client, task, 2.5, note="  Wrote the form "))
    assert (made["hours"], made["note"], made["user_name"]) == (
        "2.50",
        "Wrote the form",
        made["user_name"],
    )

    changed = _ok(client.patch(f"{API}/work-logs/{made['id']}", json={"hours": 3, "note": None}))
    assert (changed["hours"], changed["note"]) == ("3.00", None)
    time = _ok(client.get(f"{API}/tasks/{task['id']}/time"))
    assert (time["total_hours"], time["estimate_hours"]) == ("3.00", "8.00")
    _ok(client.delete(f"{API}/work-logs/{made['id']}"))
    assert _ok(client.get(f"{API}/tasks/{task['id']}/time"))["total_hours"] == "0.00"


def test_wrong_time_entries_are_refused(client, world) -> None:
    task = _task(client, world["project"], "Build it")
    tomorrow_plus = _today() + timedelta(days=3)

    assert _log(client, task, 0.1).status_code == 422
    assert _log(client, task, 25).status_code == 422
    assert _log(client, task, 2, day=tomorrow_plus).status_code == 422
    _ok(_log(client, task, 20))
    over = _log(client, task, 5)
    assert over.status_code == 422 and "24 hours" in over.json()["error"]["message"]


def test_a_person_sees_only_their_own_entries_but_everyone_sees_the_total(client, world) -> None:
    task = _task(client, world["project"], "Shared task")
    mine = _ok(_log(client, task, 2))
    tester, _ = _member(client, world, "tess", "tester")
    theirs = _ok(_log(tester, task, 3))

    seen = _ok(tester.get(f"{API}/tasks/{task['id']}/time"))
    assert seen["total_hours"] == "5.00" and seen["entries_hidden"] is True
    assert [e["id"] for e in seen["entries"]] == [theirs["id"]]
    listed = _ok(tester.get(f"{API}/projects/{world['project']}/work-logs"))
    assert [e["id"] for e in listed["items"]] == [theirs["id"]] and listed["total"] == 1
    # Asking for someone else's entries does not widen it.
    other = _ok(
        tester.get(
            f"{API}/projects/{world['project']}/work-logs", params={"user_id": mine["user_id"]}
        )
    )
    assert [e["id"] for e in other["items"]] == [theirs["id"]]
    # Someone else's entry is not even acknowledged.
    assert tester.patch(f"{API}/work-logs/{mine['id']}", json={"hours": 1}).status_code == 404
    assert tester.delete(f"{API}/work-logs/{mine['id']}").status_code == 404

    everyone = _ok(client.get(f"{API}/tasks/{task['id']}/time"))
    assert everyone["entries_hidden"] is False and len(everyone["entries"]) == 2
    both = _ok(client.get(f"{API}/projects/{world['project']}/work-logs"))
    assert both["total"] == 2
    only = _ok(
        client.get(
            f"{API}/projects/{world['project']}/work-logs", params={"user_id": theirs["user_id"]}
        )
    )
    assert only["total"] == 1


def test_an_assigned_manager_sees_the_projects_entries_and_an_unassigned_one_does_not(
    client, world
) -> None:
    task = _task(client, world["project"], "Shared task")
    _ok(_log(client, task, 2))
    manager, _ = _member(client, world, "mia", "manager")
    outsider_id = _create_user(client, "other@horizon.com", "Outsider", "manager", PASSWORD)
    outsider = TestClient(client.app)
    _login_and_verify(outsider, world["tenant_id"], "other@horizon.com", PASSWORD)
    assert outsider_id

    assert _ok(manager.get(f"{API}/projects/{world['project']}/work-logs"))["total"] == 1
    # Not assigned to the project, so only their own (none), however senior.
    assert _ok(outsider.get(f"{API}/projects/{world['project']}/work-logs"))["total"] == 0


def test_logging_time_needs_the_permission_and_an_open_project(client, world) -> None:
    task = _task(client, world["project"], "Build it")
    viewer, _ = _member(client, world, "vic", "viewer")
    assert _log(viewer, task).status_code == 403
    developer, _ = _member(client, world, "dev", "developer")
    assert _log(developer, task).status_code == 200

    _ok(client.post(f"{API}/projects/{world['project']}/archive"))
    assert _log(client, task).status_code == 409


def test_time_on_a_task_of_a_project_nobody_belongs_to_is_refused(client, world) -> None:
    hidden = _task(client, world["other"], "Hidden task")
    tester, _ = _member(client, world, "tess", "tester")  # a member of `project` only

    assert _log(tester, hidden).status_code == 403
    assert tester.get(f"{API}/tasks/{hidden['id']}/time").status_code == 403


# --- allocations and workload -----------------------------------------------------------------


def test_allocations_are_made_changed_and_listed(client, world) -> None:
    tester, user = _member(client, world, "tess", "tester")
    made = _ok(_allocate(client, world["project"], user, 16))
    assert (made["hours_per_week"], made["user_name"], made["warnings"]) == (
        "16.00",
        made["user_name"],
        [],
    )

    changed = _ok(client.patch(f"{API}/allocations/{made['id']}", json={"hours_per_week": 24}))
    assert changed["hours_per_week"] == "24.00"
    assert [a["id"] for a in _ok(client.get(f"{API}/projects/{world['project']}/allocations"))] == [
        made["id"]
    ]
    # The person sees their own allocation, not a colleague's.
    assert len(_ok(tester.get(f"{API}/projects/{world['project']}/allocations"))) == 1
    _ok(client.delete(f"{API}/allocations/{made['id']}"))
    assert _ok(client.get(f"{API}/projects/{world['project']}/allocations")) == []


def test_over_allocation_warns_across_projects_and_never_blocks(client, world) -> None:
    _, user = _member(client, world, "tess", "tester")
    _ok(client.post(f"{API}/projects/{world['other']}/members", json={"user_id": user}))
    _ok(_allocate(client, world["other"], user, 30, "2026-12-14", "2026-12-20"))

    made = _ok(_allocate(client, world["project"], user, 20, "2026-12-07", "2026-12-20"))

    assert [w["week_start"] for w in made["warnings"]] == ["2026-12-14"]
    assert made["warnings"][0]["allocated_hours"] == "50.00"
    assert made["warnings"][0]["capacity_hours"] == "40.00"
    _ok(client.patch(f"{API}/settings", json={"weekly_capacity_hours": 60}))
    again = _ok(client.patch(f"{API}/allocations/{made['id']}", json={"hours_per_week": 21}))
    assert again["warnings"] == []


def test_wrong_allocations_are_refused(client, world) -> None:
    _, user = _member(client, world, "tess", "tester")
    stranger = _create_user(client, "stranger@horizon.com", "Stranger", "tester", PASSWORD)

    assert _allocate(client, world["project"], stranger).status_code == 422  # not a member
    assert _allocate(client, world["project"], user, 0).status_code == 422
    assert _allocate(client, world["project"], user, 200).status_code == 422
    assert (
        _allocate(client, world["project"], user, 10, "2026-12-20", "2026-12-01").status_code == 422
    )
    made = _ok(_allocate(client, world["project"], user))
    assert (
        client.patch(f"{API}/allocations/{made['id']}", json={"end_date": "2026-01-01"}).status_code
        == 422
    )


@pytest.mark.parametrize("role,expected", [("manager", 200), ("developer", 403), ("tester", 403)])
def test_managing_allocations_needs_permission_to_manage_members(
    client, world, role, expected
) -> None:
    _, user = _member(client, world, "tess", "tester")
    them, _ = _member(client, world, "who", role)

    assert _allocate(them, world["project"], user).status_code == expected


def test_the_workload_shows_planned_against_logged_hours_per_week(client, world) -> None:
    tester, user = _member(client, world, "tess", "tester")
    this_monday = _today() - timedelta(days=_today().weekday())
    last_monday = this_monday - timedelta(days=7)
    _ok(
        _allocate(
            client,
            world["project"],
            user,
            20,
            last_monday.isoformat(),
            (this_monday + timedelta(days=6)).isoformat(),
        )
    )
    task = _task(client, world["project"], "Work")
    _ok(_log(tester, task, 4, day=last_monday))
    _ok(_log(tester, task, 3, day=this_monday))

    data = _ok(
        client.get(
            f"{API}/projects/{world['project']}/workload",
            params={"start": (last_monday + timedelta(days=2)).isoformat(), "weeks": 3},
        )
    )

    next_monday = this_monday + timedelta(days=7)
    assert data["week_starts"] == [d.isoformat() for d in (last_monday, this_monday, next_monday)]
    row = next(r for r in data["rows"] if r["user_id"] == user)
    assert [(c["allocated_hours"], c["logged_hours"]) for c in row["weeks"]] == [
        ("20.00", "4.00"),
        ("20.00", "3.00"),
        ("0.00", "0.00"),
    ]
    assert row["capacity_hours"] == "40.00" and data["own_only"] is False


def test_a_person_sees_only_their_own_row_of_the_workload(client, world) -> None:
    tester, user = _member(client, world, "tess", "tester")
    second, second_user = _member(client, world, "sam", "tester")
    _ok(_allocate(client, world["project"], user, 10))
    _ok(_allocate(client, world["project"], second_user, 12))

    data = _ok(
        tester.get(f"{API}/projects/{world['project']}/workload", params={"start": "2026-12-07"})
    )

    assert data["own_only"] is True and [r["user_id"] for r in data["rows"]] == [user]
    assert (
        client.get(f"{API}/projects/{world['project']}/workload", params={"weeks": 99}).status_code
        == 422
    )


def test_the_weekly_capacity_is_a_setting(client, world) -> None:
    assert _ok(client.get(f"{API}/settings"))["weekly_capacity_hours"] == "40.00"
    assert (
        _ok(client.patch(f"{API}/settings", json={"weekly_capacity_hours": 32.5}))[
            "weekly_capacity_hours"
        ]
        == "32.50"
    )
    assert client.patch(f"{API}/settings", json={"weekly_capacity_hours": 0}).status_code == 422
    developer, _ = _member(client, world, "dev", "developer")
    assert developer.patch(f"{API}/settings", json={"weekly_capacity_hours": 10}).status_code == 403
