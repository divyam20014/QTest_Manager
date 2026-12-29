"""Scheduled Copilot status reports (ADR-233).

A schedule names a project (optionally a release), a cadence and the people to tell. The
worker sweep starts a due report as the schedule's creator, with that person's access when
it runs (the compliance-report rule, ADR-065), and claims the run under a row lock first so
two workers never start it twice. When the report finishes, `report_delivery.deliver` tells
the recipients.

Managing schedules needs `report.schedule_manage`, the permission the compliance schedules
use.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.auth import SessionContext, _load_role_and_permissions, context_for_project
from app.core.db import set_tenant_context
from app.core.errors import NotFoundError, UnauthorizedError, ValidationAppError
from app.core.logging import logger
from app.models.ai_platform import AIReportSchedule
from app.models.identity import User
from app.models.project import Project
from app.models.tenant import Tenant
from app.models.test_asset import Release
from app.schemas.ai_approvals import (
    ReportRecipient,
    ReportScheduleIn,
    ReportScheduleOut,
    ReportScheduleUpdate,
)
from app.services import project_service
from app.services.ai import executions

CAPABILITY = "qa_status_report"
CADENCES = {"daily": timedelta(days=1), "weekly": timedelta(weeks=1)}
# A run a little early still counts as due, so a daily report does not drift later each day.
_SLACK = timedelta(minutes=30)


# --- managing ----------------------------------------------------------------------------


def _check_scope(
    db: Session, ctx: SessionContext, project_id: UUID, release_id: UUID | None
) -> None:
    project_service.get_project(db, ctx.tenant_id, ctx.role_code, ctx.user_id, project_id)
    if release_id is not None:
        found = db.execute(
            select(Release.id).where(
                Release.id == release_id,
                Release.tenant_id == ctx.tenant_id,
                Release.project_id == project_id,
            )
        ).first()
        if found is None:
            raise ValidationAppError(
                "That release is not in this project", fields={"release_id": "Not found"}
            )


def _check_recipients(db: Session, tenant_id: UUID, ids: list[UUID]) -> list[UUID]:
    unique = list(dict.fromkeys(ids))
    found = set(
        db.execute(
            select(User.id).where(
                User.id.in_(unique), User.tenant_id == tenant_id, User.is_active.is_(True)
            )
        ).scalars()
    )
    if len(found) != len(unique):
        raise ValidationAppError(
            "Every recipient must be an active user", fields={"recipient_ids": "Unknown user"}
        )
    return unique


def _out(db: Session, schedules: list[AIReportSchedule]) -> list[ReportScheduleOut]:
    if not schedules:
        return []
    user_ids = {s.created_by for s in schedules} | {u for s in schedules for u in s.recipient_ids}
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_(user_ids))).tuples().all())
    projects = dict(
        db.execute(
            select(Project.id, Project.name).where(
                Project.id.in_({s.project_id for s in schedules})
            )
        )
        .tuples()
        .all()
    )
    release_ids = {s.release_id for s in schedules if s.release_id}
    releases = (
        dict(
            db.execute(select(Release.id, Release.name).where(Release.id.in_(release_ids)))
            .tuples()
            .all()
        )
        if release_ids
        else {}
    )
    return [
        ReportScheduleOut(
            id=s.id,
            project_id=s.project_id,
            project_name=projects.get(s.project_id, "?"),
            release_id=s.release_id,
            release_name=releases.get(s.release_id) if s.release_id else None,
            name=s.name,
            cadence=s.cadence,  # type: ignore[arg-type]
            recipients=[ReportRecipient(id=u, name=names.get(u, "?")) for u in s.recipient_ids],
            enabled=s.enabled,
            created_by=s.created_by,
            created_by_name=names.get(s.created_by, "?"),
            created_at=s.created_at,
            last_run_at=s.last_run_at,
            last_execution_id=s.last_execution_id,
        )
        for s in schedules
    ]


def list_schedules(db: Session, ctx: SessionContext) -> list[ReportScheduleOut]:
    set_tenant_context(db, str(ctx.tenant_id))
    rows = list(
        db.execute(
            select(AIReportSchedule)
            .where(AIReportSchedule.tenant_id == ctx.tenant_id)
            .order_by(AIReportSchedule.created_at)
        ).scalars()
    )
    return _out(db, rows)


def _get(db: Session, ctx: SessionContext, schedule_id: UUID) -> AIReportSchedule:
    set_tenant_context(db, str(ctx.tenant_id))
    schedule = db.execute(
        select(AIReportSchedule).where(
            AIReportSchedule.tenant_id == ctx.tenant_id, AIReportSchedule.id == schedule_id
        )
    ).scalar_one_or_none()
    if schedule is None:
        raise NotFoundError("Report schedule not found")
    return schedule


def _audit(db: Session, ctx: SessionContext, action: str, schedule: AIReportSchedule) -> None:
    record_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        action=action,
        entity_type="ai_report_schedule",
        entity_id=schedule.id,
        metadata={
            "project_id": str(schedule.project_id),
            "cadence": schedule.cadence,
            "recipients": len(schedule.recipient_ids),
            "enabled": schedule.enabled,
        },
    )


def create_schedule(db: Session, ctx: SessionContext, body: ReportScheduleIn) -> ReportScheduleOut:
    set_tenant_context(db, str(ctx.tenant_id))
    _check_scope(db, ctx, body.project_id, body.release_id)
    schedule = AIReportSchedule(
        tenant_id=ctx.tenant_id,
        project_id=body.project_id,
        release_id=body.release_id,
        name=body.name.strip(),
        cadence=body.cadence,
        recipient_ids=_check_recipients(db, ctx.tenant_id, body.recipient_ids),
        enabled=body.enabled,
        created_by=ctx.user_id,
    )
    db.add(schedule)
    db.flush()
    _audit(db, ctx, "ai.report_schedule.created", schedule)
    db.commit()
    set_tenant_context(db, str(ctx.tenant_id))
    return _out(db, [schedule])[0]


def update_schedule(
    db: Session, ctx: SessionContext, schedule_id: UUID, body: ReportScheduleUpdate
) -> ReportScheduleOut:
    schedule = _get(db, ctx, schedule_id)
    changes = body.model_dump(exclude_unset=True)
    if "release_id" in changes:
        _check_scope(db, ctx, schedule.project_id, body.release_id)
        schedule.release_id = body.release_id
    if body.name is not None:
        schedule.name = body.name.strip()
    if body.cadence is not None:
        schedule.cadence = body.cadence
    if body.recipient_ids is not None:
        schedule.recipient_ids = _check_recipients(db, ctx.tenant_id, body.recipient_ids)
    if body.enabled is not None:
        schedule.enabled = body.enabled
    _audit(db, ctx, "ai.report_schedule.updated", schedule)
    db.commit()
    set_tenant_context(db, str(ctx.tenant_id))
    return _out(db, [schedule])[0]


def delete_schedule(db: Session, ctx: SessionContext, schedule_id: UUID) -> None:
    schedule = _get(db, ctx, schedule_id)
    _audit(db, ctx, "ai.report_schedule.deleted", schedule)
    db.delete(schedule)
    db.commit()
    set_tenant_context(db, str(ctx.tenant_id))


# --- running -----------------------------------------------------------------------------


def _creator_context(db: Session, schedule: AIReportSchedule) -> SessionContext:
    role_code, display_role, permissions = _load_role_and_permissions(
        db, schedule.tenant_id, schedule.created_by
    )
    base = SessionContext(
        session_id=schedule.id,
        tenant_id=schedule.tenant_id,
        user_id=schedule.created_by,
        role_code=role_code,
        display_role=display_role,
        permissions=permissions,
    )
    return context_for_project(db, base, schedule.project_id)


def _is_due(schedule: AIReportSchedule, now: datetime) -> bool:
    if not schedule.enabled:
        return False
    if schedule.last_run_at is None:
        return True
    return now - schedule.last_run_at >= CADENCES[schedule.cadence] - _SLACK


def run_due(db: Session) -> int:
    """Called by the worker's sweep. Returns the number of reports started."""
    started = 0
    now = datetime.now(UTC)
    tenant_ids = db.execute(select(Tenant.id).where(Tenant.status == "approved")).scalars().all()
    for tenant_id in tenant_ids:
        set_tenant_context(db, str(tenant_id))
        if not db.execute(select(Tenant.ai_enabled).where(Tenant.id == tenant_id)).scalar():
            continue
        due = [
            s.id
            for s in db.execute(
                select(AIReportSchedule).where(
                    AIReportSchedule.tenant_id == tenant_id, AIReportSchedule.enabled.is_(True)
                )
            ).scalars()
            if _is_due(s, now)
        ]
        for schedule_id in due:
            set_tenant_context(db, str(tenant_id))
            claimed = db.execute(
                select(AIReportSchedule)
                .where(AIReportSchedule.id == schedule_id)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if claimed is None or not _is_due(claimed, now):
                db.rollback()
                continue
            previous = claimed.last_run_at
            claimed.last_run_at = now
            db.commit()
            try:
                set_tenant_context(db, str(tenant_id))
                schedule = db.execute(
                    select(AIReportSchedule).where(AIReportSchedule.id == schedule_id)
                ).scalar_one()
                ctx = _creator_context(db, schedule)
                data: dict[str, Any] = {
                    "schedule_id": str(schedule.id),
                    "run_at": now.isoformat(),
                }
                if schedule.release_id:
                    data["release_id"] = str(schedule.release_id)
                execution = executions.start_execution(
                    db, ctx, CAPABILITY, schedule.project_id, data
                )
                set_tenant_context(db, str(tenant_id))
                schedule = db.execute(
                    select(AIReportSchedule).where(AIReportSchedule.id == schedule_id)
                ).scalar_one()
                schedule.last_execution_id = execution.id
                db.commit()
                started += 1
            except UnauthorizedError:
                # The creator is no longer active: skip this run (the claim stands, so it is
                # not retried every sweep). Recreate the schedule under someone else.
                logger.warning("ai report schedule creator inactive schedule_id=%s", schedule_id)
                db.rollback()
            except Exception:  # noqa: BLE001 -- one bad schedule must not stop the sweep
                logger.exception("ai report schedule failed schedule_id=%s", schedule_id)
                db.rollback()
                set_tenant_context(db, str(tenant_id))
                db.execute(
                    update(AIReportSchedule)
                    .where(AIReportSchedule.id == schedule_id)
                    .values(last_run_at=previous)
                )
                db.commit()
    return started
