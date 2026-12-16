"""ADR-096: private per-user saved views."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from tests.test_execution import _create_user, _login_and_verify, _setup_admin_project_and_case

URL = "/api/v1/saved-views"
PW = "TesterPassw0rd!"


def _create(client: TestClient, name: str = "Mine", list_key: str = "defects", **kw):
    body = {"list_key": list_key, "name": name, "filters": {"severity": "High"}, **kw}
    return client.post(URL, json=body)


def test_crud_roundtrip(client: TestClient, platform_admin: dict) -> None:
    _setup_admin_project_and_case(client, platform_admin)
    created = _create(client, "High sev", sort=None)
    assert created.status_code == 200, created.text
    view = created.json()["data"]
    assert view["filters"] == {"severity": "High"} and view["is_default"] is False

    listed = client.get(URL, params={"list_key": "defects"}).json()["data"]
    assert [v["id"] for v in listed] == [view["id"]]
    assert client.get(URL, params={"list_key": "test_runs"}).json()["data"] == []

    patched = client.patch(
        f"{URL}/{view['id']}", json={"name": "Renamed", "filters": {"status": "Open"}}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["name"] == "Renamed"
    assert patched.json()["data"]["filters"] == {"status": "Open"}

    assert client.delete(f"{URL}/{view['id']}").status_code == 200
    assert client.get(URL).json()["data"] == []
    assert client.delete(f"{URL}/{view['id']}").status_code == 404


def test_validation_rejects_unknown_keys_bad_types_and_size(
    client: TestClient, platform_admin: dict
) -> None:
    _setup_admin_project_and_case(client, platform_admin)
    bad_bodies = [
        {"list_key": "nope", "name": "x", "filters": {}},
        {"list_key": "defects", "name": "x", "filters": {"evil": "1"}},
        {"list_key": "defects", "name": "x", "filters": {"severity": {"a": 1}}},
        {"list_key": "defects", "name": "x", "filters": {"severity": 5}},
        {"list_key": "defects", "name": "x", "filters": {"projectId": "not-a-uuid"}},
        {"list_key": "defects", "name": "x", "filters": {"createdFrom": "yesterday"}},
        {"list_key": "test_runs", "name": "x", "filters": {"severity": "High"}},
        {"list_key": "defects", "name": "x", "filters": {}, "sort": "bogus"},
        {"list_key": "defects", "name": "   ", "filters": {}},
        {"list_key": "defects", "name": "n" * 61, "filters": {}},
        {"list_key": "test_cases", "name": "x", "filters": {"search": "s" * 201}},
    ]
    for body in bad_bodies:
        r = client.post(URL, json=body)
        assert r.status_code == 422, (body, r.text)
    ok = client.post(
        URL,
        json={
            "list_key": "defects",
            "name": "ok",
            "filters": {"projectId": str(uuid4()), "createdFrom": "2026-01-02"},
        },
    )
    assert ok.status_code == 200, ok.text
    # PATCH validates against the view's own list.
    vid = ok.json()["data"]["id"]
    assert client.patch(f"{URL}/{vid}", json={"filters": {"evil": "1"}}).status_code == 422


def test_unique_name_and_max_25_per_list(client: TestClient, platform_admin: dict) -> None:
    _setup_admin_project_and_case(client, platform_admin)
    assert _create(client, "dup").status_code == 200
    assert _create(client, "dup").status_code == 409
    # Same name on another list is fine.
    assert _create(client, "dup", list_key="test_runs", filters={}).status_code == 200
    for i in range(24):
        assert _create(client, f"v{i}").status_code == 200
    over = _create(client, "one-too-many")
    assert over.status_code == 409 and over.json()["error"]["code"] == "conflict"
    assert _create(client, "other list", list_key="test_cases", filters={}).status_code == 200


def test_only_one_default_per_user_and_list(client: TestClient, platform_admin: dict) -> None:
    _setup_admin_project_and_case(client, platform_admin)
    a = _create(client, "a", is_default=True).json()["data"]
    b = _create(client, "b", is_default=True).json()["data"]
    views = {v["id"]: v for v in client.get(URL, params={"list_key": "defects"}).json()["data"]}
    assert views[a["id"]]["is_default"] is False and views[b["id"]]["is_default"] is True
    assert client.patch(f"{URL}/{a['id']}", json={"is_default": True}).status_code == 200
    views = {v["id"]: v for v in client.get(URL, params={"list_key": "defects"}).json()["data"]}
    assert [i for i, v in views.items() if v["is_default"]] == [a["id"]]
    # A default on a different list is independent.
    t = _create(client, "t", list_key="test_runs", filters={}, is_default=True).json()["data"]
    assert t["is_default"] is True
    assert client.patch(f"{URL}/{a['id']}", json={"is_default": False}).status_code == 200


def test_views_are_private_between_users_and_tenants(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id, _, _ = _setup_admin_project_and_case(client, platform_admin)
    view = _create(client, "admin private").json()["data"]
    _create_user(client, "tester@horizon.com", "Tester One", "tester", PW)

    tester = TestClient(client.app)
    _login_and_verify(tester, tenant_id, "tester@horizon.com", PW)
    assert tester.get(URL).json()["data"] == []
    assert tester.patch(f"{URL}/{view['id']}", json={"name": "hijack"}).status_code == 404
    assert tester.delete(f"{URL}/{view['id']}").status_code == 404
    # The tester can use the same name for their own view.
    assert _create(tester, "admin private").status_code == 200

    other = client.post(
        "/api/v1/platform/tenants",
        headers=platform_admin["headers"],
        json={
            "tenant_name": "Other Mutual",
            "admin_name": "Other Admin",
            "admin_email": "admin@other.com",
            "admin_password": "AdminPassw0rd!",
        },
    ).json()["data"]
    other_client = TestClient(client.app)
    _login_and_verify(other_client, other["tenant"]["id"], "admin@other.com", "AdminPassw0rd!")
    assert other_client.get(URL).json()["data"] == []
    assert other_client.delete(f"{URL}/{view['id']}").status_code == 404

    # Untouched for the owner.
    assert len(client.get(URL).json()["data"]) == 1


def test_requires_sign_in() -> None:
    from app.main import app

    assert TestClient(app).get(URL).status_code == 401


def test_columns_are_stored_validated_and_clearable(
    client: TestClient, platform_admin: dict
) -> None:
    """ADR-117: a saved view carries an ordered list of column keys."""
    _setup_admin_project_and_case(client, platform_admin)
    created = client.post(
        URL,
        json={
            "list_key": "test_cases",
            "name": "My columns",
            "filters": {"testType": "Functional", "executionStatus": "Fail"},
            "sort": "-last_executed_at",
            "columns": ["display_id", "title", "severity", "title"],
        },
    )
    assert created.status_code == 200, created.text
    view = created.json()["data"]
    assert view["columns"] == ["display_id", "title", "severity"]  # de-duplicated, ordered
    assert view["sort"] == "-last_executed_at"

    # Survives a listing and a PATCH that does not mention columns.
    client.patch(f"{URL}/{view['id']}", json={"name": "Renamed cols"})
    listed = client.get(URL, params={"list_key": "test_cases"}).json()["data"]
    assert listed[0]["columns"] == ["display_id", "title", "severity"]

    replaced = client.patch(f"{URL}/{view['id']}", json={"columns": ["title"]})
    assert replaced.json()["data"]["columns"] == ["title"]
    cleared = client.patch(f"{URL}/{view['id']}", json={"columns": None})
    assert cleared.json()["data"]["columns"] is None

    for bad in (["Bad Key"], ["a"] * 41 and [f"c{i}" for i in range(41)], [1], "title"):
        r = client.post(
            URL, json={"list_key": "test_cases", "name": "bad", "filters": {}, "columns": bad}
        )
        assert r.status_code == 422, (bad, r.text)
    # No columns at all stays valid (older clients).
    plain = _create(client, "plain", list_key="test_cases", filters={})
    assert plain.json()["data"]["columns"] is None


def test_the_all_projects_test_case_page_has_views_of_its_own(
    client: TestClient, platform_admin: dict
) -> None:
    _setup_admin_project_and_case(client, platform_admin)
    # Everything the page can filter on, as it sends it.
    filters = {
        "search": "payout",
        "status": "ready_for_review",
        "priority": "High",
        "projectId": str(uuid4()),
        "showDeprecated": "true",
        "assignee": "me",
    }
    created = client.post(
        URL,
        json={
            "list_key": "test_repository",
            "name": "Mine",
            "filters": filters,
            "is_default": True,
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["data"]["filters"] == filters
    # One project's tab keeps its own views and its own default.
    mine_on_tab = client.post(
        URL, json={"list_key": "test_cases", "name": "Mine", "filters": {}, "is_default": True}
    )
    assert mine_on_tab.status_code == 200, mine_on_tab.text
    listed = client.get(URL, params={"list_key": "test_repository"}).json()["data"]
    assert [(v["name"], v["is_default"]) for v in listed] == [("Mine", True)]
    for list_key, bad in (
        ("test_cases", {"projectId": str(uuid4())}),
        ("test_repository", {"moduleId": "not-a-uuid"}),
        ("test_repository", {"showDeprecated": "yes"}),
    ):
        refused = client.post(URL, json={"list_key": list_key, "name": "x", "filters": bad})
        assert refused.status_code == 422, (list_key, bad, refused.text)
    sorted_view = client.post(
        URL,
        json={"list_key": "test_repository", "name": "s", "filters": {}, "sort": "bogus"},
    )
    assert sorted_view.status_code == 422, "only the list's own sorts can be saved"



# What each list page's "Views" menu actually sends (ViewsMenu `current`), so the allowlist cannot
# drift from the frontend again: a key missing here means saving a view fails with a 422.
_UUID = str(uuid4())
FRONTEND_VIEWS = [
    pytest.param("test_repository", {"view": "list"}, None, id="all-test-cases-no-filters"),
    pytest.param(
        "test_repository",
        {
            "search": "login",
            "priority": "High",
            "status": "draft",
            "assigneeId": _UUID,
            "moduleId": _UUID,
            "quarantined": "true",
            "testType": "Functional",
            "severity": "Major",
            "automationStatus": "manual",
            "environment": "Staging",
            "executionStatus": "Pass",
            "executedBy": _UUID,
            "projectId": _UUID,
            "view": "board",
        },
        "-title",
        id="all-test-cases-every-filter-and-a-sort",
    ),
    pytest.param(
        "test_runs",
        {"projectId": _UUID, "runType": "Regression", "status": "in_progress", "view": "list"},
        None,
        id="test-runs-status-and-type",
    ),
    pytest.param("projects", {}, None, id="projects-no-filters"),
    pytest.param(
        "projects",
        {
            "search": "claims",
            "status": "On Track",
            "domain": "Motor",
            "priority": "High",
            "assigned": "me",
            "archived": "true",
        },
        "-priority",
        id="projects-every-filter-and-a-sort",
    ),
]


@pytest.mark.parametrize(("list_key", "filters", "sort"), FRONTEND_VIEWS)
def test_the_views_each_list_page_sends_can_be_saved(
    client: TestClient, platform_admin: dict, list_key: str, filters: dict, sort: str | None
) -> None:
    _setup_admin_project_and_case(client, platform_admin)
    r = client.post(URL, json={"list_key": list_key, "name": "v", "filters": filters, "sort": sort})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["filters"] == filters
    assert r.json()["data"]["sort"] == sort
