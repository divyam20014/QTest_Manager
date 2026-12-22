"""Data leaving the tenant is on the audit trail: the whole-tenant export (requested and
downloaded) and the test case and defect exports (CSV and Excel)."""

from fastapi.testclient import TestClient

from app.services import job_service
from tests.test_execution import (
    _bootstrap_tenant,
    _create_approved_case,
    _create_project,
    _login_and_verify,
)

API = "/api/v1"


def _actions(client: TestClient) -> list[str]:
    rows = client.get(f"{API}/audit-logs", params={"page_size": 200}).json()["data"]
    items = rows["items"] if isinstance(rows, dict) else rows
    return [row["action"] for row in items]


def _signed_in(client: TestClient, platform_admin: dict) -> str:
    tenant_id = _bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    _login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    return tenant_id


def test_the_whole_tenant_export_is_audited_when_requested_and_when_downloaded(
    client: TestClient, platform_admin: dict, db_session
) -> None:
    _signed_in(client, platform_admin)
    job_id = client.post(f"{API}/export").json()["data"]["job_id"]
    assert "tenant.export_requested" in _actions(client)
    assert "tenant.export_downloaded" not in _actions(client)

    assert job_service.run_once(db_session) is True
    assert client.get(f"{API}/export/jobs/{job_id}/download").status_code == 200

    assert "tenant.export_downloaded" in _actions(client)


def test_test_case_and_defect_exports_are_audited(client: TestClient, platform_admin: dict) -> None:
    _signed_in(client, platform_admin)
    project_id = _create_project(client)["id"]
    _create_approved_case(client, project_id, "Exported case")
    before = _actions(client)
    assert "testcase.exported" not in before
    assert "defect.exported" not in before

    for path in (
        f"/projects/{project_id}/test-cases/export.csv",
        f"/projects/{project_id}/test-cases/export.xlsx",
        "/defects/export.csv",
        "/defects/export.xlsx",
    ):
        assert client.get(API + path).status_code == 200, path

    after = _actions(client)
    assert after.count("testcase.exported") == 2
    assert after.count("defect.exported") == 2
