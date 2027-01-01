"""ADR-159 (Phase 7): metric definitions, presets, the sprint, release and fix-and-retest reports,
and the new report builder sources."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.schemas.dashboards import DASHBOARD_PRESETS, PROJECT_WIDGET_TYPES, WidgetType
from tests.test_defect_standard import change_status, make_defect, set_status
from tests.test_task_planning import (
    API,
    _bootstrap_tenant,
    _create_project,
    _login_and_verify,
    _ok,
    _sign_in,
    _task,
)
from tests.test_test_case_standard import setup_env


@pytest.fixture
def world(client: TestClient, platform_admin: dict) -> dict:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    return {"tenant_id": tenant_id, "project": _create_project(client)["id"]}


def _sprint(client, project, name="Sprint 1", start="2026-11-01", end="2026-12-31") -> dict:
    body = {"name": name, "start_date": start, "end_date": end}
    return _ok(client.post(f"{API}/projects/{project}/sprints", json=body))


def _done(client, task) -> None:
    done = next(s for s in _ok(client.get(f"{API}/task-statuses")) if s["category"] == "done")
    _ok(client.post(f"{API}/tasks/{task['id']}/status", json={"status_id": done["id"]}))


def _report(client, project, kind, **params):
    return _ok(client.get(f"{API}/projects/{project}/reports/{kind}", params=params))


# --- definitions and presets -----------------------------------------------------------------


def test_every_metric_is_defined_once(client, world) -> None:
    metrics = _ok(client.get(f"{API}/metrics"))
    keys = [m["key"] for m in metrics]
    assert len(keys) == len(set(keys)) and "pass_rate" in keys
    names = [m["name"] for m in metrics]
    assert len(names) == len(set(names))
    # The three pass rates are told apart by name.
    assert {"Pass rate", "Step pass rate", "Run-case pass rate"} <= set(names)
    assert all(m["formula"] and m["shown_in"] for m in metrics)


def test_presets_use_only_widgets_that_exist(client, world) -> None:
    organization_types = set(WidgetType.__args__)  # type: ignore[attr-defined]
    for preset in DASHBOARD_PRESETS.values():
        assert {w["widget_type"] for w in preset["organization"]} <= organization_types
        assert {w["widget_type"] for w in preset["project"]} <= set(PROJECT_WIDGET_TYPES)
        assert all(w["size"] in ("S", "M", "L") for w in preset["organization"] + preset["project"])
    served = _ok(client.get(f"{API}/dashboard-presets"))
    assert set(served) == {"management", "project", "qa"}


def test_a_preset_can_be_saved_as_a_project_layout_and_an_organization_dashboard(
    client, world
) -> None:
    served = _ok(client.get(f"{API}/dashboard-presets"))
    saved = client.put(
        f"{API}/projects/{world['project']}/dashboard",
        json={"widgets": served["qa"]["project"]},
    )
    assert saved.status_code == 200, saved.text
    created = _ok(client.post(f"{API}/dashboards", json={"name": "Management"}))
    replaced = client.put(
        f"{API}/dashboards/{created['id']}/widgets",
        json={"widgets": [{**w, "settings": {}} for w in served["management"]["organization"]]},
    )
    assert replaced.status_code == 200, replaced.text


# --- sprint report -----------------------------------------------------------------------------


def test_the_sprint_report_shows_planned_added_removed_done_and_hours_by_day(client, world) -> None:
    project = world["project"]
    today = datetime.now(UTC).date()
    sprint = _sprint(
        client,
        project,
        start=(today - timedelta(days=5)).isoformat(),
        end=(today + timedelta(days=5)).isoformat(),
    )
    a, b, c = (
        _task(client, project, f"Task {n}", estimate_hours=h)
        for n, h in (("A", 3), ("B", 5), ("C", 2))
    )
    for task in (a, b):
        _ok(client.put(f"{API}/tasks/{task['id']}/sprint", json={"sprint_id": sprint["id"]}))
    _ok(client.post(f"{API}/sprints/{sprint['id']}/start"))
    _ok(client.put(f"{API}/tasks/{c['id']}/sprint", json={"sprint_id": sprint["id"]}))
    _ok(client.put(f"{API}/tasks/{b['id']}/sprint", json={"sprint_id": None}))
    _done(client, a)

    report = _ok(client.get(f"{API}/sprints/{sprint['id']}/report"))

    assert (report["planned"], report["added"], report["removed"]) == (
        {"count": 2, "hours": "8.00"},
        {"count": 1, "hours": "2.00"},
        {"count": 1, "hours": "5.00"},
    )
    assert report["done"] == {"count": 1, "hours": "3.00"}
    assert report["done_by_day"] == [{"date": today.isoformat(), "hours": "3.00", "count": 1}]


def test_velocity_lists_the_last_closed_sprints_oldest_first(client, world) -> None:
    project = world["project"]
    for n in range(3):
        sprint = _sprint(client, project, f"Sprint {n}", f"2026-0{n + 1}-01", f"2026-0{n + 1}-14")
        task = _task(client, project, f"Done in {n}", estimate_hours=4 + n)
        _ok(client.put(f"{API}/tasks/{task['id']}/sprint", json={"sprint_id": sprint["id"]}))
        _ok(client.post(f"{API}/sprints/{sprint['id']}/start"))
        _done(client, task)
        _ok(client.post(f"{API}/sprints/{sprint['id']}/close", json={"move_unfinished_to": None}))

    report = _report(client, project, "sprints", count=2)

    assert [s["name"] for s in report["closed"]] == ["Sprint 1", "Sprint 2"]
    assert [s["done"]["hours"] for s in report["closed"]] == ["5.00", "6.00"]
    assert report["average_done_hours"] == "5.50" and report["active"] is None


def test_an_empty_project_has_empty_sprint_and_fix_loop_reports(client, world) -> None:
    sprints = _report(client, world["project"], "sprints")
    assert (sprints["closed"], sprints["active"], sprints["average_done_hours"]) == ([], None, None)
    loop = _report(client, world["project"], "fix-loop")
    assert (loop["verified_fixes"], loop["average_days"], loop["reopen_rate"], loop["queue"]) == (
        0,
        None,
        None,
        [],
    )


# --- release report ----------------------------------------------------------------------------


def test_the_release_report_picks_the_nearest_unshipped_release(client, world) -> None:
    project = world["project"]
    today = datetime.now(UTC).date()
    assert _report(client, project, "release-focus")["release"] is None
    shipped = _ok(
        client.post(
            f"{API}/projects/{project}/releases",
            json={"name": "Old", "release_date": "2026-01-01", "status": "Released"},
        )
    )
    later = _ok(
        client.post(
            f"{API}/projects/{project}/releases",
            json={"name": "Later", "release_date": str(today + timedelta(days=150))},
        )
    )
    soon = _ok(
        client.post(
            f"{API}/projects/{project}/releases",
            json={"name": "Soon", "release_date": str(today + timedelta(days=7))},
        )
    )
    _task(client, project, "In soon", release_id=soon["id"])
    assert shipped and later

    focus = _report(client, project, "release-focus")["release"]

    assert focus["name"] == "Soon"
    assert focus["readiness"]["figures"]["scope"]["tasks"] == 1


# --- fix and retest ----------------------------------------------------------------------------


def test_the_fix_loop_reports_time_to_verify_reopens_and_the_retest_queue(
    client, platform_admin, owner_engine
) -> None:
    env = setup_env(client, platform_admin)
    verified = make_defect(client, env, title="Fixed and verified")
    waiting = make_defect(client, env, title="Waiting for a retest")
    reopened = make_defect(client, env, title="Fixed then reopened")
    for defect in (verified, waiting, reopened):
        set_status(owner_engine, defect["id"], "In Progress")
        assert change_status(client, defect["id"], "Fixed", resolution="Fixed").status_code == 200
    assert change_status(client, verified["id"], "Verified").status_code == 200
    assert change_status(client, reopened["id"], "Reopened").status_code == 200
    assert change_status(client, waiting["id"], "Retest").status_code == 200

    report = _report(client, env["project_id"], "fix-loop")

    assert report["verified_fixes"] == 1 and report["average_days"] is not None
    assert (report["fixed_defects"], report["reopened_defects"], report["reopen_rate"]) == (
        3,
        1,
        33.3,
    )
    assert [q["title"] for q in report["queue"]] == ["Waiting for a retest"]
    assert report["queue"][0]["status"] == "Retest" and report["queue_total"] == 1


# --- access ------------------------------------------------------------------------------------


def test_the_reports_respect_project_access_and_the_hidden_reports_switch(client, world) -> None:
    other = _create_project(client, "Not theirs")["id"]
    tester = _sign_in(client, world, "tess", "tester")  # a member of `project` only

    for kind in ("sprints", "release-focus", "fix-loop"):
        assert tester.get(f"{API}/projects/{other}/reports/{kind}").status_code == 403
        assert tester.get(f"{API}/projects/{world['project']}/reports/{kind}").status_code == 200
    _ok(client.patch(f"{API}/settings", json={"reports_hidden_from_testers": True}))
    for kind in ("sprints", "release-focus", "fix-loop"):
        assert tester.get(f"{API}/projects/{world['project']}/reports/{kind}").status_code == 403


# --- report builder sources ---------------------------------------------------------------------


def _build(client, source, fields, **extra):
    definition = {"source": source, "fields": fields, **extra}
    return client.post(f"{API}/report-builder/preview", json={"definition": definition})


def test_the_new_sources_are_offered_and_run(client, world) -> None:
    project = world["project"]
    sources = {s["key"]: s for s in _ok(client.get(f"{API}/report-builder/sources"))}
    assert {"requirements", "sprints", "releases", "work_logs", "defects"} <= set(sources)
    assert {"target_release", "fixed_in_build"} <= {f["key"] for f in sources["defects"]["fields"]}

    release = _ok(client.post(f"{API}/projects/{project}/releases", json={"name": "Release 1.0"}))
    task = _task(client, project, "Counted", release_id=release["id"])
    _ok(
        client.post(
            f"{API}/projects/{project}/requirements",
            json={"title": "A requirement here", "task_id": task["id"]},
        )
    )
    _sprint(client, project)
    _ok(
        client.post(
            f"{API}/tasks/{task['id']}/work-logs",
            json={"work_date": datetime.now(UTC).date().isoformat(), "hours": 2},
        )
    )

    for source, fields, key in (
        ("requirements", ["display_id", "title", "status", "task"], "display_id"),
        ("sprints", ["name", "state", "tasks"], "name"),
        ("releases", ["name", "tasks", "builds", "signed_off"], "name"),
        ("work_logs", ["work_date", "hours", "person", "task"], "hours"),
    ):
        response = _build(client, source, fields)
        assert response.status_code == 200, (source, response.text)
        data = _ok(response)
        assert data["total"] == 1 and data["rows"][0][key] is not None
    releases = _ok(_build(client, "releases", ["name", "tasks"]))
    assert releases["rows"][0]["tasks"] == 1


def test_work_logs_in_the_builder_are_private(client, world) -> None:
    project = world["project"]
    task = _task(client, project, "Shared task")
    day = datetime.now(UTC).date().isoformat()
    _ok(client.post(f"{API}/tasks/{task['id']}/work-logs", json={"work_date": day, "hours": 2}))
    tester = _sign_in(client, world, "tess", "tester")
    _ok(tester.post(f"{API}/tasks/{task['id']}/work-logs", json={"work_date": day, "hours": 3}))
    developer = _sign_in(client, world, "dev", "developer")
    manager = _sign_in(client, world, "mia", "manager")

    def hours(who):
        return sorted(r["hours"] for r in _ok(_build(who, "work_logs", ["hours"]))["rows"])

    assert hours(client) == [2.0, 3.0]  # an Admin sees the project's
    assert hours(manager) == [2.0, 3.0]  # a Manager assigned to it too
    assert hours(tester) == [3.0]  # a Tester only their own
    assert hours(developer) == []  # someone who logged nothing sees nothing


# --- every figure reconciles with the list behind it (ADR-159) ------------------


def test_sprint_figures_match_the_tasks_listed_in_the_sprint(client, world) -> None:
    project = world["project"]
    today = datetime.now(UTC).date()
    sprint = _sprint(
        client,
        project,
        start=(today - timedelta(days=3)).isoformat(),
        end=(today + timedelta(days=3)).isoformat(),
    )
    tasks = [_task(client, project, f"Task {n}", estimate_hours=n + 1) for n in range(4)]
    for task in tasks[:3]:
        _ok(client.put(f"{API}/tasks/{task['id']}/sprint", json={"sprint_id": sprint["id"]}))
    _ok(client.post(f"{API}/sprints/{sprint['id']}/start"))
    _ok(client.put(f"{API}/tasks/{tasks[3]['id']}/sprint", json={"sprint_id": sprint["id"]}))
    _ok(client.put(f"{API}/tasks/{tasks[1]['id']}/sprint", json={"sprint_id": None}))
    _done(client, tasks[0])

    report = _ok(client.get(f"{API}/sprints/{sprint['id']}/report"))
    listed = _ok(client.get(f"{API}/sprints/{sprint['id']}"))["tasks"]

    def hours(rows) -> str:
        return f"{sum(float(r['estimate_hours'] or 0) for r in rows):.2f}"

    groups = {
        "planned": [r for r in listed if not r["added_after_start"]],
        "added": [r for r in listed if r["added_after_start"]],
        "removed": [r for r in listed if r["removed_at"]],
        "done": [r for r in listed if r["done"] and not r["removed_at"]],
    }
    for key, rows in groups.items():
        assert report[key] == {"count": len(rows), "hours": hours(rows)}, key


def test_release_and_fix_loop_figures_match_their_lists(
    client, platform_admin, owner_engine
) -> None:
    env = setup_env(client, platform_admin)
    project = env["project_id"]
    release = _ok(client.post(f"{API}/projects/{project}/releases", json={"name": "R1"}))
    for n in range(3):
        _task(client, project, f"In release {n}", release_id=release["id"])
    _task(client, project, "Elsewhere")
    focus = _report(client, project, "release-focus")["release"]
    in_release = _ok(
        client.get(f"{API}/projects/{project}/tasks", params={"release_id": release["id"]})
    )
    items = in_release["items"] if isinstance(in_release, dict) else in_release
    assert focus["readiness"]["figures"]["scope"]["tasks"] == len(items) == 3

    waiting = make_defect(client, env, title="Waiting")
    set_status(owner_engine, waiting["id"], "In Progress")
    assert change_status(client, waiting["id"], "Fixed", resolution="Fixed").status_code == 200
    assert change_status(client, waiting["id"], "Retest").status_code == 200
    queue = _report(client, project, "fix-loop")
    listed = _ok(client.get(f"{API}/defects", params={"project_id": project, "status": "Retest"}))
    rows = listed["items"] if isinstance(listed, dict) else listed
    assert queue["queue_total"] == len(rows) == 1
    assert [q["id"] for q in queue["queue"]] == [r["id"] for r in rows]
