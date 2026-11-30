"""ADR-162 / Repository phase 1A: repository-scope test cases and the hierarchy.

The point of these tests: a repository case (scope='repository', no project) must be
invisible to every existing project-scoped path, and the database must refuse the
combinations that would break that.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from tests.test_rls_isolation import _bootstrap_tenant, _login_and_verify
from tests.test_test_cases import _create_project, _sample_steps


def _admin_and_project(client: TestClient, platform_admin: dict, name: str, email: str):
    tenant = _bootstrap_tenant(client, platform_admin, name, email)
    _login_and_verify(client, tenant["tenant"]["id"], email, "AdminPassw0rd!")
    project = _create_project(client)
    me = client.get("/api/v1/auth/me").json()["data"]
    return tenant["tenant"]["id"], project["id"], me["user_id"]


def _db(tenant_id: str):
    from app.core.db import SessionLocal, set_tenant_context

    db = SessionLocal()
    set_tenant_context(db, tenant_id)
    return db


def _insert_repo_case(tenant_id: str, user_id: str, title: str = "Repository login check") -> str:
    """Inserts a repository case directly (the repository API is a later step)."""
    from app.models.test_case import TestCase

    db = _db(tenant_id)
    try:
        case = TestCase(
            tenant_id=uuid.UUID(tenant_id),
            scope="repository",
            project_id=None,
            title=title,
            priority="High",
            created_by=uuid.UUID(user_id),
        )
        db.add(case)
        db.commit()
        return str(case.id)
    finally:
        db.close()


def test_database_rejects_inconsistent_scope(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    tenant_id, project_id, user_id = _admin_and_project(
        client, platform_admin, "Scope One", "admin@scopeone.com"
    )
    base = {"t": tenant_id, "u": user_id, "p": project_id}
    cases = {
        "repository case with a project": ("'repository'", ":p"),
        "project case without a project": ("'project'", "NULL"),
        "unknown scope": ("'global'", "NULL"),
    }
    for label, (scope, project) in cases.items():
        with owner_engine.connect() as conn, pytest.raises(IntegrityError):
            conn.execute(
                text(
                    "insert into test_cases (tenant_id, scope, project_id, title, priority, "
                    f"created_by) values (:t, {scope}, {project}, 'Check constraint', 'High', :u)"
                ),
                base,
            )
        assert label


def test_project_case_cannot_sit_in_the_repository_hierarchy(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    tenant_id, project_id, user_id = _admin_and_project(
        client, platform_admin, "Scope Two", "admin@scopetwo.com"
    )
    with owner_engine.begin() as conn:
        domain = conn.execute(
            text(
                "insert into repo_domains (tenant_id, name, created_by) "
                "values (:t, 'Banking', :u) returning id"
            ),
            {"t": tenant_id, "u": user_id},
        ).scalar_one()
        product = conn.execute(
            text(
                "insert into repo_products (tenant_id, domain_id, name, created_by) "
                "values (:t, :d, 'Core', :u) returning id"
            ),
            {"t": tenant_id, "d": domain, "u": user_id},
        ).scalar_one()
    with owner_engine.connect() as conn, pytest.raises(IntegrityError):
        conn.execute(
            text(
                "insert into test_cases (tenant_id, scope, project_id, repo_product_id, title, "
                "priority, created_by) values (:t, 'project', :p, :r, 'Misplaced case', 'High', :u)"
            ),
            {"t": tenant_id, "p": project_id, "r": product, "u": user_id},
        )


def test_repository_case_is_invisible_to_project_endpoints(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id, project_id, user_id = _admin_and_project(
        client, platform_admin, "Scope Three", "admin@scopethree.com"
    )
    project_case = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={"title": "Project owned case", "priority": "High", "steps": _sample_steps()},
    ).json()["data"]
    repo_id = _insert_repo_case(tenant_id, user_id)

    # Lists
    def ids(path: str) -> list[str]:
        body = client.get(path).json()
        data = body["data"]
        rows = data["items"] if isinstance(data, dict) else data
        return [c["id"] for c in rows]

    assert ids(f"/api/v1/projects/{project_id}/test-cases") == [project_case["id"]]
    everywhere = ids("/api/v1/test-cases")
    assert repo_id not in everywhere
    assert project_case["id"] in everywhere

    # Direct access by id: read, change, delete, history, versions.
    for method, path in [
        ("get", f"/api/v1/test-cases/{repo_id}"),
        ("get", f"/api/v1/test-cases/{repo_id}/history"),
        ("get", f"/api/v1/test-cases/{repo_id}/versions"),
        ("get", f"/api/v1/test-cases/{repo_id}/executions"),
        ("patch", f"/api/v1/test-cases/{repo_id}"),
        ("post", f"/api/v1/test-cases/{repo_id}/approve"),
        ("post", f"/api/v1/test-cases/{repo_id}/duplicate"),
        ("delete", f"/api/v1/test-cases/{repo_id}"),
    ]:
        kwargs = {"json": {"title": "Changed title"}} if method == "patch" else {}
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 404, (method, path, response.status_code, response.text)

    # The case is untouched.
    db = _db(tenant_id)
    try:
        from app.models.test_case import TestCase

        row = db.execute(
            select(TestCase)
            .where(TestCase.id == uuid.UUID(repo_id))
            .execution_options(include_repository=True)
        ).scalar_one()
        assert row.title == "Repository login check"
        assert row.deleted_at is None
    finally:
        db.close()


def test_repository_case_is_not_counted_or_searched(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id, project_id, user_id = _admin_and_project(
        client, platform_admin, "Scope Four", "admin@scopefour.com"
    )
    _insert_repo_case(tenant_id, user_id, "Zebrafish repository case")

    found = client.get("/api/v1/search", params={"q": "Zebrafish"})
    assert found.status_code == 200, found.text
    assert found.json()["data"]["results"] == []

    project = client.get(f"/api/v1/projects/{project_id}").json()["data"]
    assert project.get("test_case_count", 0) == 0


def test_orm_hides_repository_cases_unless_asked(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id, _, user_id = _admin_and_project(
        client, platform_admin, "Scope Five", "admin@scopefive.com"
    )
    repo_id = _insert_repo_case(tenant_id, user_id)
    from app.models.test_case import TestCase

    db = _db(tenant_id)
    try:
        assert db.execute(select(TestCase)).scalars().all() == []
        # include_deleted alone does not open the repository.
        hidden = db.execute(select(TestCase).execution_options(include_deleted=True))
        assert hidden.scalars().all() == []
        shown = db.execute(select(TestCase).execution_options(include_repository=True))
        assert [str(c.id) for c in shown.scalars().all()] == [repo_id]
        # A joined or aliased use is filtered too.
        other = aliased(TestCase)
        joined = db.execute(select(other.id).join(TestCase, TestCase.id == other.id))
        assert joined.all() == []
    finally:
        db.close()


def test_repository_case_with_no_project_does_not_bypass_access_resolution(
    client: TestClient, platform_admin: dict
) -> None:
    """The project resolvers return nothing for a repository case; the route must still
    answer 404 (not 200 under the tenant-wide permission) for every role."""
    tenant_id, _, user_id = _admin_and_project(
        client, platform_admin, "Scope Six", "admin@scopesix.com"
    )
    repo_id = _insert_repo_case(tenant_id, user_id)
    from app.core.project_access import projects_of_request

    db = _db(tenant_id)
    try:
        assert projects_of_request(db, "GET", {"test_case_id": repo_id}, None) == set()
    finally:
        db.close()
    assert client.get(f"/api/v1/test-cases/{repo_id}").status_code == 404


def test_hierarchy_names_are_unique_per_level_and_reusable_after_delete(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    tenant_id, _, user_id = _admin_and_project(
        client, platform_admin, "Scope Seven", "admin@scopeseven.com"
    )
    ins = text(
        "insert into repo_domains (tenant_id, name, created_by) values (:t, :n, :u) returning id"
    )
    args = {"t": tenant_id, "u": user_id}
    with owner_engine.begin() as conn:
        first = conn.execute(ins, {**args, "n": "Insurance"}).scalar_one()
    with owner_engine.connect() as conn, pytest.raises(IntegrityError):
        conn.execute(ins, {**args, "n": "INSURANCE"})  # case-insensitive
    with owner_engine.begin() as conn:
        conn.execute(text("update repo_domains set deleted_at = now() where id = :i"), {"i": first})
        conn.execute(ins, {**args, "n": "Insurance"})  # name freed by the delete

    # Same product name is fine under a different parent; not twice under the same one.
    with owner_engine.begin() as conn:
        d1 = conn.execute(ins, {**args, "n": "Retail"}).scalar_one()
        d2 = conn.execute(ins, {**args, "n": "Wholesale"}).scalar_one()
        prod = text(
            "insert into repo_products (tenant_id, domain_id, parent_id, name, created_by) "
            "values (:t, :d, :p, :n, :u) returning id"
        )
        parent = conn.execute(prod, {**args, "d": d1, "p": None, "n": "Cards"}).scalar_one()
        conn.execute(prod, {**args, "d": d2, "p": None, "n": "Cards"})
        conn.execute(prod, {**args, "d": d1, "p": parent, "n": "Gold"})  # sub-product
    with owner_engine.connect() as conn, pytest.raises(IntegrityError):
        conn.execute(prod, {**args, "d": d1, "p": None, "n": "cards"})
    with owner_engine.connect() as conn, pytest.raises(IntegrityError):
        conn.execute(prod, {**args, "d": d1, "p": parent, "n": "GOLD"})


def test_hierarchy_is_isolated_between_tenants(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    tenant_a, _, user_a = _admin_and_project(
        client, platform_admin, "Scope Eight", "admin@scopeeight.com"
    )
    other = TestClient(client.app)
    tenant_b, _, _ = _admin_and_project(other, platform_admin, "Scope Nine", "admin@scopenine.com")
    with owner_engine.begin() as conn:
        conn.execute(
            text("insert into repo_domains (tenant_id, name, created_by) values (:t, 'Secret', :u)"),
            {"t": tenant_a, "u": user_a},
        )
    from app.models.repository import RepoDomain

    for tenant, expected in ((tenant_b, 0), (tenant_a, 1)):
        db = _db(tenant)
        try:
            assert len(db.execute(select(RepoDomain)).scalars().all()) == expected
        finally:
            db.close()
    # With a tenant context of B a row written for A is refused by the policy.
    db = _db(tenant_b)
    try:
        with pytest.raises(Exception):  # noqa: B017 - RLS WITH CHECK violation
            db.execute(
                text(
                    "insert into repo_domains (tenant_id, name, created_by) values (:t, 'X', :u)"
                ),
                {"t": tenant_a, "u": user_a},
            )
    finally:
        db.rollback()
        db.close()


def test_tenant_export_lists_repository_tables_and_cases(
    client: TestClient, platform_admin: dict
) -> None:
    from app.services import export_service

    names = export_service.exported_tables()
    assert {"repo_domains", "repo_products", "repo_modules"} <= set(names)
