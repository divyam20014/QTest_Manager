"""ADR-158: allocations, work logs and the workload view.

Time entries are private: a person sees their own, the Managers assigned to the project and
Admins see the project's, and everyone else who can see a task sees only its total.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.db import set_tenant_context
from app.core.errors import NotFoundError, ValidationAppError
from app.models.identity import User
from app.models.project import Project
from app.models.resource import ResourceAllocation, WorkLog
from app.models.task import Task
from app.models.tenant import Tenant
from app.schemas.resource import (
    AllocationOut,
    OverAllocation,
    TaskTimeOut,
    WorkloadCell,
    WorkloadOut,
    WorkloadRow,
    WorkLogOut,
)
from app.services import lookups, task_service
from app.services.project_service import is_assigned

_ZERO = Decimal("0.00")
MAX_WEEKS = 26


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _weeks(start: date, end: date) -> list[date]:
    first = week_start(start)
    return [first + timedelta(weeks=n) for n in range(((week_start(end) - first).days // 7) + 1)]


def capacity(db: Session, tenant_id: UUID) -> Decimal:
    return Decimal(
        db.execute(select(Tenant.weekly_capacity_hours).where(Tenant.id == tenant_id)).scalar_one()
    ).quantize(_ZERO)


def _project(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, project_id: UUID
) -> Project:
    task_service.check_project_access(db, tenant_id, role_code, user_id, project_id)
    return db.execute(select(Project).where(Project.id == project_id)).scalar_one()


def sees_everyone(db: Session, project: Project, role_code: str, user_id: UUID) -> bool:
    """Admins, and the Managers assigned to this project."""
    return role_code == "admin" or (role_code == "manager" and is_assigned(db, project, user_id))


# --- allocations ----------------------------------------------------------------------------


def _warnings(
    db: Session, tenant_id: UUID, user_id: UUID, start: date, end: date
) -> list[OverAllocation]:
    limit = capacity(db, tenant_id)
    rows = db.execute(
        select(
            ResourceAllocation.hours_per_week,
            ResourceAllocation.start_date,
            ResourceAllocation.end_date,
        ).where(
            ResourceAllocation.tenant_id == tenant_id,
            ResourceAllocation.user_id == user_id,
            ResourceAllocation.start_date <= end,
            ResourceAllocation.end_date >= start,
        )
    ).all()
    result: list[OverAllocation] = []
    for monday in _weeks(start, end)[: MAX_WEEKS * 2]:
        sunday = monday + timedelta(days=6)
        total = sum((Decimal(h) for h, s, e in rows if s <= sunday and e >= monday), _ZERO)
        if total > limit:
            result.append(
                OverAllocation(
                    week_start=monday, allocated_hours=total.quantize(_ZERO), capacity_hours=limit
                )
            )
    return result


def _allocation_out(db: Session, row: ResourceAllocation, *, warn: bool = False) -> AllocationOut:
    name = db.execute(select(User.name).where(User.id == row.user_id)).scalar_one_or_none()
    return AllocationOut(
        id=row.id,
        project_id=row.project_id,
        user_id=row.user_id,
        user_name=name,
        hours_per_week=Decimal(row.hours_per_week).quantize(_ZERO),
        start_date=row.start_date,
        end_date=row.end_date,
        warnings=_warnings(db, row.tenant_id, row.user_id, row.start_date, row.end_date)
        if warn
        else [],
    )


def list_allocations(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, project_id: UUID
) -> list[AllocationOut]:
    project = _project(db, tenant_id, role_code, user_id, project_id)
    query = select(ResourceAllocation).where(ResourceAllocation.project_id == project_id)
    if not sees_everyone(db, project, role_code, user_id):
        query = query.where(ResourceAllocation.user_id == user_id)
    rows = db.execute(
        query.order_by(ResourceAllocation.start_date, ResourceAllocation.id)
    ).scalars()
    return [_allocation_out(db, r) for r in rows]


def _check_person(db: Session, project: Project, person_id: UUID) -> None:
    person = db.execute(select(User).where(User.id == person_id)).scalar_one_or_none()
    problem = None
    if person is None or person.tenant_id != project.tenant_id or not person.is_active:
        problem = "user_id must be an active user in this tenant"
    elif not is_assigned(db, project, person_id):
        problem = "user_id must be a member of this project"
    if problem:
        raise ValidationAppError(problem, fields={"user_id": problem})


def create_allocation(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    project_id: UUID,
    *,
    person_id: UUID,
    hours: Decimal,
    start: date,
    end: date,
) -> AllocationOut:
    project = _project(db, tenant_id, role_code, actor_user_id, project_id)
    _check_person(db, project, person_id)
    row = ResourceAllocation(
        tenant_id=tenant_id,
        project_id=project_id,
        user_id=person_id,
        hours_per_week=hours,
        start_date=start,
        end_date=end,
        created_by=actor_user_id,
    )
    db.add(row)
    db.flush()
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="allocation.created",
        entity_type="allocation",
        entity_id=row.id,
        metadata={"project_id": str(project_id), "user_id": str(person_id), "hours": str(hours)},
    )
    db.commit()
    set_tenant_context(db, str(tenant_id))
    return _allocation_out(db, row, warn=True)


def _allocation_or_404(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, allocation_id: UUID
) -> ResourceAllocation:
    row = db.execute(
        select(ResourceAllocation).where(
            ResourceAllocation.tenant_id == tenant_id, ResourceAllocation.id == allocation_id
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Allocation not found")
    task_service.check_project_access(db, tenant_id, role_code, user_id, row.project_id)
    return row


def update_allocation(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    allocation_id: UUID,
    changes: dict,
) -> AllocationOut:
    row = _allocation_or_404(db, tenant_id, role_code, actor_user_id, allocation_id)
    for key in ("hours_per_week", "start_date", "end_date"):
        if changes.get(key) is not None:
            setattr(row, key, changes[key])
    if row.end_date < row.start_date:
        raise ValidationAppError(
            "end_date cannot be before start_date",
            fields={"end_date": "end_date cannot be before start_date"},
        )
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="allocation.updated",
        entity_type="allocation",
        entity_id=row.id,
        metadata={"fields": sorted(k for k, v in changes.items() if v is not None)},
    )
    db.commit()
    set_tenant_context(db, str(tenant_id))
    return _allocation_out(db, row, warn=True)


def delete_allocation(
    db: Session, tenant_id: UUID, role_code: str, actor_user_id: UUID, allocation_id: UUID
) -> None:
    row = _allocation_or_404(db, tenant_id, role_code, actor_user_id, allocation_id)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="allocation.deleted",
        entity_type="allocation",
        entity_id=row.id,
        metadata={"project_id": str(row.project_id), "user_id": str(row.user_id)},
    )
    db.delete(row)
    db.commit()


# --- work logs ------------------------------------------------------------------------------


def _log_outs(db: Session, rows: list[WorkLog]) -> list[WorkLogOut]:
    users = lookups.value_map(db, User.id, User.name, (r.user_id for r in rows))
    tasks = {
        t_id: (display, title)
        for t_id, display, title in db.execute(
            select(Task.id, Task.display_id, Task.title).where(
                Task.id.in_({r.task_id for r in rows})
            )
        )
    }
    return [
        WorkLogOut(
            id=r.id,
            project_id=r.project_id,
            task_id=r.task_id,
            task_display_id=tasks.get(r.task_id, (None, None))[0],
            task_title=tasks.get(r.task_id, (None, None))[1],
            user_id=r.user_id,
            user_name=users.get(r.user_id),
            work_date=r.work_date,
            hours=Decimal(r.hours).quantize(_ZERO),
            note=r.note,
            created_at=r.created_at,
        )
        for r in rows
    ]


def _check_day(
    db: Session, tenant_id: UUID, person_id: UUID, day: date, hours: Decimal, *, own: UUID | None
) -> None:
    today = datetime.now(UTC).date()
    if day > today + timedelta(days=1):
        raise ValidationAppError(
            "Time cannot be logged for a future day",
            fields={"work_date": "Time cannot be logged for a future day"},
        )
    query = select(func.coalesce(func.sum(WorkLog.hours), 0)).where(
        WorkLog.tenant_id == tenant_id, WorkLog.user_id == person_id, WorkLog.work_date == day
    )
    if own is not None:
        query = query.where(WorkLog.id != own)
    if Decimal(db.execute(query).scalar_one()) + hours > 24:
        raise ValidationAppError(
            "That would be more than 24 hours on one day",
            fields={"hours": "That would be more than 24 hours on one day"},
        )


def add_work_log(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    task_id: UUID,
    *,
    day: date,
    hours: Decimal,
    note: str | None,
) -> WorkLogOut:
    task = task_service.get_task(db, tenant_id, role_code, actor_user_id, task_id)
    _check_day(db, tenant_id, actor_user_id, day, hours, own=None)
    row = WorkLog(
        tenant_id=tenant_id,
        project_id=task.project_id,
        task_id=task.id,
        user_id=actor_user_id,
        work_date=day,
        hours=hours,
        note=(note or "").strip() or None,
    )
    db.add(row)
    db.flush()
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="worklog.created",
        entity_type="task",
        entity_id=task.id,
        metadata={"hours": str(hours), "work_date": day.isoformat()},
    )
    db.commit()
    set_tenant_context(db, str(tenant_id))
    return _log_outs(db, [row])[0]


def _own_log(db: Session, tenant_id: UUID, role_code: str, user_id: UUID, log_id: UUID) -> WorkLog:
    row = db.execute(
        select(WorkLog).where(WorkLog.tenant_id == tenant_id, WorkLog.id == log_id)
    ).scalar_one_or_none()
    # Someone else's entry is not even acknowledged.
    if row is None or row.user_id != user_id:
        raise NotFoundError("Time entry not found")
    task_service.check_project_access(db, tenant_id, role_code, user_id, row.project_id)
    return row


def update_work_log(
    db: Session, tenant_id: UUID, role_code: str, actor_user_id: UUID, log_id: UUID, changes: dict
) -> WorkLogOut:
    row = _own_log(db, tenant_id, role_code, actor_user_id, log_id)
    day = changes.get("work_date") or row.work_date
    hours: Decimal = changes["hours"] if changes.get("hours") is not None else Decimal(row.hours)
    _check_day(db, tenant_id, actor_user_id, day, hours, own=row.id)
    row.work_date, row.hours = day, hours
    if "note" in changes:
        row.note = (changes["note"] or "").strip() or None
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="worklog.updated",
        entity_type="task",
        entity_id=row.task_id,
        metadata={"hours": str(hours), "work_date": day.isoformat()},
    )
    db.commit()
    set_tenant_context(db, str(tenant_id))
    return _log_outs(db, [row])[0]


def delete_work_log(
    db: Session, tenant_id: UUID, role_code: str, actor_user_id: UUID, log_id: UUID
) -> None:
    row = _own_log(db, tenant_id, role_code, actor_user_id, log_id)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="worklog.deleted",
        entity_type="task",
        entity_id=row.task_id,
        metadata={"hours": str(row.hours)},
    )
    db.delete(row)
    db.commit()


def task_time(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, task_id: UUID
) -> TaskTimeOut:
    task = task_service.get_task(db, tenant_id, role_code, user_id, task_id)
    project = db.execute(select(Project).where(Project.id == task.project_id)).scalar_one()
    everyone = sees_everyone(db, project, role_code, user_id)
    query = select(WorkLog).where(WorkLog.task_id == task.id)
    total = Decimal(
        db.execute(
            select(func.coalesce(func.sum(WorkLog.hours), 0)).where(WorkLog.task_id == task.id)
        ).scalar_one()
    ).quantize(_ZERO)
    if not everyone:
        query = query.where(WorkLog.user_id == user_id)
    rows = list(
        db.execute(query.order_by(WorkLog.work_date.desc(), WorkLog.created_at.desc())).scalars()
    )
    return TaskTimeOut(
        task_id=task.id,
        total_hours=total,
        estimate_hours=task.estimate_hours,
        entries=_log_outs(db, rows) if rows else [],
        entries_hidden=not everyone,
    )


def list_work_logs(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    project_id: UUID,
    *,
    person_id: UUID | None,
    start: date | None,
    end: date | None,
    limit: int,
    offset: int,
) -> tuple[list[WorkLogOut], int]:
    project = _project(db, tenant_id, role_code, user_id, project_id)
    query = select(WorkLog).where(WorkLog.project_id == project_id)
    if not sees_everyone(db, project, role_code, user_id):
        query = query.where(WorkLog.user_id == user_id)
    elif person_id is not None:
        query = query.where(WorkLog.user_id == person_id)
    if start:
        query = query.where(WorkLog.work_date >= start)
    if end:
        query = query.where(WorkLog.work_date <= end)
    total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    rows = list(
        db.execute(
            query.order_by(WorkLog.work_date.desc(), WorkLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).scalars()
    )
    return (_log_outs(db, rows) if rows else []), total


# --- workload -------------------------------------------------------------------------------


def workload(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    project_id: UUID,
    *,
    start: date,
    weeks: int,
) -> WorkloadOut:
    if not 1 <= weeks <= MAX_WEEKS:
        raise ValidationAppError(
            f"weeks must be from 1 to {MAX_WEEKS}", fields={"weeks": f"1 to {MAX_WEEKS}"}
        )
    project = _project(db, tenant_id, role_code, user_id, project_id)
    everyone = sees_everyone(db, project, role_code, user_id)
    first = week_start(start)
    mondays = [first + timedelta(weeks=n) for n in range(weeks)]
    last = mondays[-1] + timedelta(days=6)

    allocations = db.execute(
        select(ResourceAllocation).where(
            ResourceAllocation.project_id == project_id,
            ResourceAllocation.start_date <= last,
            ResourceAllocation.end_date >= first,
        )
    ).scalars()
    logs = db.execute(
        select(WorkLog.user_id, WorkLog.work_date, WorkLog.hours).where(
            WorkLog.project_id == project_id, WorkLog.work_date >= first, WorkLog.work_date <= last
        )
    ).all()
    cells: dict[UUID, dict[date, list[Decimal]]] = {}
    for a in allocations:
        for monday in mondays:
            if a.start_date <= monday + timedelta(days=6) and a.end_date >= monday:
                cells.setdefault(a.user_id, {}).setdefault(monday, [_ZERO, _ZERO])[0] += Decimal(
                    a.hours_per_week
                )
    for person, day, hours in logs:
        cells.setdefault(person, {}).setdefault(week_start(day), [_ZERO, _ZERO])[1] += Decimal(
            hours
        )
    if not everyone:
        cells = {k: v for k, v in cells.items() if k == user_id}
    names = lookups.value_map(db, User.id, User.name, cells.keys())
    limit = capacity(db, tenant_id)
    rows = [
        WorkloadRow(
            user_id=person,
            user_name=names.get(person),
            capacity_hours=limit,
            weeks=[
                WorkloadCell(
                    week_start=monday,
                    allocated_hours=by_week.get(monday, [_ZERO, _ZERO])[0].quantize(_ZERO),
                    logged_hours=by_week.get(monday, [_ZERO, _ZERO])[1].quantize(_ZERO),
                )
                for monday in mondays
            ],
        )
        for person, by_week in sorted(cells.items(), key=lambda kv: names.get(kv[0]) or "")
    ]
    return WorkloadOut(project_id=project_id, week_starts=mondays, rows=rows, own_only=not everyone)

