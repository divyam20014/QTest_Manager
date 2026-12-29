from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.errors import AppError, NotFoundError
from app.core.logging import logger
from app.core.storage import get_storage_backend
from app.models.background_job import BackgroundJob
from app.schemas.job import JobOut

CSV_IMPORT_JOB_TYPE = "csv_import"

# Job types that are safe to run again after a crash or a transient error: they only read
# data and write a fresh archive. Imports are NOT in this set -- a half-finished import
# that is re-run would create its rows twice -- so they fail once and the user re-runs them.
_RETRYABLE_JOB_TYPES = frozenset({"tenant_export", "repository_export"})
_STOPPED_MESSAGE = "The worker stopped while running this job. Please start it again."


def _is_retryable(job: BackgroundJob) -> bool:
    return job.job_type in _RETRYABLE_JOB_TYPES and job.attempts < get_settings().job_max_attempts


def _schedule_retry(job: BackgroundJob, now: datetime) -> None:
    settings = get_settings()
    delay = settings.job_retry_backoff_seconds * (2 ** max(job.attempts - 1, 0))
    job.status = "queued"
    job.run_after = now + timedelta(seconds=delay)
    job.started_at = None
    job.error = None


def enqueue(
    db: Session, tenant_id: UUID, created_by: UUID, job_type: str, payload: dict
) -> BackgroundJob:
    """Tier 1 / ADR-053: DB-backed job queue (SR-6.10), not Celery/Redis --
    the approved stack has no cache/broker layer. `background_jobs` is
    deliberately exempt from RLS (see app/models/background_job.py); the
    tenant_id column is still always set and is the only thing every
    tenant-facing read filters by."""
    job = BackgroundJob(
        tenant_id=tenant_id, job_type=job_type, payload=payload, created_by=created_by
    )
    db.add(job)
    db.commit()
    return job


# ADR-229: AI runs take minutes on a CPU model. The worker runs them on their own lane
# (thread), so an export or import never waits behind a model call and vice versa.
AI_JOB_TYPES = frozenset({"ai_execution"})


def claim_one(
    db: Session,
    *,
    only_types: frozenset[str] | None = None,
    exclude_types: frozenset[str] | None = None,
) -> BackgroundJob | None:
    """Atomically claims the oldest queued job across ALL tenants.

    `FOR UPDATE SKIP LOCKED` lets multiple worker processes poll the same
    table concurrently without blocking on each other or double-claiming a
    row: a locked-but-still-queued row is simply skipped by a concurrent
    claimant, not waited on. Commits immediately after flipping the status
    to 'running' so the row lock (held only until commit) is released
    right away -- the 'running' status itself, not the lock, is what
    prevents a second claim.

    `only_types` / `exclude_types` pick a lane (ADR-229); neither means any job.
    """
    now = datetime.now(UTC)
    conditions = [
        BackgroundJob.status == "queued",
        or_(BackgroundJob.run_after.is_(None), BackgroundJob.run_after <= now),
    ]
    if only_types:
        conditions.append(BackgroundJob.job_type.in_(only_types))
    if exclude_types:
        conditions.append(BackgroundJob.job_type.not_in(exclude_types))
    job = db.execute(
        select(BackgroundJob)
        .where(*conditions)
        .order_by(BackgroundJob.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).scalar_one_or_none()
    if job is None:
        return None

    job.status = "running"
    job.started_at = now
    job.run_after = None
    job.attempts += 1
    db.commit()
    return job


def requeue_stale_jobs(db: Session) -> int:
    """Reaper for jobs whose worker died: a job still "running" long after it started
    is put back in the queue (when it is safe to repeat and attempts remain) or failed
    with a clear message. Returns how many jobs it touched."""
    now = datetime.now(UTC)
    cutoff = now - timedelta(minutes=get_settings().job_stale_minutes)
    stale = (
        db.execute(
            select(BackgroundJob)
            .where(BackgroundJob.status == "running", BackgroundJob.started_at < cutoff)
            .with_for_update(skip_locked=True)
        )
        .scalars()
        .all()
    )
    for job in stale:
        if _is_retryable(job):
            _schedule_retry(job, now)
            logger.warning("requeued stale job job_id=%s type=%s", job.id, job.job_type)
        else:
            job.status = "failed"
            job.error = _STOPPED_MESSAGE
            job.finished_at = now
            logger.error("failed stale job job_id=%s type=%s", job.id, job.job_type)
    db.commit()
    return len(stale)


def run_job(db: Session, job: BackgroundJob) -> None:
    """Executes a claimed job and records its outcome. Tenant context is
    set per-job inside the worker's own transaction (ADR-007's RLS GUC is
    transaction-local -- it must never be reused across jobs for
    different tenants)."""
    # Imported here, not at module load, to avoid import cycles (the API
    # modules for these import both job_service and their own service).
    from app.services import (
        csv_import_service,
        export_service,
        import_export_service,
        repository_export_service,
        repository_import_service,
    )
    from app.services.ai import executions as ai_executions
    from app.services.ai import knowledge as ai_knowledge

    set_tenant_context(db, str(job.tenant_id))
    try:
        if job.job_type == CSV_IMPORT_JOB_TYPE:
            report = csv_import_service.import_test_cases(
                db,
                job.tenant_id,
                job.payload["role_code"],
                UUID(job.payload["actor_user_id"]),
                job.payload["csv_text"],
            )
            job.result = report.model_dump(mode="json")
            job.status = "succeeded"
        elif job.job_type == import_export_service.COMMIT_JOB_TYPE:
            job.result = import_export_service.run_commit_job(db, job)
            job.status = "succeeded"
        elif job.job_type == repository_import_service.COMMIT_JOB_TYPE:
            job.result = repository_import_service.run_commit_job(db, job)
            job.status = "succeeded"
        elif job.job_type == repository_export_service.JOB_TYPE:
            job.result = repository_export_service.run_export_job(db, job)
            job.status = "succeeded"
        elif job.job_type == ai_executions.JOB_TYPE:
            # The run records its own outcome on the execution; the job only points at it.
            job.result = ai_executions.run_execution(db, job)
            set_tenant_context(db, str(job.tenant_id))
            job.status = "succeeded"
        elif job.job_type == ai_knowledge.JOB_TYPE:
            # ADR-230: the outcome (extracted, partial, failed) is recorded on the source.
            job.result = ai_knowledge.run_extract_job(db, job)
            set_tenant_context(db, str(job.tenant_id))
            job.status = "succeeded"
        elif job.job_type == export_service.TENANT_EXPORT_JOB_TYPE:
            job.result = export_service.run_export(db, job.tenant_id)
            job.status = "succeeded"
        else:
            raise ValueError(f"Unknown job_type: {job.job_type}")
    except AppError as exc:
        db.rollback()
        set_tenant_context(db, str(job.tenant_id))
        job.status = "failed"
        job.error = exc.message
    except Exception:  # noqa: BLE001 -- a job must never crash the worker loop
        db.rollback()
        set_tenant_context(db, str(job.tenant_id))
        logger.exception("background job failed job_id=%s type=%s", job.id, job.job_type)
        if _is_retryable(job):
            _schedule_retry(job, datetime.now(UTC))
            db.commit()
            return
        job.status = "failed"
        # Raw exception text (SQL, driver, file paths) must not reach the
        # tenant-visible job result; the traceback goes to the server log.
        job.error = "The job failed due to an unexpected error. Contact support with the job id."

    job.finished_at = datetime.now(UTC)
    db.commit()


def purge_finished_jobs(db: Session, batch: int = 200) -> int:
    """Retention sweep: a finished job older than ``job_retention_days`` no longer
    needs its input payload (uploaded CSV text can hold test data) and a tenant
    export archive should not live forever. Returns how many jobs were purged."""
    days = get_settings().job_retention_days
    if days <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(days=days)
    jobs = (
        db.execute(
            select(BackgroundJob)
            .where(
                BackgroundJob.status.in_(("succeeded", "failed")),
                BackgroundJob.finished_at < cutoff,
                or_(
                    BackgroundJob.payload != {},
                    and_(
                        BackgroundJob.job_type == "tenant_export",
                        BackgroundJob.result.has_key("storage_ref"),
                    ),
                ),
            )
            .limit(batch)
        )
        .scalars()
        .all()
    )
    for job in jobs:
        ref = (job.result or {}).get("storage_ref") if job.job_type == "tenant_export" else None
        if ref:
            try:
                get_storage_backend().delete(ref)
            except Exception:  # noqa: BLE001 -- a missing file must not block the purge
                logger.warning("could not delete expired export job_id=%s", job.id)
            job.result = {"expired": True}
        job.payload = {}
    db.commit()
    return len(jobs)


def run_once(
    db: Session,
    *,
    only_types: frozenset[str] | None = None,
    exclude_types: frozenset[str] | None = None,
) -> bool:
    """Claims and runs a single job (of the given lane). Returns False if none was available."""
    job = claim_one(db, only_types=only_types, exclude_types=exclude_types)
    if job is None:
        return False
    run_job(db, job)
    return True


def _to_out(job: BackgroundJob) -> JobOut:
    return JobOut(
        id=job.id,
        job_type=job.job_type,
        status=job.status,  # type: ignore[arg-type]
        error=job.error,
        result=job.result,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def get_job(
    db: Session,
    tenant_id: UUID,
    job_id: UUID,
    *,
    job_type: str | None = None,
    created_by: UUID | None = None,
) -> JobOut:
    """Tenant-scoped at the service layer (background_jobs has no RLS --
    see the model's docstring), the same unguessable-id-plus-explicit-
    filter trust model Session already uses.

    Callers should also pass ``job_type`` (so an endpoint for one kind of job
    cannot read another kind, e.g. a tenant export) and, for per-user jobs,
    ``created_by`` (so one user cannot read another user's import report)."""
    stmt = select(BackgroundJob).where(
        BackgroundJob.tenant_id == tenant_id, BackgroundJob.id == job_id
    )
    if job_type is not None:
        stmt = stmt.where(BackgroundJob.job_type == job_type)
    if created_by is not None:
        stmt = stmt.where(BackgroundJob.created_by == created_by)
    job = db.execute(stmt).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Job not found")
    return _to_out(job)
