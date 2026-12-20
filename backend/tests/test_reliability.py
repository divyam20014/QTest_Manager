"""Reliability round: e-mail outbox, job retry/reaper, sweep lock, schedule claim-first."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.email_outbox import queue_email
from app.core.sweep_lock import sweep_lock
from app.models.background_job import BackgroundJob
from app.services import job_service
from tests.test_auth_flow import _bootstrap_tenant, _login_and_verify


# ---------------------------------------------------------------- outbox
def test_email_is_sent_only_after_commit(db_session) -> None:
    sent: list[str] = []
    queue_email(db_session, sent.append, "a")
    assert sent == []  # nothing leaves before the transaction commits
    db_session.commit()
    assert sent == ["a"]


def test_rolled_back_transaction_sends_nothing(db_session) -> None:
    sent: list[str] = []
    db_session.execute(text("SELECT 1"))  # real work, so a transaction is open
    queue_email(db_session, sent.append, "a")
    db_session.rollback()
    db_session.commit()
    assert sent == []


def test_delivery_failure_never_breaks_the_commit(db_session) -> None:
    def boom(_: str) -> None:
        raise RuntimeError("smtp down")

    queue_email(db_session, boom, "a")
    db_session.commit()  # must not raise


# ---------------------------------------------------------------- sweep lock
def test_sweep_lock_is_exclusive() -> None:
    with sweep_lock("unit-test") as first:
        assert first is True
        with sweep_lock("unit-test") as second:
            assert second is False  # another replica would skip this round
        with sweep_lock("other-name") as other:
            assert other is True
    with sweep_lock("unit-test") as again:
        assert again is True  # released


# ---------------------------------------------------------------- jobs
@pytest.fixture
def tenant_and_user(client: TestClient, platform_admin: dict):
    bootstrap = _bootstrap_tenant(client, platform_admin)
    return UUID(bootstrap["tenant"]["id"]), UUID(bootstrap["admin_user_id"])


def _enqueue(db, tenant_id, user_id, job_type, payload=None) -> BackgroundJob:
    return job_service.enqueue(db, tenant_id, user_id, job_type, payload or {})


def _run_next(db) -> None:
    job = job_service.claim_one(db)
    assert job is not None
    job_service.run_job(db, job)


def test_failed_export_is_retried_with_backoff_then_gives_up(
    db_session, tenant_and_user, monkeypatch
) -> None:
    from app.services import export_service

    tenant_id, user_id = tenant_and_user
    monkeypatch.setattr(export_service, "run_export", lambda *a, **k: 1 / 0)
    job = _enqueue(db_session, tenant_id, user_id, "tenant_export")
    max_attempts = get_settings().job_max_attempts

    _run_next(db_session)
    db_session.refresh(job)
    assert job.status == "queued" and job.attempts == 1
    assert job.run_after is not None and job.run_after > datetime.now(UTC)
    assert job_service.claim_one(db_session) is None  # backing off: not claimable yet

    for attempt in range(2, max_attempts + 1):
        job.run_after = datetime.now(UTC) - timedelta(seconds=1)
        db_session.commit()
        _run_next(db_session)
        db_session.refresh(job)
        assert job.attempts == attempt
    assert job.status == "failed"
    assert "division" not in (job.error or "")  # no raw exception text for the tenant
    assert job.finished_at is not None


def test_import_job_is_never_retried(db_session, tenant_and_user, monkeypatch) -> None:
    from app.services import csv_import_service

    tenant_id, user_id = tenant_and_user
    monkeypatch.setattr(csv_import_service, "import_test_cases", lambda *a, **k: 1 / 0)
    job = _enqueue(
        db_session,
        tenant_id,
        user_id,
        job_service.CSV_IMPORT_JOB_TYPE,
        {"role_code": "admin", "actor_user_id": str(user_id), "csv_text": "x"},
    )
    _run_next(db_session)
    db_session.refresh(job)
    assert job.status == "failed" and job.attempts == 1  # repeating an import would duplicate


def test_reaper_requeues_safe_jobs_and_fails_unsafe_ones(db_session, tenant_and_user) -> None:
    tenant_id, user_id = tenant_and_user
    old = datetime.now(UTC) - timedelta(minutes=get_settings().job_stale_minutes + 5)
    safe = _enqueue(db_session, tenant_id, user_id, "tenant_export")
    unsafe = _enqueue(db_session, tenant_id, user_id, job_service.CSV_IMPORT_JOB_TYPE)
    fresh = _enqueue(db_session, tenant_id, user_id, "tenant_export")
    for job, started in ((safe, old), (unsafe, old), (fresh, datetime.now(UTC))):
        job.status, job.started_at, job.attempts = "running", started, 1
    db_session.commit()

    assert job_service.requeue_stale_jobs(db_session) == 2
    for job in (safe, unsafe, fresh):
        db_session.refresh(job)
    assert safe.status == "queued" and safe.run_after is not None
    assert unsafe.status == "failed" and "start it again" in unsafe.error
    assert fresh.status == "running"  # still within the allowed time


def test_claim_respects_run_after(db_session, tenant_and_user) -> None:
    tenant_id, user_id = tenant_and_user
    job = _enqueue(db_session, tenant_id, user_id, "tenant_export")
    job.run_after = datetime.now(UTC) + timedelta(hours=1)
    db_session.commit()
    assert job_service.claim_one(db_session) is None
    job.run_after = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()
    claimed = job_service.claim_one(db_session)
    assert claimed is not None and claimed.id == job.id


# ---------------------------------------------------------------- export streaming
def test_tenant_export_streams_and_reports_a_correct_size(
    client: TestClient, platform_admin: dict, db_session
) -> None:
    import io
    import json
    import zipfile

    from app.core.storage import get_storage_backend
    from app.services import export_service

    bootstrap = _bootstrap_tenant(client, platform_admin)
    tenant_id = UUID(bootstrap["tenant"]["id"])
    from app.core.db import set_tenant_context

    set_tenant_context(db_session, str(tenant_id))
    result = export_service.run_export(db_session, tenant_id)
    data = get_storage_backend().read(result["storage_ref"])
    assert result["size_bytes"] == len(data)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        users = json.loads(archive.read("users.json"))
        assert manifest["counts"]["users"] == len(users) >= 1
        assert "password_hash" not in users[0]
