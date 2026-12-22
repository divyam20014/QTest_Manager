"""ADR-157: what is in a release, how ready it is, its checklist and its sign-offs.

One definition of "in the release" (`scope_ids`) is used by every number, every list behind a
number, the sign-off snapshot and the "changed since sign-off" check.
"""

import hashlib
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, null, or_, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.db import set_tenant_context
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.field_standards import (
    AWAITING_VERIFICATION_STATUSES,
    OPEN_DEFECT_STATUSES,
    PARKED_DEFECT_STATUSES,
)
from app.models.defect import Defect
from app.models.execution import TestRun, TestRunCase
from app.models.identity import User
from app.models.project import Project
from app.models.release_mgmt import ReleaseApproval, ReleaseChecklistItem
from app.models.requirement import Requirement, RequirementTestCaseLink
from app.models.task import Task, TaskStatus
from app.models.test_asset import Release
from app.models.test_case import TestCase
from app.models.test_plan import TestPlan, TestPlanRun
from app.schemas.release_mgmt import (
    CaseResults,
    ChecklistItemOut,
    DefectFigures,
    ReadinessFigures,
    ReleaseReadinessOut,
    ScopeCounts,
    ScopeItemOut,
    ScopeKind,
    ScopeListOut,
    SignOffOut,
)
from app.services import lookups, notification_service, task_service

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_KINDS: tuple[ScopeKind, ...] = ("tasks", "requirements", "runs", "plans", "defects", "cases")


def get_release_or_404(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, release_id: UUID
) -> Release:
    release = db.execute(
        select(Release).where(Release.tenant_id == tenant_id, Release.id == release_id)
    ).scalar_one_or_none()
    if release is None:
        raise NotFoundError("Release not found")
    task_service.check_project_access(db, tenant_id, role_code, user_id, release.project_id)
    return release


# --- scope --------------------------------------------------------------------------------


def scope_ids(db: Session, release: Release) -> dict[ScopeKind, list[UUID]]:
    """The records that are in the release: tasks, the requirements of those tasks, runs of the
    release or of its plans, the plans, defects that target it, were fixed in it, or were found
    in one of its runs or against one of its tasks, and the test cases of those runs. Retired
    requirements are not in scope."""
    project = release.project_id
    tasks = list(
        db.execute(select(Task.id).where(Task.project_id == project, Task.release_id == release.id))
        .scalars()
        .all()
    )
    requirements = (
        list(
            db.execute(
                select(Requirement.id).where(
                    Requirement.task_id.in_(tasks), Requirement.status != "retired"
                )
            )
            .scalars()
            .all()
        )
        if tasks
        else []
    )
    plans = list(
        db.execute(
            select(TestPlan.id).where(
                TestPlan.project_id == project, TestPlan.release_id == release.id
            )
        )
        .scalars()
        .all()
    )
    in_plans = select(TestPlanRun.test_run_id).where(TestPlanRun.test_plan_id.in_(plans))
    runs = list(
        db.execute(
            select(TestRun.id).where(
                TestRun.project_id == project,
                or_(TestRun.release_id == release.id, TestRun.id.in_(in_plans)),
            )
        )
        .scalars()
        .all()
    )
    defects = list(
        db.execute(
            select(Defect.id).where(
                Defect.project_id == project,
                or_(
                    Defect.target_release_id == release.id,
                    Defect.fixed_in_release_id == release.id,
                    Defect.test_run_id.in_(runs),
                    Defect.task_id.in_(tasks),
                ),
            )
        )
        .scalars()
        .all()
    )
    cases = (
        list(
            db.execute(
                select(func.distinct(TestRunCase.test_case_id))
                .join(TestCase, TestCase.id == TestRunCase.test_case_id)
                .where(TestRunCase.test_run_id.in_(runs))
            )
            .scalars()
            .all()
        )
        if runs
        else []
    )
    return {
        "tasks": tasks,
        "requirements": requirements,
        "runs": runs,
        "plans": plans,
        "defects": defects,
        "cases": cases,
    }


def scope_hash(ids: dict[ScopeKind, list[UUID]]) -> str:
    digest = hashlib.sha256()
    for kind in _KINDS:
        digest.update(kind.encode())
        for item in sorted(str(i) for i in ids[kind]):
            digest.update(item.encode())
    return digest.hexdigest()


def _case_results(db: Session, run_ids: list[UUID]) -> CaseResults:
    if not run_ids:
        return CaseResults(passed=0, failed=0, blocked=0, not_run=0, not_applicable=0)
    rows = db.execute(
        select(
            TestRunCase.test_case_id,
            TestRunCase.status,
            TestRun.created_at,
            TestRunCase.started_at,
            TestRunCase.completed_at,
            TestRunCase.id,
        )
        .join(TestRun, TestRun.id == TestRunCase.test_run_id)
        .join(TestCase, TestCase.id == TestRunCase.test_case_id)
        .where(TestRunCase.test_run_id.in_(run_ids))
    ).all()
    latest: dict[UUID, str] = {}
    for case_id, status, *_ in sorted(
        rows, key=lambda r: (r[2], r[3] or _EPOCH, r[4] or _EPOCH, r[5])
    ):
        latest[case_id] = status
    counts = {"passed": 0, "failed": 0, "blocked": 0, "not_run": 0, "not_applicable": 0}
    for status in latest.values():
        key = {
            "passed": "passed",
            "failed": "failed",
            "blocked": "blocked",
            "ignored": "not_applicable",
        }
        counts[key.get(status, "not_run")] += 1
    return CaseResults(**counts)


def figures(db: Session, release: Release, ids: dict[ScopeKind, list[UUID]]) -> ReadinessFigures:
    tasks_done = (
        db.execute(
            select(func.count(Task.id))
            .join(TaskStatus, TaskStatus.id == Task.status_id)
            .where(Task.id.in_(ids["tasks"]), TaskStatus.category == "done")
        ).scalar_one()
        if ids["tasks"]
        else 0
    )
    covered = (
        db.execute(
            select(func.count(func.distinct(RequirementTestCaseLink.requirement_id)))
            .join(TestCase, TestCase.id == RequirementTestCaseLink.test_case_id)
            .where(
                RequirementTestCaseLink.requirement_id.in_(ids["requirements"]),
                # Only an approved test case counts as cover (audit F19).
                TestCase.status == "approved",
            )
        ).scalar_one()
        if ids["requirements"]
        else 0
    )
    open_by_severity: dict[str, int] = {}
    awaiting_verification = deferred = 0
    if ids["defects"]:
        by_status = {
            status: n
            for status, n in db.execute(
                select(Defect.status, func.count(Defect.id))
                .where(Defect.id.in_(ids["defects"]))
                .group_by(Defect.status)
            )
        }
        # Fixed and Verified wait for a retest; Retest is already counted as open.
        awaiting_verification = sum(
            n
            for s, n in by_status.items()
            if s in AWAITING_VERIFICATION_STATUSES and s not in OPEN_DEFECT_STATUSES
        )
        deferred = sum(n for s, n in by_status.items() if s in PARKED_DEFECT_STATUSES)
        open_by_severity = {
            severity: count
            for severity, count in db.execute(
                select(Defect.severity, func.count(Defect.id))
                .where(Defect.id.in_(ids["defects"]), Defect.status.in_(OPEN_DEFECT_STATUSES))
                .group_by(Defect.severity)
            )
        }
    return ReadinessFigures(
        scope=ScopeCounts(
            tasks=len(ids["tasks"]),
            requirements=len(ids["requirements"]),
            runs=len(ids["runs"]),
            plans=len(ids["plans"]),
            defects=len(ids["defects"]),
            cases=len(ids["cases"]),
        ),
        tasks_done=tasks_done,
        requirements_covered=covered,
        cases=_case_results(db, ids["runs"]),
        defects=DefectFigures(
            open_by_severity=open_by_severity,
            open_total=sum(open_by_severity.values()),
            open_critical=open_by_severity.get("Critical", 0),
            awaiting_verification=awaiting_verification,
            deferred=deferred,
        ),
    )


def scope_list(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    release_id: UUID,
    kind: ScopeKind,
    *,
    limit: int,
    offset: int,
) -> ScopeListOut:
    """The records behind one number, in the same scope the number was counted in."""
    release = get_release_or_404(db, tenant_id, role_code, user_id, release_id)
    ids = scope_ids(db, release)[kind]
    page = ids[offset : offset + limit] if ids else []
    items: list[ScopeItemOut] = []
    if page:
        if kind == "tasks":
            rows = db.execute(
                select(Task.id, Task.display_id, Task.title, TaskStatus.label)
                .join(TaskStatus, TaskStatus.id == Task.status_id)
                .where(Task.id.in_(page))
                .order_by(Task.display_seq)
            )
        elif kind == "requirements":
            rows = db.execute(
                select(
                    Requirement.id, Requirement.display_id, Requirement.title, Requirement.status
                )
                .where(Requirement.id.in_(page))
                .order_by(Requirement.display_seq)
            )
        elif kind == "runs":
            rows = db.execute(
                select(TestRun.id, null(), TestRun.name, TestRun.run_type)
                .where(TestRun.id.in_(page))
                .order_by(TestRun.created_at)
            )
        elif kind == "plans":
            rows = db.execute(
                select(TestPlan.id, null(), TestPlan.name, TestPlan.status)
                .where(TestPlan.id.in_(page))
                .order_by(TestPlan.name)
            )
        elif kind == "defects":
            rows = db.execute(
                select(Defect.id, Defect.display_id, Defect.title, Defect.status)
                .where(Defect.id.in_(page))
                .order_by(Defect.display_seq)
            )
        else:
            rows = db.execute(
                select(TestCase.id, TestCase.display_id, TestCase.title, TestCase.status)
                .where(TestCase.id.in_(page))
                .order_by(TestCase.display_seq)
            )
        items = [ScopeItemOut(id=i, display_id=d, title=t, status=s) for i, d, t, s in rows.all()]
    return ScopeListOut(kind=kind, total=len(ids), items=items)


# --- checklist ------------------------------------------------------------------------------


def _checklist(db: Session, release_id: UUID) -> list[ChecklistItemOut]:
    rows = list(
        db.execute(
            select(ReleaseChecklistItem)
            .where(ReleaseChecklistItem.release_id == release_id)
            .order_by(ReleaseChecklistItem.position)
        ).scalars()
    )
    names = lookups.value_map(db, User.id, User.name, (r.done_by for r in rows))
    return [
        ChecklistItemOut(
            id=r.id,
            position=r.position,
            text=r.text,
            done=r.done_at is not None,
            done_at=r.done_at,
            done_by=r.done_by,
            done_by_name=names.get(r.done_by) if r.done_by else None,
        )
        for r in rows
    ]


def add_checklist_item(
    db: Session, tenant_id: UUID, role_code: str, actor_user_id: UUID, release_id: UUID, text: str
) -> ChecklistItemOut:
    release = get_release_or_404(db, tenant_id, role_code, actor_user_id, release_id)
    last = db.execute(
        select(func.max(ReleaseChecklistItem.position)).where(
            ReleaseChecklistItem.release_id == release.id
        )
    ).scalar_one()
    item = ReleaseChecklistItem(
        tenant_id=tenant_id,
        project_id=release.project_id,
        release_id=release.id,
        position=(last or 0) + 1,
        text=" ".join(text.split()),
        created_by=actor_user_id,
    )
    db.add(item)
    db.flush()
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="release.checklist_added",
        entity_type="release",
        entity_id=release.id,
        metadata={"text": item.text},
    )
    db.commit()
    set_tenant_context(db, str(tenant_id))
    return next(i for i in _checklist(db, release.id) if i.id == item.id)


def _item_or_404(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, item_id: UUID
) -> ReleaseChecklistItem:
    item = db.execute(
        select(ReleaseChecklistItem).where(
            ReleaseChecklistItem.tenant_id == tenant_id, ReleaseChecklistItem.id == item_id
        )
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("Checklist item not found")
    task_service.check_project_access(db, tenant_id, role_code, user_id, item.project_id)
    return item


def update_checklist_item(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    item_id: UUID,
    *,
    text: str | None,
    done: bool | None,
) -> ChecklistItemOut:
    item = _item_or_404(db, tenant_id, role_code, actor_user_id, item_id)
    if text is not None:
        item.text = " ".join(text.split())
    if done is not None and done != (item.done_at is not None):
        item.done_at = datetime.now(UTC) if done else None
        item.done_by = actor_user_id if done else None
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="release.checklist_updated",
        entity_type="release",
        entity_id=item.release_id,
        metadata={"item": item.text, "done": item.done_at is not None},
    )
    release_id = item.release_id
    db.commit()
    set_tenant_context(db, str(tenant_id))
    return next(i for i in _checklist(db, release_id) if i.id == item_id)


def delete_checklist_item(
    db: Session, tenant_id: UUID, role_code: str, actor_user_id: UUID, item_id: UUID
) -> None:
    item = _item_or_404(db, tenant_id, role_code, actor_user_id, item_id)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="release.checklist_removed",
        entity_type="release",
        entity_id=item.release_id,
        metadata={"item": item.text},
    )
    db.delete(item)
    db.commit()


# --- sign-off --------------------------------------------------------------------------------


def _sign_off_out(db: Session, row: ReleaseApproval, current_hash: str | None = None) -> SignOffOut:
    return SignOffOut(
        id=row.id,
        signed_by=row.signed_by,
        signed_by_name=db.execute(
            select(User.name).where(User.id == row.signed_by)
        ).scalar_one_or_none(),
        signed_at=row.signed_at,
        note=row.note,
        override_reason=row.override_reason,
        snapshot=row.snapshot,
        scope_changed_since=None if current_hash is None else current_hash != row.scope_hash,
    )


def list_sign_offs(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, release_id: UUID
) -> list[SignOffOut]:
    release = get_release_or_404(db, tenant_id, role_code, user_id, release_id)
    current = scope_hash(scope_ids(db, release))
    rows = list(
        db.execute(
            select(ReleaseApproval)
            .where(ReleaseApproval.release_id == release.id)
            .order_by(ReleaseApproval.signed_at.desc(), ReleaseApproval.id)
        ).scalars()
    )
    return [_sign_off_out(db, r, current if i == 0 else None) for i, r in enumerate(rows)]


def readiness(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    release_id: UUID,
    *,
    can_sign_off: bool,
) -> ReleaseReadinessOut:
    release = get_release_or_404(db, tenant_id, role_code, user_id, release_id)
    ids = scope_ids(db, release)
    checklist = _checklist(db, release.id)
    latest = list_sign_offs(db, tenant_id, role_code, user_id, release_id)
    return ReleaseReadinessOut(
        release_id=release.id,
        release_name=release.name,
        project_id=release.project_id,
        status=release.status,
        figures=figures(db, release, ids),
        checklist=checklist,
        checklist_open=sum(1 for i in checklist if not i.done),
        last_sign_off=latest[0] if latest else None,
        can_sign_off=can_sign_off,
    )


def _notify_manager(db: Session, tenant_id: UUID, actor_user_id: UUID, release: Release) -> None:
    """F16: the project's manager hears that a release was signed (unless they signed it)."""
    project = db.get(Project, release.project_id)
    if project is None or project.manager_user_id is None:
        return
    manager = db.get(User, project.manager_user_id)
    if manager is None:
        return
    notification_service.notify(
        db,
        tenant_id,
        actor_user_id,
        manager.id,
        manager.email,
        "release_signed_off",
        "A release was signed off",
        f'Release "{release.name}" in {project.name} was signed off.',
        "release",
        release.id,
        release.project_id,
    )


def sign_off(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    release_id: UUID,
    *,
    note: str | None,
    override_reason: str | None,
) -> SignOffOut:
    """Signing is allowed when the checklist is unfinished or a critical defect is open, but
    then needs a written reason, which is kept with the snapshot."""
    release = get_release_or_404(db, tenant_id, role_code, actor_user_id, release_id)
    # One at a time per release, so two signers cannot both see the same state.
    db.execute(select(Release.id).where(Release.id == release.id).with_for_update())
    if release.status == "Cancelled":
        raise ConflictError("A cancelled release cannot be signed off")
    ids = scope_ids(db, release)
    figs = figures(db, release, ids)
    checklist = _checklist(db, release.id)
    open_items = [i for i in checklist if not i.done]
    problems = []
    if open_items:
        problems.append(f"{len(open_items)} checklist item(s) are not done")
    if figs.defects.open_critical:
        problems.append(f"{figs.defects.open_critical} critical defect(s) are open")
    reason = " ".join((override_reason or "").split())
    if problems and not reason:
        message = "; ".join(problems) + ". Give a reason to sign off anyway."
        raise ValidationAppError(message, fields={"override_reason": message})
    snapshot = {
        "release": {"id": str(release.id), "name": release.name, "status": release.status},
        "figures": figs.model_dump(mode="json"),
        "checklist": [
            {"text": i.text, "done": i.done, "done_by": i.done_by_name} for i in checklist
        ],
        "scope": {kind: sorted(str(i) for i in ids[kind]) for kind in _KINDS},
        "overridden": problems,
    }
    row = ReleaseApproval(
        tenant_id=tenant_id,
        project_id=release.project_id,
        release_id=release.id,
        signed_by=actor_user_id,
        note=(note or None),
        override_reason=reason or None,
        scope_hash=scope_hash(ids),
        snapshot=snapshot,
    )
    db.add(row)
    db.flush()
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="release.signed_off",
        entity_type="release",
        entity_id=release.id,
        metadata={"approval_id": str(row.id), "overridden": problems, "reason": reason or None},
    )
    current = scope_hash(ids)
    _notify_manager(db, tenant_id, actor_user_id, release)
    db.commit()
    set_tenant_context(db, str(tenant_id))
    return _sign_off_out(db, row, current)
