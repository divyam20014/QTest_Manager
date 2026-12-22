"""ADR-157 (Phase 6A, 6B): one release scope, readiness for it, a checklist and sign-off."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from tests.test_execution import _create_approved_case
from tests.test_task_planning import (
    API,
    _bootstrap_tenant,
    _create_project,
    _login_and_verify,
    _ok,
    _sign_in,
    _task,
)


@pytest.fixture
def world(client: TestClient, platform_admin: dict) -> dict:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    return {
        "tenant_id": tenant_id,
        "project": _create_project(client)["id"],
        "other": _create_project(client, "Other project")["id"],
    }


def _release(client, project, name="Release 1.0") -> dict:
    return _ok(client.post(f"{API}/projects/{project}/releases", json={"name": name}))


def _readiness(client, release) -> dict:
    return _ok(client.get(f"{API}/releases/{release['id']}/readiness"))


def _sign(client, release, **body):
    return client.post(f"{API}/releases/{release['id']}/sign-off", json=body)


def _done(client, task) -> None:
    done = next(s for s in _ok(client.get(f"{API}/task-statuses")) if s["category"] == "done")
    _ok(client.post(f"{API}/tasks/{task['id']}/status", json={"status_id": done["id"]}))


def _defect(client, world, **extra) -> dict:
    body = {
        "project_id": world["project"],
        "title": "Something is broken here",
        "description": "d",
        "repro_steps": [{"action": "Do it"}],
        "expected_result": "e",
        "actual_result": "a",
        "environment": "QA",
        "severity": "Major",
        "priority": "High",
        **extra,
    }
    return _ok(client.post(f"{API}/defects", json=body, headers={"X-Strict-Create": "1"}))


def _run(client, world, case_id, name="Run", **extra) -> dict:
    body = {"name": name, "run_type": "Smoke", "test_case_ids": [case_id], **extra}
    return _ok(client.post(f"{API}/projects/{world['project']}/test-runs", json=body))


def _pass(client, run) -> None:
    case = run["cases"][0]["id"]
    for step in _ok(client.get(f"{API}/test-run-cases/{case}/steps")):
        _ok(client.post(f"{API}/execution-steps/{step['id']}/verdict", json={"verdict": "pass"}))


def test_two_releases_in_one_project_show_different_figures(client, world) -> None:
    project = world["project"]
    one, two = _release(client, project), _release(client, project, "Release 2.0")
    for n in range(3):
        _task(client, project, f"Task for one {n}", release_id=one["id"])
    done_task = _task(client, project, "Done for two", release_id=two["id"])
    _done(client, done_task)
    _defect(client, world, target_release_id=two["id"])
    case = _create_approved_case(client, project, "Verify two")["id"]
    run = _run(client, world, case, release_id=two["id"])
    _pass(client, run)

    first, second = _readiness(client, one)["figures"], _readiness(client, two)["figures"]

    assert (first["scope"]["tasks"], first["tasks_done"], first["scope"]["defects"]) == (3, 0, 0)
    assert first["cases"]["passed"] == 0
    assert (second["scope"]["tasks"], second["tasks_done"], second["scope"]["runs"]) == (1, 1, 1)
    assert (second["cases"]["passed"], second["defects"]["open_total"]) == (1, 1)
    assert second["defects"]["open_by_severity"] == {"Major": 1}


def test_scope_follows_plans_builds_and_fixes(client, world) -> None:
    project = world["project"]
    release = _release(client, project)
    plan = _ok(
        client.post(
            f"{API}/projects/{project}/test-plans",
            json={"name": "Plan", "release_id": release["id"], "test_run_ids": []},
        )
    )
    case = _create_approved_case(client, project, "Verify plan")["id"]
    in_plan = _run(client, world, case, "In the plan")
    _ok(client.put(f"{API}/test-plans/{plan['id']}/runs", json={"test_run_ids": [in_plan["id"]]}))
    build = _ok(
        client.post(
            f"{API}/projects/{project}/builds", json={"name": "b1", "release_id": release["id"]}
        )
    )
    _run(client, world, case, "On the build", build_id=build["id"])
    _defect(client, world, fixed_in_release_id=release["id"])

    scope = _readiness(client, release)["figures"]["scope"]

    assert (scope["plans"], scope["runs"], scope["defects"], scope["cases"]) == (1, 2, 1, 1)


def test_requirements_of_the_tasks_count_and_retired_ones_do_not(client, world) -> None:
    project = world["project"]
    release = _release(client, project)
    task = _task(client, project, "Holds requirements", release_id=release["id"])
    live = _ok(
        client.post(
            f"{API}/projects/{project}/requirements",
            json={"title": "Live requirement", "task_id": task["id"]},
        )
    )
    old = _ok(
        client.post(
            f"{API}/projects/{project}/requirements",
            json={"title": "Old requirement", "task_id": task["id"]},
        )
    )
    _ok(client.patch(f"{API}/requirements/{old['id']}", json={"status": "retired"}))
    case = _create_approved_case(client, project, "Covers it")["id"]
    _ok(client.post(f"{API}/requirements/{live['id']}/test-cases", json={"test_case_id": case}))

    figures = _readiness(client, release)["figures"]

    assert (figures["scope"]["requirements"], figures["requirements_covered"]) == (1, 1)


def test_each_number_opens_the_records_behind_it(client, world) -> None:
    project = world["project"]
    release = _release(client, project)
    made = [_task(client, project, f"Task {n}", release_id=release["id"]) for n in range(3)]
    _task(client, project, "Not in it")
    defect = _defect(client, world, target_release_id=release["id"])

    tasks = _ok(client.get(f"{API}/releases/{release['id']}/scope/tasks", params={"limit": 2}))
    assert tasks["total"] == 3 and len(tasks["items"]) == 2
    rest = _ok(client.get(f"{API}/releases/{release['id']}/scope/tasks", params={"offset": 2}))
    assert {t["title"] for t in tasks["items"] + rest["items"]} == {t["title"] for t in made}
    listed = _ok(client.get(f"{API}/releases/{release['id']}/scope/defects"))
    assert [d["id"] for d in listed["items"]] == [defect["id"]]
    for kind in ("requirements", "runs", "plans", "cases"):
        assert _ok(client.get(f"{API}/releases/{release['id']}/scope/{kind}"))["total"] == 0
    assert client.get(f"{API}/releases/{release['id']}/scope/nonsense").status_code == 422


def test_a_checklist_is_kept_and_checked_off(client, world) -> None:
    release = _release(client, world["project"])
    first = _ok(
        client.post(
            f"{API}/releases/{release['id']}/checklist", json={"text": "  Release notes written "}
        )
    )
    second = _ok(
        client.post(f"{API}/releases/{release['id']}/checklist", json={"text": "Rollback plan"})
    )
    assert (first["text"], first["position"], second["position"]) == ("Release notes written", 1, 2)

    done = _ok(client.patch(f"{API}/release-checklist/{first['id']}", json={"done": True}))
    assert done["done"] and done["done_by_name"]
    ready = _readiness(client, release)
    assert ready["checklist_open"] == 1
    undone = _ok(client.patch(f"{API}/release-checklist/{first['id']}", json={"done": False}))
    assert undone["done"] is False and undone["done_by"] is None
    _ok(client.delete(f"{API}/release-checklist/{second['id']}"))
    assert len(_readiness(client, release)["checklist"]) == 1


def test_signing_needs_a_reason_when_things_are_open(client, world) -> None:
    project = world["project"]
    release = _release(client, project)
    _ok(client.post(f"{API}/releases/{release['id']}/checklist", json={"text": "Notes"}))
    _defect(client, world, target_release_id=release["id"], severity="Critical")

    refused = _sign(client, release)
    assert refused.status_code == 422, refused.text
    assert "override_reason" in refused.json()["error"]["fields"]
    assert "critical" in refused.json()["error"]["message"]
    assert _ok(client.get(f"{API}/releases/{release['id']}/sign-offs")) == []

    signed = _ok(_sign(client, release, note="Ship it", override_reason="Workaround agreed"))
    assert signed["override_reason"] == "Workaround agreed"
    assert signed["snapshot"]["overridden"]
    assert signed["snapshot"]["figures"]["defects"]["open_critical"] == 1


def test_a_clean_release_signs_without_a_reason(client, world) -> None:
    release = _release(client, world["project"])
    _task(client, world["project"], "In the release", release_id=release["id"])

    signed = _ok(_sign(client, release, note="All good"))

    assert signed["override_reason"] is None and signed["signed_by_name"]
    assert signed["snapshot"]["figures"]["scope"]["tasks"] == 1


def test_a_signed_release_shows_exactly_what_was_signed_and_what_changed(client, world) -> None:
    project = world["project"]
    release = _release(client, project)
    task = _task(client, project, "First task", release_id=release["id"])
    _ok(_sign(client, release))

    assert (
        _ok(client.get(f"{API}/releases/{release['id']}/sign-offs"))[0]["scope_changed_since"]
        is False
    )
    _task(client, project, "Added after", release_id=release["id"])
    _done(client, task)
    after = _ok(client.get(f"{API}/releases/{release['id']}/sign-offs"))
    assert after[0]["scope_changed_since"] is True
    assert after[0]["snapshot"]["figures"]["scope"]["tasks"] == 1  # as signed
    assert _readiness(client, release)["figures"]["scope"]["tasks"] == 2

    _ok(_sign(client, release, note="Signed again"))
    history = _ok(client.get(f"{API}/releases/{release['id']}/sign-offs"))
    assert [h["note"] for h in history] == ["Signed again", None]
    assert history[0]["scope_changed_since"] is False and history[1]["scope_changed_since"] is None


def test_a_sign_off_cannot_be_changed_or_deleted(client, world, owner_engine) -> None:
    release = _release(client, world["project"])
    _ok(_sign(client, release))
    for statement in ("update release_approvals set note = 'x'", "delete from release_approvals"):
        with pytest.raises(DBAPIError), owner_engine.begin() as conn:
            conn.execute(text(statement))


def test_the_application_role_has_no_update_or_delete_on_sign_offs(client, world) -> None:
    from app.core.db import SessionLocal

    release = _release(client, world["project"])
    _ok(_sign(client, release))
    with SessionLocal() as db, pytest.raises(ProgrammingError):
        db.execute(text("delete from release_approvals"))


@pytest.mark.parametrize(
    "role,expected", [("qa_lead", 200), ("manager", 403), ("developer", 403), ("tester", 403)]
)
def test_signing_off_needs_its_own_permission(client, world, role: str, expected: int) -> None:
    release = _release(client, world["project"])
    them = _sign_in(client, world, "who", role)

    assert _sign(them, release).status_code == expected
    assert them.get(f"{API}/releases/{release['id']}/readiness").status_code == 200


def test_the_checklist_needs_planning_permission(client, world) -> None:
    release = _release(client, world["project"])
    developer = _sign_in(client, world, "dev", "developer")

    assert (
        developer.post(f"{API}/releases/{release['id']}/checklist", json={"text": "x"}).status_code
        == 403
    )


def test_releases_of_projects_a_person_cannot_see_are_hidden(client, world) -> None:
    hidden = _release(client, world["other"], "Hidden")
    them = _sign_in(client, world, "who", "tester")  # a member of `project` only

    for path in ("readiness", "sign-offs", "scope/tasks"):
        assert them.get(f"{API}/releases/{hidden['id']}/{path}").status_code == 403


def test_an_archived_project_takes_no_checklist_or_sign_off(client, world) -> None:
    release = _release(client, world["project"])
    item = _ok(client.post(f"{API}/releases/{release['id']}/checklist", json={"text": "Notes"}))
    _ok(client.post(f"{API}/projects/{world['project']}/archive"))

    assert _sign(client, release, override_reason="Because").status_code == 409
    assert (
        client.patch(f"{API}/release-checklist/{item['id']}", json={"done": True}).status_code
        == 409
    )
    assert client.get(f"{API}/releases/{release['id']}/readiness").status_code == 200


def test_a_cancelled_release_cannot_be_signed(client, world) -> None:
    release = _release(client, world["project"])
    _ok(client.patch(f"{API}/releases/{release['id']}", json={"status": "Cancelled"}))

    assert _sign(client, release).status_code == 409


# --- readiness that cannot pass wrongly (audit F5, F19, F20) -------------------------------------


def test_defects_found_in_the_releases_runs_and_tasks_are_in_its_scope(client, world) -> None:
    project = world["project"]
    release = _release(client, project)
    task = _task(client, project, "Task in it", release_id=release["id"])
    case = _create_approved_case(client, project, "Verify it")["id"]
    run = _run(client, world, case, release_id=release["id"])
    from_run = _defect(client, world, test_run_id=run["id"], severity="Critical")
    from_task = _defect(client, world, task_id=task["id"])
    outside = _defect(client, world)  # a project defect that belongs to no release

    scope = _ok(client.get(f"{API}/releases/{release['id']}/scope/defects"))

    assert {d["id"] for d in scope["items"]} == {from_run["id"], from_task["id"]}
    assert outside["id"] not in {d["id"] for d in scope["items"]}
    defects = _readiness(client, release)["figures"]["defects"]
    assert (defects["open_total"], defects["open_critical"]) == (2, 1)


def test_fixed_and_parked_defects_are_shown_not_hidden(client, world, owner_engine) -> None:
    from tests.test_defect_standard import set_status

    project = world["project"]
    release = _release(client, project)
    fixed = _defect(client, world, target_release_id=release["id"])
    parked = _defect(client, world, target_release_id=release["id"])
    _defect(client, world, target_release_id=release["id"])  # still open
    set_status(owner_engine, fixed["id"], "Fixed", "Fixed")
    set_status(owner_engine, parked["id"], "Deferred")

    defects = _readiness(client, release)["figures"]["defects"]

    assert defects["open_total"] == 1
    assert defects["awaiting_verification"] == 1
    assert defects["deferred"] == 1


def test_a_requirement_is_covered_only_by_an_approved_test_case(client, world) -> None:
    project = world["project"]
    release = _release(client, project)
    task = _task(client, project, "Holds requirements", release_id=release["id"])
    req = _ok(
        client.post(
            f"{API}/projects/{project}/requirements",
            json={"title": "Needs a real test", "task_id": task["id"]},
        )
    )
    draft = _ok(
        client.post(
            f"{API}/projects/{project}/test-cases",
            json={
                "title": "Only a draft",
                "priority": "High",
                "steps": [{"action": "Do", "expected": "Done"}],
            },
        )
    )
    _ok(
        client.post(
            f"{API}/requirements/{req['id']}/test-cases", json={"test_case_id": draft["id"]}
        )
    )
    assert _readiness(client, release)["figures"]["requirements_covered"] == 0

    approved = _create_approved_case(client, project, "Approved cover")["id"]
    _ok(client.post(f"{API}/requirements/{req['id']}/test-cases", json={"test_case_id": approved}))
    assert _readiness(client, release)["figures"]["requirements_covered"] == 1


def test_the_report_for_a_release_uses_the_same_figures_as_the_release_page(client, world) -> None:
    project = world["project"]
    release = _release(client, project)
    task = _task(client, project, "Task in it", release_id=release["id"])
    _defect(client, world, task_id=task["id"], severity="Critical")
    _defect(client, world)  # not in the release

    page = _readiness(client, release)["figures"]["defects"]["open_by_severity"]
    report = _ok(
        client.get(
            f"{API}/reports/release-readiness",
            params={"project_id": project, "release_id": release["id"]},
        )
    )
    whole = _ok(client.get(f"{API}/reports/release-readiness", params={"project_id": project}))

    assert page == {"Critical": 1}
    assert report["open_defects_by_severity"] == page
    assert report["scope"] == "release" and report["release_name"] == release["name"]
    assert whole["scope"] == "project" and sum(whole["open_defects_by_severity"].values()) == 2
