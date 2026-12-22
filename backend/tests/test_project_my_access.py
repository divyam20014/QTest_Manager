"""Audit F1: the project endpoint says what the caller may do on that project, so the screens
can show the buttons the server will accept (ADR-143: a project role replaces the organization
role on its project)."""

from fastapi.testclient import TestClient

from tests import test_project_roles as roles

API = "/api/v1"
w = roles.w  # the fixture: an organization with an admin and two projects


def _access(client: TestClient, project: str) -> dict:
    return roles._ok(client.get(f"{API}/projects/{project}"))["my_access"]


def test_a_tester_who_leads_one_project_is_a_manager_there_only(w) -> None:
    user = w.user("ty", "tester")
    w.member(w.a, user, "manager")
    w.member(w.b, user)
    ty = w.sign_in("ty")

    on_a, on_b = _access(ty, w.a), _access(ty, w.b)

    assert on_a["tier"] == "manager" and "project.edit" in on_a["permissions"]
    assert on_b["tier"] == "tester" and "project.edit" not in on_b["permissions"]
    assert "project.create" not in on_a["permissions"]  # an organization right


def test_a_manager_restricted_on_one_project_does_not_get_manager_buttons_there(w) -> None:
    user = w.user("mo", "manager")
    w.member(w.a, user, "tester")
    w.member(w.b, user)
    mo = w.sign_in("mo")

    on_a, on_b = _access(mo, w.a), _access(mo, w.b)

    assert on_a["tier"] == "tester" and "project.edit" not in on_a["permissions"]
    assert on_b["tier"] == "manager" and "project.edit" in on_b["permissions"]


def test_an_admin_is_an_admin_on_every_project(w) -> None:
    assert _access(w.admin, w.a)["tier"] == "admin"


def test_only_the_single_project_answer_carries_it(w) -> None:
    listed = roles._ok(w.admin.get(f"{API}/projects"))
    items = listed["items"] if isinstance(listed, dict) else listed
    assert all(item.get("my_access") is None for item in items)
