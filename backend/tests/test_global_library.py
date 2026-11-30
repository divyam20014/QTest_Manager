"""ADR-163 / Repository phase 1B: the platform-owned global test case library."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.test_rls_isolation import _bootstrap_tenant, _login_and_verify


@pytest.fixture(autouse=True)
def _reset_plan_entitlement(owner_engine):
    """`plans` is shared across tests (not tenant data); put the flag back after each."""
    yield
    with owner_engine.begin() as conn:
        conn.execute(text("update plans set global_library_enabled = false"))


PLATFORM = "/api/v1/platform/global-library"
TENANT = "/api/v1/repository/global"


def _body(title: str = "Verify card payment is declined", **extra) -> dict:
    body = {
        "domain": "Banking",
        "product": "Cards",
        "module": "Payments",
        "title": title,
        "priority": "High",
        "test_type": "Functional",
        "expected_result": "The payment is declined",
        "steps": [
            {"action": "Open the checkout page", "expected": "The page loads"},
            {"action": "Pay with an expired card", "expected": "Payment is declined"},
        ],
    }
    body.update(extra)
    return body


def _tenant(client: TestClient, platform_admin: dict, name: str, email: str) -> str:
    tenant = _bootstrap_tenant(client, platform_admin, name, email)
    _login_and_verify(client, tenant["tenant"]["id"], email, "AdminPassw0rd!")
    return tenant["tenant"]["id"]


def _entitle(client: TestClient, platform_admin: dict, enabled: bool = True) -> None:
    plans = client.get("/api/v1/platform/plans", headers=platform_admin["headers"]).json()["data"]
    for plan in plans:
        response = client.patch(
            f"/api/v1/platform/plans/{plan['code']}",
            headers=platform_admin["headers"],
            json={"global_library_enabled": enabled},
        )
        assert response.status_code == 200, response.text


def _create(client: TestClient, platform_admin: dict, **extra) -> dict:
    response = client.post(
        f"{PLATFORM}/test-cases", headers=platform_admin["headers"], json=_body(**extra)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _publish(client: TestClient, platform_admin: dict, case_id: str) -> dict:
    response = client.post(
        f"{PLATFORM}/test-cases/{case_id}/publish", headers=platform_admin["headers"]
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _platform_db():
    from app.core.db import SessionLocal, set_platform_context

    db = SessionLocal()
    set_platform_context(db)
    return db


def _tenant_db(tenant_id: str):
    from app.core.db import SessionLocal, set_tenant_context

    db = SessionLocal()
    set_tenant_context(db, tenant_id)
    return db


# --- authoring lifecycle ---------------------------------------------------------------


def test_lifecycle_draft_publish_new_version_retire_restore(
    client: TestClient, platform_admin: dict
) -> None:
    _tenant(client, platform_admin, "Lib One", "admin@libone.com")
    _entitle(client, platform_admin)

    case = _create(client, platform_admin)
    assert case["status"] == "draft"
    assert case["display_id"].startswith("GTC_")
    assert case["current_version"] is None
    assert case["draft_version"]["version_number"] == 1
    cid = case["id"]

    # A draft is invisible to the tenant.
    assert client.get(f"{TENANT}/test-cases/{cid}").status_code == 404
    assert client.get(f"{TENANT}/test-cases").json()["data"]["total"] == 0

    published = _publish(client, platform_admin, cid)
    assert published["status"] == "published"
    assert published["current_version"]["version_number"] == 1
    assert published["draft_version"] is None
    seen = client.get(f"{TENANT}/test-cases/{cid}").json()["data"]
    assert seen["current_version"]["title"] == "Verify card payment is declined"
    assert len(seen["current_version"]["steps"]) == 2
    assert seen["draft_version"] is None and seen["versions"] == []

    # Editing a published case opens version 2 as a draft; tenants still see version 1.
    edited = client.patch(
        f"{PLATFORM}/test-cases/{cid}",
        headers=platform_admin["headers"],
        json={"title": "Verify expired card payment is declined", "priority": "Critical"},
    ).json()["data"]
    assert edited["draft_version"]["version_number"] == 2
    assert (
        edited["draft_version"]["steps"] == published["current_version"]["steps"]
        or len(edited["draft_version"]["steps"]) == 2
    )
    assert edited["current_version"]["version_number"] == 1
    assert edited["current_version"]["title"] == "Verify card payment is declined"
    tenant_view = client.get(f"{TENANT}/test-cases/{cid}").json()["data"]
    assert tenant_view["current_version"]["version_number"] == 1

    # Publishing makes version 2 current and keeps version 1 in the history.
    again = _publish(client, platform_admin, cid)
    assert again["current_version"]["version_number"] == 2
    assert [v["version_number"] for v in again["versions"]] == [2, 1]
    assert again["versions"][1]["title"] == "Verify card payment is declined"
    assert (
        client.get(f"{TENANT}/test-cases/{cid}").json()["data"]["current_version"]["title"]
        == "Verify expired card payment is declined"
    )

    # Retire hides it from tenants; restore brings it back.
    retired = client.post(
        f"{PLATFORM}/test-cases/{cid}/retire", headers=platform_admin["headers"]
    ).json()["data"]
    assert retired["status"] == "retired"
    assert client.get(f"{TENANT}/test-cases/{cid}").status_code == 404
    assert (
        client.patch(
            f"{PLATFORM}/test-cases/{cid}",
            headers=platform_admin["headers"],
            json={"title": "Another title here"},
        ).status_code
        == 409
    )
    restored = client.post(
        f"{PLATFORM}/test-cases/{cid}/restore", headers=platform_admin["headers"]
    ).json()["data"]
    assert restored["status"] == "published"
    assert client.get(f"{TENANT}/test-cases/{cid}").status_code == 200


def test_validation_and_invalid_transitions(client: TestClient, platform_admin: dict) -> None:
    headers = platform_admin["headers"]
    for body, label in [
        (_body(title="abc"), "short title"),
        (_body(steps=[]), "no steps"),
        (_body(priority="Urgent"), "unknown priority"),
        (_body(domain="   "), "blank domain"),
        (_body(steps=[{"action": "", "expected": "x"}]), "empty step action"),
    ]:
        response = client.post(f"{PLATFORM}/test-cases", headers=headers, json=body)
        assert response.status_code == 422, (label, response.text)

    case = _create(client, platform_admin)
    cid = case["id"]
    assert client.post(f"{PLATFORM}/test-cases/{cid}/retire", headers=headers).status_code == 409
    assert client.post(f"{PLATFORM}/test-cases/{cid}/restore", headers=headers).status_code == 409
    assert client.patch(f"{PLATFORM}/test-cases/{cid}", headers=headers, json={}).status_code == 422
    _publish(client, platform_admin, cid)
    # Nothing left to publish.
    assert client.post(f"{PLATFORM}/test-cases/{cid}/publish", headers=headers).status_code == 409
    missing = uuid.uuid4()
    assert client.get(f"{PLATFORM}/test-cases/{missing}", headers=headers).status_code == 404
    assert (
        client.post(f"{PLATFORM}/test-cases/{missing}/publish", headers=headers).status_code == 404
    )


def test_replacing_steps_on_a_draft(client: TestClient, platform_admin: dict) -> None:
    headers = platform_admin["headers"]
    case = _create(client, platform_admin)
    updated = client.patch(
        f"{PLATFORM}/test-cases/{case['id']}",
        headers=headers,
        json={"steps": [{"action": "Only step", "expected": "Done"}], "product": None},
    ).json()["data"]
    assert [s["action"] for s in updated["draft_version"]["steps"]] == ["Only step"]
    assert updated["draft_version"]["steps"][0]["step_number"] == 1
    assert updated["product"] is None  # an explicit null clears the position


# --- access --------------------------------------------------------------------------------


def test_platform_routes_refuse_tenant_users_and_anonymous(
    client: TestClient, platform_admin: dict
) -> None:
    _tenant(client, platform_admin, "Lib Two", "admin@libtwo.com")  # tenant admin session
    case = _create(client, platform_admin)
    anonymous = TestClient(client.app)
    for method, path in [
        ("get", f"{PLATFORM}/test-cases"),
        ("post", f"{PLATFORM}/test-cases"),
        ("get", f"{PLATFORM}/test-cases/{case['id']}"),
        ("patch", f"{PLATFORM}/test-cases/{case['id']}"),
        ("post", f"{PLATFORM}/test-cases/{case['id']}/publish"),
        ("post", f"{PLATFORM}/test-cases/{case['id']}/retire"),
    ]:
        for who, c in (("tenant admin", client), ("anonymous", anonymous)):
            kwargs = {} if method == "get" else {"json": _body()}
            response = getattr(c, method)(path, **kwargs)
            assert response.status_code in (401, 403), (who, method, path, response.status_code)


def test_entitlement_gates_the_tenant_api(client: TestClient, platform_admin: dict) -> None:
    _tenant(client, platform_admin, "Lib Three", "admin@libthree.com")
    case = _create(client, platform_admin)
    _publish(client, platform_admin, case["id"])

    for path in (f"{TENANT}/test-cases", f"{TENANT}/facets", f"{TENANT}/test-cases/{case['id']}"):
        response = client.get(path)
        assert response.status_code == 403, (path, response.text)
        assert "plan" in response.text

    _entitle(client, platform_admin, True)
    assert client.get(f"{TENANT}/test-cases").status_code == 200
    _entitle(client, platform_admin, False)
    assert client.get(f"{TENANT}/test-cases").status_code == 403


def test_tenant_permission_is_required(client: TestClient, platform_admin: dict) -> None:
    tenant_id = _tenant(client, platform_admin, "Lib Four", "admin@libfour.com")
    _entitle(client, platform_admin)
    me = client.get("/api/v1/auth/me").json()["data"]
    assert "repository.global.view" in me["permissions"]
    assert "repository.global.manage" not in me["permissions"]  # platform only

    # A custom role without the permission is refused even on an entitled plan.
    role = client.post(
        "/api/v1/roles",
        json={"name": "Plain reader", "permission_codes": ["report.view"]},
    )
    assert role.status_code == 200, role.text
    role_id = role.json()["data"]["id"]
    created = client.post(
        "/api/v1/users",
        json={
            "email": "reader@libfour.com",
            "name": "Reader",
            "role_id": role_id,
            "password": "ReaderPassw0rd!",
        },
    )
    assert created.status_code == 200, created.text
    other = TestClient(client.app)
    _login_and_verify(other, tenant_id, "reader@libfour.com", "ReaderPassw0rd!")
    assert other.get(f"{TENANT}/test-cases").status_code == 403


# --- database enforcement --------------------------------------------------------------------


def test_database_makes_the_library_read_only_for_tenant_sessions(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = _tenant(client, platform_admin, "Lib Five", "admin@libfive.com")
    draft = _create(client, platform_admin, title="Stays a draft case")
    live = _create(client, platform_admin, title="Becomes a live case")
    _publish(client, platform_admin, live["id"])

    db = _tenant_db(tenant_id)
    try:
        # Reads: published only, never the draft.
        ids = {str(r[0]) for r in db.execute(text("select id from global_test_cases"))}
        assert ids == {live["id"]}
        versions = db.execute(text("select status from global_test_case_versions")).all()
        assert {r[0] for r in versions} == {"published"}
        steps = db.execute(text("select count(*) from global_test_case_version_steps")).scalar_one()
        assert steps == 2  # the live case's steps only
        # Writes: refused by row-level security.
        for statement in (
            "update global_test_cases set domain = 'Hacked'",
            "delete from global_test_cases",
            "update global_test_case_versions set title = 'Hacked title'",
            "delete from global_test_case_version_steps",
        ):
            result = db.execute(text(statement))
            assert result.rowcount == 0, statement  # RLS hides every row from the write
        with pytest.raises(DBAPIError):
            db.execute(
                text(
                    "insert into global_test_cases (display_seq, display_id, domain, created_by) "
                    "values (999, 'GTC_999999', 'X', gen_random_uuid())"
                )
            )
    finally:
        db.rollback()
        db.close()

    # The draft is untouched.
    check = _platform_db()
    try:
        row = check.execute(
            text("select domain, status from global_test_cases where id = :i"), {"i": draft["id"]}
        ).one()
        assert tuple(row) == ("Banking", "draft")
    finally:
        check.close()


def test_a_published_version_is_immutable_even_for_the_platform(
    client: TestClient, platform_admin: dict
) -> None:
    case = _create(client, platform_admin)
    published = _publish(client, platform_admin, case["id"])
    version_id = published["current_version"]["id"]

    db = _platform_db()
    try:
        for statement in (
            "update global_test_case_versions set title = 'Rewritten history' where id = :v",
            "delete from global_test_case_versions where id = :v",
            "update global_test_case_version_steps set action = 'changed' "
            "where global_version_id = :v",
            "delete from global_test_case_version_steps where global_version_id = :v",
            "insert into global_test_case_version_steps "
            "(global_version_id, step_number, action, expected) values (:v, 99, 'a', 'b')",
        ):
            with pytest.raises(DBAPIError, match="immutable"):
                db.execute(text(statement), {"v": version_id})
            db.rollback()
            from app.core.db import set_platform_context

            set_platform_context(db)
    finally:
        db.close()

    # Still intact through the API.
    detail = client.get(
        f"{PLATFORM}/test-cases/{case['id']}", headers=platform_admin["headers"]
    ).json()["data"]
    assert detail["current_version"]["title"] == "Verify card payment is declined"
    assert len(detail["current_version"]["steps"]) == 2


def test_one_draft_per_case_at_database_level(client: TestClient, platform_admin: dict) -> None:
    case = _create(client, platform_admin)
    db = _platform_db()
    try:
        with pytest.raises(DBAPIError):
            db.execute(
                text(
                    "insert into global_test_case_versions (global_test_case_id, version_number, "
                    "status, title, priority, created_by) select global_test_case_id, 2, 'draft', "
                    "'Second draft', 'High', created_by from global_test_case_versions "
                    "where global_test_case_id = :c"
                ),
                {"c": case["id"]},
            )
    finally:
        db.rollback()
        db.close()


# --- browsing --------------------------------------------------------------------------------


def test_tenant_list_search_filters_pagination_and_facets(
    client: TestClient, platform_admin: dict
) -> None:
    _tenant(client, platform_admin, "Lib Six", "admin@libsix.com")
    _entitle(client, platform_admin)
    specs = [
        ("Banking", "Cards", "Payments", "Decline an expired card", "High", "Functional"),
        ("Banking", "Cards", "Limits", "Raise the daily card limit", "Medium", "Functional"),
        ("Banking", "Loans", "Approval", "Approve a small loan", "Critical", "Security"),
        ("Insurance", "Motor", "Claims", "File a total loss claim", "High", "Functional"),
    ]
    for domain, product, module, title, priority, test_type in specs:
        case = _create(
            client,
            platform_admin,
            domain=domain,
            product=product,
            module=module,
            title=title,
            priority=priority,
            test_type=test_type,
        )
        _publish(client, platform_admin, case["id"])
    _create(client, platform_admin, title="Unpublished draft case")  # never visible

    def listing(**params) -> dict:
        return client.get(f"{TENANT}/test-cases", params=params).json()["data"]

    assert listing()["total"] == 4
    assert listing(domain="banking")["total"] == 3
    assert listing(domain="Banking", product="Cards")["total"] == 2
    assert listing(module="Claims")["total"] == 1
    assert listing(priority="High")["total"] == 2
    assert listing(test_type="Security")["total"] == 1
    assert [i["title"] for i in listing(search="loan")["items"]] == ["Approve a small loan"]
    assert listing(search="%")["total"] == 0  # LIKE wildcards are literal
    assert listing(search="Unpublished")["total"] == 0

    page1 = listing(page=1, page_size=3, sort="id")
    page2 = listing(page=2, page_size=3, sort="id")
    assert (len(page1["items"]), len(page2["items"]), page1["total"]) == (3, 1, 4)
    assert page1["items"][0]["display_id"] < page2["items"][0]["display_id"]
    assert client.get(f"{TENANT}/test-cases", params={"page_size": 1000}).status_code == 422
    assert client.get(f"{TENANT}/test-cases", params={"sort": "drop table"}).status_code == 422

    facets = client.get(f"{TENANT}/facets").json()["data"]
    assert {d["name"]: d["count"] for d in facets["domains"]} == {"Banking": 3, "Insurance": 1}
    assert {(p["domain"], p["name"]): p["count"] for p in facets["products"]}[
        ("Banking", "Cards")
    ] == 2
    assert {p["name"]: p["count"] for p in facets["priorities"]}["High"] == 2


def test_platform_list_shows_drafts_and_filters_by_status(
    client: TestClient, platform_admin: dict
) -> None:
    headers = platform_admin["headers"]
    draft = _create(client, platform_admin, title="Admin sees this draft")
    live = _create(client, platform_admin, title="Admin sees this live one")
    _publish(client, platform_admin, live["id"])

    everything = client.get(f"{PLATFORM}/test-cases", headers=headers).json()["data"]
    assert {i["id"] for i in everything["items"]} >= {draft["id"], live["id"]}
    only_drafts = client.get(
        f"{PLATFORM}/test-cases", headers=headers, params={"status": "draft"}
    ).json()["data"]
    assert {i["status"] for i in only_drafts["items"]} == {"draft"}
    assert (
        client.get(
            f"{PLATFORM}/test-cases", headers=headers, params={"status": "bogus"}
        ).status_code
        == 422
    )


def test_platform_actions_are_audited(client: TestClient, platform_admin: dict) -> None:
    case = _create(client, platform_admin)
    _publish(client, platform_admin, case["id"])
    events = client.get("/api/v1/platform/audit-events", headers=platform_admin["headers"]).json()
    types = (
        [e["event_type"] for e in events["data"]["items"]]
        if "items" in events["data"]
        else [e["event_type"] for e in events["data"]]
    )
    assert "global_library.case_created" in types
    assert "global_library.case_published" in types


def test_new_plan_field_defaults_off(client: TestClient, platform_admin: dict) -> None:
    response = client.post(
        "/api/v1/platform/plans",
        headers=platform_admin["headers"],
        json={"code": "lib-test", "name": "Lib test"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["global_library_enabled"] is False
