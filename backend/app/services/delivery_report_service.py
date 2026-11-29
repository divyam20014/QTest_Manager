"""ADR-159: the sprint, release and fix-and-retest reports.

Every figure comes from records that already exist (sprint history, task completion dates, the
release scope, the audit log of defect statuses); nothing new is stored.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from statistics import median
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import set_tenant_context
from app.core.field_standards import OPEN_DEFECT_STATUSES
from app.models.audit import AuditLog
from app.models.defect import Defect
from app.models.planning import Sprint, SprintTaskHistory
from app.models.task import Task, TaskStatus
from app.models.test_asset import Release
from app.services import release_service, sprint_service, task_service

_ZERO = Decimal("0.00")
MAX_SPRINTS = 12


def _hours(value: Decimal | None) -> str:
    return str((value or _ZERO).quantize(_ZERO))


def _sprint_summary(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, sprint: Sprint
) -> dict[str, Any]:
    detail = sprint_service.get_sprint(db, tenant_id, role_code, user_id, sprint.id)
    totals = detail.totals
    return {
        "sprint_id": str(sprint.id),
        "name": sprint.name,
        "state": sprint.state,
        "start_date": sprint.start_date.isoformat(),
        "end_date": sprint.end_date.isoformat(),
        "planned": {"count": totals.planned.count, "hours": str(totals.planned.hours)},
        "added": {"count": totals.added.count, "hours": str(totals.added.hours)},
        "removed": {"count": totals.removed.count, "hours": str(totals.removed.hours)},
        "done": {"count": totals.completed.count, "hours": str(totals.completed.hours)},
        "not_done": {"count": totals.unfinished.count, "hours": str(totals.unfinished.hours)},
    }


def done_by_day(db: Session, sprint: Sprint) -> list[dict[str, Any]]:
    """Hours and tasks finished on each day of the sprint. Approximate: it uses each task's
    completion date, so a task reopened since then is not counted on its old day."""
    if sprint.state == "planned":
        return []
    rows = db.execute(
        select(Task.completed_at, SprintTaskHistory.estimate_at_end, Task.estimate_hours)
        .join(SprintTaskHistory, SprintTaskHistory.task_id == Task.id)
        .join(TaskStatus, TaskStatus.id == Task.status_id)
        .where(
            SprintTaskHistory.sprint_id == sprint.id,
            SprintTaskHistory.removed_at.is_(None),
            Task.completed_at.is_not(None),
            TaskStatus.category == "done",
        )
        .execution_options(include_deleted=True)
    ).all()
    days: dict[date, list[Decimal | int]] = {}
    for completed_at, at_end, estimate in rows:
        day = completed_at.astimezone(UTC).date()
        if not sprint.start_date <= day <= sprint.end_date:
            continue
        entry = days.setdefault(day, [_ZERO, 0])
        entry[0] = Decimal(entry[0]) + Decimal(at_end if at_end is not None else (estimate or 0))
        entry[1] = int(entry[1]) + 1
    return [
        {"date": d.isoformat(), "hours": _hours(Decimal(v[0])), "count": v[1]}
        for d, v in sorted(days.items())
    ]


def sprint_report(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, sprint_id: UUID
) -> dict[str, Any]:
    sprint = sprint_service._get_or_404(db, tenant_id, role_code, user_id, sprint_id)
    return {
        **_sprint_summary(db, tenant_id, role_code, user_id, sprint),
        "done_by_day": done_by_day(db, sprint),
    }


def sprint_velocity(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, project_id: UUID, count: int
) -> dict[str, Any]:
    """The active sprint, and the last `count` closed ones, oldest first, for a velocity chart."""
    task_service.check_project_access(db, tenant_id, role_code, user_id, project_id)
    count = min(max(count, 1), MAX_SPRINTS)
    active = db.execute(
        select(Sprint).where(Sprint.project_id == project_id, Sprint.state == "active")
    ).scalar_one_or_none()
    closed = list(
        db.execute(
            select(Sprint)
            .where(Sprint.project_id == project_id, Sprint.state == "closed")
            .order_by(Sprint.closed_at.desc())
            .limit(count)
        ).scalars()
    )[::-1]
    summaries = [_sprint_summary(db, tenant_id, role_code, user_id, s) for s in closed]
    average = (
        sum((Decimal(s["done"]["hours"]) for s in summaries), _ZERO) / len(summaries)
        if summaries
        else None
    )
    return {
        "project_id": str(project_id),
        "active": sprint_report(db, tenant_id, role_code, user_id, active.id) if active else None,
        "closed": summaries,
        "average_done_hours": _hours(average) if average is not None else None,
    }


def release_focus(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    project_id: UUID,
    *,
    can_sign_off: bool,
) -> dict[str, Any]:
    """The nearest release that has not shipped, with its readiness (the Phase 6 figures)."""
    task_service.check_project_access(db, tenant_id, role_code, user_id, project_id)
    release = db.execute(
        select(Release)
        .where(
            Release.project_id == project_id,
            Release.status.is_distinct_from("Released"),
            Release.status.is_distinct_from("Cancelled"),
        )
        .order_by(Release.release_date.asc().nulls_last(), Release.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if release is None:
        return {"project_id": str(project_id), "release": None}
    out = release_service.readiness(
        db, tenant_id, role_code, user_id, release.id, can_sign_off=can_sign_off
    )
    return {
        "project_id": str(project_id),
        "release": {
            "id": str(release.id),
            "name": release.name,
            "release_date": release.release_date.isoformat() if release.release_date else None,
            "readiness": out.model_dump(mode="json"),
        },
    }


def fix_loop(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, project_id: UUID
) -> dict[str, Any]:
    """How defect fixes are verified: time from Fixed to Verified or Closed, the share of fixed
    defects that were reopened, and the defects waiting to be retested."""
    task_service.check_project_access(db, tenant_id, role_code, user_id, project_id)
    set_tenant_context(db, str(tenant_id))
    defects = {
        d.id: d for d in db.execute(select(Defect).where(Defect.project_id == project_id)).scalars()
    }
    moves: dict[UUID, list[tuple[str, datetime]]] = {}
    if defects:
        for entity_id, to, at in db.execute(
            select(
                AuditLog.entity_id, AuditLog.event_metadata["to"].as_string(), AuditLog.created_at
            )
            .where(
                AuditLog.tenant_id == tenant_id,
                AuditLog.entity_type == "defect",
                AuditLog.entity_id.in_(list(defects)),
                AuditLog.action.in_(("defect.status_changed", "defect.reopened")),
            )
            .order_by(AuditLog.created_at)
        ):
            if to:
                moves.setdefault(entity_id, []).append((to, at))
    days: list[float] = []
    ever_fixed = 0
    waiting_since: dict[UUID, datetime] = {}
    for defect_id, steps in moves.items():
        fixed_at: datetime | None = None
        was_fixed = False
        for to, at in steps:
            if to == "Fixed":
                fixed_at, was_fixed = at, True
            elif to in ("Verified", "Closed") and fixed_at is not None:
                days.append((at - fixed_at).total_seconds() / 86400)
                fixed_at = None
            elif to == "Reopened":
                fixed_at = None
            if to in ("Fixed", "Retest"):
                waiting_since[defect_id] = at
        ever_fixed += 1 if was_fixed else 0
    reopened = sum(
        1
        for defect_id, steps in moves.items()
        if defects[defect_id].reopened_count > 0 and any(to == "Fixed" for to, _ in steps)
    )
    now = datetime.now(UTC)
    waiting: list[tuple[float, Defect]] = sorted(
        (
            ((now - waiting_since.get(d.id, d.created_at)).total_seconds() / 86400, d)
            for d in defects.values()
            if d.status in ("Fixed", "Retest")
        ),
        key=lambda pair: -pair[0],
    )
    queue = [
        {
            "id": str(d.id),
            "display_id": d.display_id,
            "title": d.title,
            "status": d.status,
            "days_waiting": round(days_waiting, 1),
        }
        for days_waiting, d in waiting
    ]
    return {
        "project_id": str(project_id),
        "verified_fixes": len(days),
        "average_days": round(sum(days) / len(days), 1) if days else None,
        "median_days": round(median(days), 1) if days else None,
        "fixed_defects": ever_fixed,
        "reopened_defects": reopened,
        "reopen_rate": round(100 * reopened / ever_fixed, 1) if ever_fixed else None,
        "open_defects": sum(1 for d in defects.values() if d.status in OPEN_DEFECT_STATUSES),
        "queue_total": len(queue),
        "queue": queue[:20],
    }
