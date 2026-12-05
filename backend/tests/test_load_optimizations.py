"""Changes made after the load and stress test (docs/Load_Stress_Test_Report.md):

* audit events are written at commit and vanish with a rollback or a rolled-back savepoint,
* `step_verdict_totals` (ADR-177) always equals a scan of the step verdicts,
* the unpaged project run list is capped and the paged form returns `{items, total}`.
"""

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.test_performance import (
    _bootstrap_tenant,
    _create_approved_case,
    _create_project,
    _login_and_verify,
)


def _tenant_and_admin(db_session, suffix: str):
    from app.core.db import set_tenant_context
    from app.schemas.platform import TenantCreateRequest
    from app.services import platform_service

    tenant, admin = platform_service.create_tenant_with_admin(
        db_session,
        TenantCreateRequest(
            tenant_name=f"Deferred Audit {suffix}",
            admin_name="Admin",
            admin_email=f"admin@deferred-{suffix}.co",
            admin_password="AdminPassw0rd!",
        ),
    )
    set_tenant_context(db_session, str(tenant.id))
    return tenant, admin


def _count(db_session, tenant, action: str) -> int:
    from app.core.db import set_tenant_context

    set_tenant_context(db_session, str(tenant.id))
    return db_session.execute(
        text("select count(*) from audit_logs where tenant_id = :t and action = :a"),
        {"t": str(tenant.id), "a": action},
    ).scalar_one()


def _record(db_session, tenant, admin, action: str) -> None:
    from app.core import audit

    audit.record_audit_event(
        db_session,
        tenant_id=tenant.id,
        user_id=admin.id,
        action=action,
        entity_type="test",
        entity_id=uuid4(),
        metadata={"k": "v"},
    )


def test_audit_event_is_written_at_commit_and_chain_verifies(db_session) -> None:
    from app.core.db import set_tenant_context
    from app.services import audit_service

    tenant, admin = _tenant_and_admin(db_session, "commit")
    _record(db_session, tenant, admin, "test.deferred_a")
    _record(db_session, tenant, admin, "test.deferred_b")
    db_session.commit()
    assert _count(db_session, tenant, "test.deferred_a") == 1
    assert _count(db_session, tenant, "test.deferred_b") == 1
    set_tenant_context(db_session, str(tenant.id))
    assert audit_service.verify_chain(db_session, tenant.id).valid


def test_audit_event_is_dropped_by_a_rollback(db_session) -> None:
    tenant, admin = _tenant_and_admin(db_session, "rollback")
    _record(db_session, tenant, admin, "test.rolled_back")
    db_session.rollback()
    assert _count(db_session, tenant, "test.rolled_back") == 0
    # Nothing is left queued for the next transaction either.
    db_session.commit()
    assert _count(db_session, tenant, "test.rolled_back") == 0


def test_audit_event_of_a_rolled_back_savepoint_is_dropped(db_session) -> None:
    from app.core.db import set_tenant_context
    from app.services import audit_service

    tenant, admin = _tenant_and_admin(db_session, "savepoint")
    _record(db_session, tenant, admin, "test.outer")
    try:
        with db_session.begin_nested():
            _record(db_session, tenant, admin, "test.inner_lost")
            raise RuntimeError("undo the savepoint")
    except RuntimeError:
        pass
    with db_session.begin_nested():
        _record(db_session, tenant, admin, "test.inner_kept")
    db_session.commit()
    assert _count(db_session, tenant, "test.outer") == 1
    assert _count(db_session, tenant, "test.inner_lost") == 0
    assert _count(db_session, tenant, "test.inner_kept") == 1
    set_tenant_context(db_session, str(tenant.id))
    assert audit_service.verify_chain(db_session, tenant.id).valid


def _scan_and_totals(owner_engine) -> tuple[dict, dict]:
    with owner_engine.connect() as conn:
        scan = {
            r.verdict: r.n
            for r in conn.execute(
                text(
                    "select s.verdict, count(*) n from execution_steps s "
                    "join test_run_cases rc on rc.id = s.test_run_case_id "
                    "join test_runs r on r.id = rc.test_run_id "
                    "where s.verdict is not null and r.deleted_at is null group by s.verdict"
                )
            )
        }
        totals = {
            r.verdict: r.n
            for r in conn.execute(
                text(
                    "select verdict, sum(n)::bigint n from step_verdict_totals "
                    "group by verdict having sum(n) <> 0"
                )
            )
        }
    return scan, totals


def test_step_totals_follow_verdicts_and_run_soft_delete(
    client: TestClient, platform_admin: dict, owner_engine
) -> None:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    project = _create_project(client, "Totals Project")
    cases = [_create_approved_case(client, project["id"], f"Totals case {i}") for i in range(2)]
    run = client.post(
        f"/api/v1/projects/{project['id']}/test-runs",
        json={"name": "Totals run", "run_type": "Smoke", "test_case_ids": [c["id"] for c in cases]},
    ).json()["data"]
    run = client.get(f"/api/v1/test-runs/{run['id']}").json()["data"]

    assert _scan_and_totals(owner_engine) == ({}, {})  # no verdict recorded yet
    steps = []
    for run_case in run["cases"]:
        steps += client.get(f"/api/v1/test-run-cases/{run_case['id']}/steps").json()["data"]
    assert len(steps) >= 2
    for index, step in enumerate(steps):
        verdict = "pass" if index % 2 == 0 else "fail"
        body = (
            {"verdict": verdict, "actual_result": "it broke"}
            if verdict == "fail"
            else {"verdict": verdict}
        )
        response = client.post(f"/api/v1/execution-steps/{step['id']}/verdict", json=body)
        assert response.status_code == 200, response.text
    scan, totals = _scan_and_totals(owner_engine)
    assert scan and totals == scan

    # A changed verdict moves the count.
    first = steps[0]["id"]
    assert (
        client.post(
            f"/api/v1/execution-steps/{first}/verdict",
            json={"verdict": "fail", "actual_result": "changed"},
        ).status_code
        == 200
    )
    scan, totals = _scan_and_totals(owner_engine)
    assert totals == scan

    # The dashboard reads the totals.
    summary = client.get("/api/v1/dashboard/summary").json()["data"]
    assert summary is not None

    # Soft-deleting the run takes its steps out; restoring puts them back.
    assert client.delete(f"/api/v1/test-runs/{run['id']}").status_code in (200, 204)
    scan, totals = _scan_and_totals(owner_engine)
    assert scan == {} and totals == {}
    with owner_engine.begin() as conn:
        conn.execute(
            text("update test_runs set deleted_at = null, deleted_by = null where id = :i"),
            {"i": run["id"]},
        )
    scan, totals = _scan_and_totals(owner_engine)
    assert scan and totals == scan


def test_project_run_list_is_capped_and_pageable(
    client: TestClient, platform_admin: dict, monkeypatch
) -> None:
    from app.services import execution_service

    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    project = _create_project(client, "Paging Project")
    case = _create_approved_case(client, project["id"], "Paging case")
    for index in range(5):
        response = client.post(
            f"/api/v1/projects/{project['id']}/test-runs",
            json={
                "name": f"Paging run {index}",
                "run_type": "Smoke",
                "test_case_ids": [case["id"]],
            },
        )
        assert response.status_code == 200, response.text

    url = f"/api/v1/projects/{project['id']}/test-runs"
    plain = client.get(url)
    assert len(plain.json()["data"]) == 5 and "x-result-truncated" not in plain.headers

    monkeypatch.setattr(execution_service, "RUN_PLAIN_LIST_CAP", 3)
    capped = client.get(url)
    assert [r["name"] for r in capped.json()["data"]] == [
        "Paging run 4",
        "Paging run 3",
        "Paging run 2",
    ]
    assert capped.headers["x-result-truncated"] == "true"

    page = client.get(url, params={"page": 2, "page_size": 2}).json()["data"]
    assert page["total"] == 5
    assert [r["name"] for r in page["items"]] == ["Paging run 2", "Paging run 1"]
