"""Tier 1 / ADR-053: background job worker (SR-6.10 -- CSV import off the
request path). A lightweight DB-backed polling worker, not Celery/Redis:
the approved stack has no cache/broker layer (see app/core/rate_limit.py's
own note on the same constraint). Run as `python -m app.worker`, a second
container alongside `api` in both docker-compose.yml and
docker-compose.prod.yml.
"""

import signal
import threading
import time

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.logging import configure_logging, logger
from app.core.sweep_lock import sweep_lock
from app.services import (
    allocation_service,
    audit_checkpoint_service,
    defect_service,
    job_service,
    report_schedule_service,
)
from app.services.ai import executions as ai_executions
from app.services.ai import knowledge as ai_knowledge
from app.services.ai import report_schedules as ai_report_schedules

settings = get_settings()

# Stage 2, 5.2 (IN1): set by SIGTERM / SIGINT (`docker stop`). Every wait below is a wait on this
# flag, so the worker notices within a moment, finishes the job it is on, and exits. Python as
# PID 1 ignores SIGTERM unless a handler is installed, which used to make `docker stop` wait out
# the whole grace period and then kill the container. A job that outlives the grace period is
# still requeued by the stale-job reaper, as after any crash.
_stopping = threading.Event()


def request_stop(signum: int | None = None, frame: object | None = None) -> None:
    """Signal handler (also callable directly): asks the loops to finish and exit."""
    _stopping.set()


def install_signal_handlers() -> None:
    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)


# Pass C (deferred item #4, bug #19): the SLA-breach sweep is a periodic
# check, not a per-job-claim action, so it runs on its own cadence
# independent of how often jobs are being claimed -- no new scheduler
# infra, just a second timer alongside the existing poll loop.
_SLA_SWEEP_INTERVAL_SECONDS = 300.0

# Pass 4 (ADR-065): same reasoning -- a scheduled report becomes due purely
# by time passing, not by any mutation event to hook a trigger onto. A
# coarser interval than the SLA sweep is fine since the finest cadence
# (daily) only needs to be checked a handful of times a day, not every 5
# minutes -- but checking more often than that costs nothing and keeps a
# late schedule from drifting far past its due time.
_REPORT_SCHEDULE_SWEEP_INTERVAL_SECONDS = 900.0

# ADR-175: allocated work becomes due or overdue purely by time passing; hourly is plenty for
# reminders that are sent once per case.
_ALLOCATION_REMINDER_SWEEP_INTERVAL_SECONDS = 3600.0

# Retention of finished-job payloads and export archives (job_retention_days).
_JOB_PURGE_SWEEP_INTERVAL_SECONDS = 3600.0

# Jobs stuck "running" because their worker died (job_stale_minutes) are found this often.
_STALE_JOB_SWEEP_INTERVAL_SECONDS = 60.0

# ADR-229: AI runs stuck in the queue or left running by a dead worker; old runs purged.
_AI_EXECUTION_SWEEP_INTERVAL_SECONDS = 60.0
_AI_EXECUTION_PURGE_INTERVAL_SECONDS = 3600.0

# ADR-085: signed audit-chain checkpoints. Cadence comes from
# AUDIT_CHECKPOINT_INTERVAL_SECONDS (0 disables); a scope with no new events
# is skipped, so a short interval costs one cheap head lookup per scope.


def _run_sweep(name: str, work, describe) -> None:
    """One periodic sweep: only one worker replica runs it at a time (advisory lock), a
    failure is logged and never stops the loop."""
    try:
        with sweep_lock(name) as acquired:
            if not acquired:
                return  # another replica is running this sweep
            db = SessionLocal()
            try:
                result = work(db)
                message = describe(result)
                if message:
                    logger.info(message)
            except Exception:
                logger.exception(f"Unhandled error in {name} sweep")
                db.rollback()
            finally:
                db.close()
    except Exception:
        logger.exception(f"Could not run the {name} sweep")


def _log_checkpoints(runs) -> str | None:
    for run in runs:
        if run.status in ("refused", "error"):
            logger.error(
                "security_event=audit_checkpoint_not_written scope=%s status=%s",
                run.scope,
                run.status,
            )
    made = sum(r.status == "created" for r in runs)
    return f"Audit checkpoint run wrote {made} checkpoint(s)" if made else None


def run_sweeps_forever() -> None:
    """The periodic sweeps, on their own thread: a long export or import in the job loop
    must not delay an SLA breach, a due report or the stale-job reaper."""
    last: dict[str, float] = {}
    start = time.monotonic()
    last["checkpoints"] = start
    schedule = [
        (
            "stale-jobs",
            _STALE_JOB_SWEEP_INTERVAL_SECONDS,
            job_service.requeue_stale_jobs,
            lambda n: f"Job reaper requeued or failed {n} stale job(s)" if n else None,
        ),
        (
            "sla-breach",
            _SLA_SWEEP_INTERVAL_SECONDS,
            defect_service.sweep_sla_breaches,
            lambda n: f"SLA-breach sweep sent {n} notification(s)" if n else None,
        ),
        (
            "allocation-reminders",
            _ALLOCATION_REMINDER_SWEEP_INTERVAL_SECONDS,
            allocation_service.sweep_reminders,
            lambda n: f"Allocation reminder sweep sent {n} notification(s)" if n else None,
        ),
        (
            "job-retention",
            _JOB_PURGE_SWEEP_INTERVAL_SECONDS,
            job_service.purge_finished_jobs,
            lambda n: f"Job retention sweep purged {n} job(s)" if n else None,
        ),
        (
            "ai-executions",
            _AI_EXECUTION_SWEEP_INTERVAL_SECONDS,
            ai_executions.sweep_executions,
            lambda n: f"AI execution sweep expired or failed {n} run(s)" if n else None,
        ),
        (
            "ai-execution-retention",
            _AI_EXECUTION_PURGE_INTERVAL_SECONDS,
            ai_executions.purge_old_executions,
            lambda n: f"AI execution retention purged {n} run(s)" if n else None,
        ),
        (
            "ai-validation-documents",
            _AI_EXECUTION_PURGE_INTERVAL_SECONDS,
            ai_knowledge.purge_validation_documents,
            lambda n: f"AI validation document retention purged {n} document(s)" if n else None,
        ),
        (
            "ai-report-schedules",
            _REPORT_SCHEDULE_SWEEP_INTERVAL_SECONDS,
            ai_report_schedules.run_due,
            lambda n: f"AI report-schedule sweep started {n} report(s)" if n else None,
        ),
        (
            "report-schedules",
            _REPORT_SCHEDULE_SWEEP_INTERVAL_SECONDS,
            report_schedule_service.run_due_schedules,
            lambda n: f"Report-schedule sweep sent {n} report(s)" if n else None,
        ),
    ]
    while not _stopping.is_set():
        now = time.monotonic()
        for name, interval, work, describe in schedule:
            if now - last.get(name, 0.0) >= interval:
                last[name] = now
                _run_sweep(name, work, describe)
        checkpoint_interval = settings.audit_checkpoint_interval_seconds
        if checkpoint_interval > 0 and now - last["checkpoints"] >= checkpoint_interval:
            last["checkpoints"] = now
            _run_sweep(
                "audit-checkpoints", audit_checkpoint_service.run_checkpoints, _log_checkpoints
            )
        _stopping.wait(5.0)


def _poll_jobs(
    lane: str,
    *,
    only_types: frozenset[str] | None = None,
    exclude_types: frozenset[str] | None = None,
) -> None:
    """One job loop: claim, run, repeat; wait when the queue is empty."""
    while not _stopping.is_set():
        db = SessionLocal()
        try:
            claimed = job_service.run_once(db, only_types=only_types, exclude_types=exclude_types)
        except Exception:
            logger.exception(f"Unhandled error in the {lane} job loop")
            db.rollback()
            claimed = False
        finally:
            db.close()

        if not claimed:
            _stopping.wait(settings.worker_poll_interval_seconds)


def run_ai_lane_forever() -> None:
    """ADR-229: AI runs, one at a time, on their own thread. A model call can take minutes
    on CPU; exports and imports keep moving on the main loop meanwhile."""
    _poll_jobs("AI", only_types=job_service.AI_JOB_TYPES)


def run_forever() -> None:
    configure_logging(settings.log_level, service_name="qtesthub-worker")
    logger.info("Q-Vera background worker starting up")
    ai_executions.validate_registry()  # ADR-229: fail fast
    if threading.current_thread() is threading.main_thread():
        install_signal_handlers()
    threading.Thread(target=run_sweeps_forever, name="sweeps", daemon=True).start()
    lane = settings.ai_worker_lane_enabled
    if lane:
        threading.Thread(target=run_ai_lane_forever, name="ai-lane", daemon=True).start()
    _poll_jobs("main", exclude_types=job_service.AI_JOB_TYPES if lane else None)
    logger.info("Q-Vera background worker stopped")


if __name__ == "__main__":
    run_forever()
