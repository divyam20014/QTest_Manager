"""ADR-165: review and approval of repository test cases, versions, archive and restore.

A case moves draft -> ready_for_review -> approved (or back to draft when rejected or
withdrawn), the same vocabulary as project test cases. What is new is that a review belongs
to one exact version (`test_case_approvals.test_case_version_id`), may have several ordered
steps each decided by a role, and keeps its decisions, with the reasons for rejections, as an
append-only trail. The mode comes from the tenant's workflow: `none` (publishing is one
action), `single` or `multi`.

The route checks the `repository.*` permission; this module checks who may decide which step
and that nobody decides their own submission (an Admin excepted, so a one-person
organization is never stuck).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.concurrency import bump_row_version, check_row_version
from app.core.db import set_tenant_context
from app.core.errors import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationAppError,
)
from app.models.audit import AuditLog
from app.models.identity import Permission, Role, RolePermission, User
from app.models.repository_approval import (
    ApprovalWorkflow,
    ApprovalWorkflowStep,
    TestCaseApproval,
    TestCaseApprovalDecision,
)
from app.models.test_case import TestCase, TestCaseVersion
from app.schemas.repository_approval import (
    ApprovalOut,
    ApproverRole,
    DecisionOut,
    FieldChange,
    InboxItem,
    InboxResponse,
    RepoVersionCompare,
    WorkflowIn,
    WorkflowOut,
    WorkflowStepOut,
)
from app.schemas.repository import (
    RepoBulkItem,
    RepoBulkResult,
    RepoBulkReviewRequest,
    RepoReviewScope,
)
from app.schemas.test_case import TestCaseHistoryEntryOut, TestCaseVersionOut
from app.services import notification_service
from app.services import repository_service as repo
from app.services import test_case_service as tcs

APPROVE_PERMISSION = "repository.approve"
MAX_STEPS = 5


# --- the workflow ------------------------------------------------------------------------


def _role_names(db: Session, ids: set[UUID]) -> dict[UUID, str]:
    if not ids:
        return {}
    rows = db.execute(select(Role.id, Role.name).where(Role.id.in_(ids))).all()
    return {i: n for i, n in rows}


def get_workflow(db: Session, tenant_id: UUID) -> WorkflowOut:
    row = db.execute(
        select(ApprovalWorkflow).where(ApprovalWorkflow.tenant_id == tenant_id)
    ).scalar_one_or_none()
    steps = (
        db.execute(
            select(ApprovalWorkflowStep)
            .where(ApprovalWorkflowStep.tenant_id == tenant_id)
            .order_by(ApprovalWorkflowStep.step_order)
        )
        .scalars()
        .all()
    )
    names = _role_names(db, {s.role_id for s in steps})
    return WorkflowOut(
        mode=row.mode if row else "single",  # type: ignore[arg-type]
        steps=[
            WorkflowStepOut(
                order=s.step_order, name=s.name, role_id=s.role_id, role_name=names.get(s.role_id)
            )
            for s in steps
        ]
        if (row is None or row.mode != "none")
        else [],
        updated_at=row.updated_at if row else None,
    )


def approver_roles(db: Session, tenant_id: UUID) -> list[ApproverRole]:
    """The roles that hold `repository.approve`: the only ones a step can name."""
    rows = db.execute(
        select(Role)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            Permission.code == APPROVE_PERMISSION,
            (Role.tenant_id.is_(None)) | (Role.tenant_id == tenant_id),
            Role.is_active.is_(True),
        )
        .order_by(Role.is_system.desc(), Role.name)
    ).scalars()
    return [ApproverRole(id=r.id, name=r.name, is_system=r.is_system) for r in rows]


def _role_can_approve(db: Session, role_id: UUID) -> bool:
    return (
        db.execute(
            select(Permission.id)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id == role_id, Permission.code == APPROVE_PERMISSION)
        ).first()
        is not None
    )


def set_workflow(db: Session, tenant_id: UUID, user_id: UUID, req: WorkflowIn) -> WorkflowOut:
    if req.mode == "none" and req.steps:
        raise ValidationAppError("Publishing without review has no approval steps")
    if req.mode == "single" and len(req.steps) > 1:
        raise ValidationAppError("A single approval has at most one step; use multi-level")
    if req.mode == "multi" and not 2 <= len(req.steps) <= MAX_STEPS:
        raise ValidationAppError(f"Multi-level approval needs 2 to {MAX_STEPS} steps")
    for index, step in enumerate(req.steps, start=1):
        role = db.execute(
            select(Role).where(
                Role.id == step.role_id, (Role.tenant_id.is_(None)) | (Role.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if role is None:
            raise ValidationAppError(
                f"Step {index}: unknown role", fields={f"steps.{index}": "role"}
            )
        if not _role_can_approve(db, role.id):
            raise ValidationAppError(
                f"Step {index}: the role '{role.name}' does not hold the permission "
                f"{APPROVE_PERMISSION}, so nobody could decide it",
                fields={f"steps.{index}": "role cannot approve"},
            )

    workflow = db.execute(
        select(ApprovalWorkflow).where(ApprovalWorkflow.tenant_id == tenant_id).with_for_update()
    ).scalar_one_or_none()
    if workflow is None:
        workflow = ApprovalWorkflow(tenant_id=tenant_id, mode=req.mode, updated_by=user_id)
        db.add(workflow)
    workflow.mode = req.mode
    workflow.updated_by = user_id
    workflow.updated_at = datetime.now(UTC)
    old = (
        db.execute(select(ApprovalWorkflowStep).where(ApprovalWorkflowStep.tenant_id == tenant_id))
        .scalars()
        .all()
    )
    for previous in old:
        db.delete(previous)
    db.flush()
    for index, step in enumerate(req.steps, start=1):
        db.add(
            ApprovalWorkflowStep(
                tenant_id=tenant_id, step_order=index, name=step.name, role_id=step.role_id
            )
        )
    db.flush()
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        action="repository.workflow.updated",
        entity_type="repository_node",
        entity_id=workflow.id,
        metadata={"mode": req.mode, "steps": [s.name for s in req.steps]},
    )
    db.commit()
    set_tenant_context(db, str(tenant_id))
    return get_workflow(db, tenant_id)


def _effective_steps(db: Session, tenant_id: UUID) -> tuple[str, list[dict[str, Any]]]:
    flow = get_workflow(db, tenant_id)
    if flow.mode == "none":
        return "none", []
    return flow.mode, [
        {"order": s.order, "name": s.name, "role_id": str(s.role_id) if s.role_id else None}
        for s in flow.steps
    ]


# --- notifications (ADR-186) -----------------------------------------------------------------

MAX_NOTIFIED = 50  # approvers told about one review


def _notify_approvers(
    db: Session,
    tenant_id: UUID,
    actor_id: UUID,
    case: TestCase,
    step: dict[str, Any],
    *,
    waiting_on: str,
) -> None:
    """Tell the active people who may decide `step` (members of its role, or anyone holding the
    approve permission when the step names no role) that `case` is waiting for them."""
    query = (
        select(User)
        .join(RolePermission, RolePermission.role_id == User.role_id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            User.tenant_id == tenant_id,
            User.is_active.is_(True),
            Permission.code == APPROVE_PERMISSION,
        )
    )
    if step.get("role_id"):
        query = query.where(User.role_id == UUID(step["role_id"]))
    people = db.execute(query.order_by(User.id).limit(MAX_NOTIFIED)).scalars().all()
    for person in people:
        notification_service.notify(
            db,
            tenant_id,
            actor_id,
            person.id,
            person.email,
            "review_requested",
            "A repository test case needs your review",
            f'"{case.title}" is {waiting_on} at the step "{step["name"]}".',
            "repository_case",
            case.id,
        )


def _notify_submitter(
    db: Session,
    tenant_id: UUID,
    actor_id: UUID,
    case: TestCase,
    approval: TestCaseApproval,
    decision: str,
    reason: str | None,
) -> None:
    submitter = db.execute(
        select(User).where(User.tenant_id == tenant_id, User.id == approval.submitted_by)
    ).scalar_one_or_none()
    if submitter is None or not submitter.is_active:
        return
    body = f'"{case.title}" was {decision}.'
    if reason:
        body += f" Reason: {reason}"
    notification_service.notify(
        db,
        tenant_id,
        actor_id,
        submitter.id,
        submitter.email,
        "review_decided",
        "Your repository test case review is complete",
        body,
        "repository_case",
        case.id,
    )


# --- helpers -------------------------------------------------------------------------------


def _pending(
    db: Session, tenant_id: UUID, case_id: UUID, *, lock: bool = False
) -> TestCaseApproval:
    stmt = select(TestCaseApproval).where(
        TestCaseApproval.tenant_id == tenant_id,
        TestCaseApproval.test_case_id == case_id,
        TestCaseApproval.status == "pending",
    )
    if lock:
        stmt = stmt.with_for_update()
    approval = db.execute(stmt).scalar_one_or_none()
    if approval is None:
        raise ConflictError("This test case has no review in progress")
    return approval


def _step_of(approval: TestCaseApproval) -> dict[str, Any]:
    steps = approval.steps or []
    if approval.current_step <= len(steps):
        return steps[approval.current_step - 1]
    return {"order": approval.current_step, "name": "Approval", "role_id": None}


def _user_row(db: Session, tenant_id: UUID, user_id: UUID) -> User:
    return db.execute(
        select(User).where(User.tenant_id == tenant_id, User.id == user_id)
    ).scalar_one()


def _can_decide(
    db: Session, tenant_id: UUID, user_id: UUID, role_code: str, approval: TestCaseApproval
) -> str | None:
    """None when the user may decide the current step, else the reason they may not."""
    if approval.status != "pending":
        return "This review is already finished"
    if approval.submitted_by == user_id and role_code != "admin":
        return "You submitted this test case, so someone else has to decide it"
    decided_before = db.execute(
        select(TestCaseApprovalDecision.id).where(
            TestCaseApprovalDecision.approval_id == approval.id,
            TestCaseApprovalDecision.decided_by == user_id,
        )
    ).first()
    if decided_before is not None and role_code != "admin":
        return "You already decided an earlier step of this review"
    step = _step_of(approval)
    if step.get("role_id") and role_code != "admin":
        user = _user_row(db, tenant_id, user_id)
        if str(user.role_id) != step["role_id"]:
            return f"The step '{step['name']}' is decided by members of a different role"
    return None


def _steps_out(db: Session, approval: TestCaseApproval) -> list[WorkflowStepOut]:
    role_ids = {UUID(s["role_id"]) for s in approval.steps or [] if s.get("role_id")}
    names = _role_names(db, role_ids)
    return [
        WorkflowStepOut(
            order=s["order"],
            name=s["name"],
            role_id=UUID(s["role_id"]) if s.get("role_id") else None,
            role_name=names.get(UUID(s["role_id"])) if s.get("role_id") else None,
        )
        for s in approval.steps or []
    ]


def _approval_out(
    db: Session,
    tenant_id: UUID,
    approval: TestCaseApproval,
    *,
    viewer: tuple[UUID, str] | None = None,
) -> ApprovalOut:
    version = db.execute(
        select(TestCaseVersion.version_number).where(
            TestCaseVersion.id == approval.test_case_version_id
        )
    ).scalar_one()
    decisions = db.execute(
        select(TestCaseApprovalDecision, User.name)
        .outerjoin(User, User.id == TestCaseApprovalDecision.decided_by)
        .where(TestCaseApprovalDecision.approval_id == approval.id)
        .order_by(TestCaseApprovalDecision.step_order)
    ).all()
    submitter = db.execute(
        select(User.name).where(User.id == approval.submitted_by)
    ).scalar_one_or_none()
    waiting = _step_of(approval)["name"] if approval.status == "pending" else None
    can = False
    if viewer is not None and approval.status == "pending":
        can = _can_decide(db, tenant_id, viewer[0], viewer[1], approval) is None
    return ApprovalOut(
        id=approval.id,
        test_case_id=approval.test_case_id,
        version_number=version,
        status=approval.status,  # type: ignore[arg-type]
        submitted_by=approval.submitted_by,
        submitted_by_name=submitter,
        submitted_at=approval.submitted_at,
        completed_at=approval.completed_at,
        current_step=approval.current_step,
        total_steps=approval.total_steps,
        waiting_for=waiting,
        steps=_steps_out(db, approval),
        decisions=[
            DecisionOut(
                step_order=d.step_order,
                step_name=d.step_name,
                decision=d.decision,  # type: ignore[arg-type]
                decided_by=d.decided_by,
                decided_by_name=name,
                reason=d.reason,
                decided_at=d.decided_at,
            )
            for d, name in decisions
        ],
        can_decide=can,
    )


def current_approval(
    db: Session, tenant_id: UUID, case_id: UUID, user_id: UUID, role_code: str
) -> ApprovalOut | None:
    """The review in progress, or else the latest finished one (so a rejection reason stays
    visible on the draft it sent back)."""
    approval = db.execute(
        select(TestCaseApproval)
        .where(TestCaseApproval.tenant_id == tenant_id, TestCaseApproval.test_case_id == case_id)
        .order_by(
            (TestCaseApproval.status == "pending").desc(), TestCaseApproval.submitted_at.desc()
        )
        .limit(1)
    ).scalar_one_or_none()
    return _approval_out(db, tenant_id, approval, viewer=(user_id, role_code)) if approval else None


def list_approvals(
    db: Session, tenant_id: UUID, case_id: UUID, user_id: UUID, role_code: str
) -> list[ApprovalOut]:
    repo._get_case(db, tenant_id, case_id)
    rows = (
        db.execute(
            select(TestCaseApproval)
            .where(
                TestCaseApproval.tenant_id == tenant_id, TestCaseApproval.test_case_id == case_id
            )
            .order_by(TestCaseApproval.submitted_at.desc())
        )
        .scalars()
        .all()
    )
    return [_approval_out(db, tenant_id, a, viewer=(user_id, role_code)) for a in rows]


# --- submit, decide, withdraw -----------------------------------------------------------------


def missing_for_review(case: TestCase, version: TestCaseVersion, step_count: int) -> dict[str, str]:
    """The template's mandatory fields. A draft may be saved without them; a review or a
    publication may not."""
    missing: dict[str, str] = {}
    if case.repo_module_id is None:
        missing["repo_module_id"] = "Module is required"
    for key, label, value in (
        ("preconditions", "Preconditions", version.prerequisite),
        ("test_data", "Test data", version.test_data),
        ("expected_result", "Expected result", version.expected_result),
    ):
        if value is None or not value.strip():
            missing[key] = (
                f"{label} are required" if key == "preconditions" else f"{label} is required"
            )
    if step_count < 1:
        missing["steps"] = "At least one step is required"
    return missing


def _case_for_update(db: Session, tenant_id: UUID, case_id: UUID) -> TestCase:
    case = repo._get_case(db, tenant_id, case_id, lock=True)
    if case.archived_at is not None:
        raise ConflictError("This test case is archived. Restore it first.")
    return case


def submit(
    db: Session,
    tenant_id: UUID,
    user_id: UUID,
    permissions: set[str],
    case_id: UUID,
    expected_version: int | None = None,
) -> None:
    case = _case_for_update(db, tenant_id, case_id)
    check_row_version(case, expected_version, "test case")
    if case.status != "draft":
        raise ConflictError(f"Only a draft can be submitted (this one is '{case.status}')")
    version = tcs._get_current_version(db, case)
    steps = tcs._steps_for_version(db, version.id)
    missing = missing_for_review(case, version, len(steps))
    if missing:
        raise ValidationAppError("Required fields missing: " + ", ".join(missing), fields=missing)
    mode, steps_in_force = _effective_steps(db, tenant_id)

    if mode == "none":
        if "repository.publish" not in permissions:
            raise ForbiddenError("Missing permission: repository.publish")
        now = datetime.now(UTC)
        approval = TestCaseApproval(
            tenant_id=tenant_id,
            test_case_id=case.id,
            test_case_version_id=version.id,
            submitted_by=user_id,
            status="approved",
            current_step=1,
            total_steps=1,
            steps=[],
            completed_at=now,
        )
        db.add(approval)
        db.flush()
        db.add(
            TestCaseApprovalDecision(
                tenant_id=tenant_id,
                approval_id=approval.id,
                step_order=1,
                step_name="Published (no review required)",
                decision="approved",
                decided_by=user_id,
            )
        )
        version.approved_by = user_id
        version.approved_at = now
        case.status = "approved"
        action = "repository.testcase.published"
    else:
        db.add(
            TestCaseApproval(
                tenant_id=tenant_id,
                test_case_id=case.id,
                test_case_version_id=version.id,
                submitted_by=user_id,
                status="pending",
                current_step=1,
                total_steps=max(len(steps_in_force), 1),
                steps=steps_in_force,
            )
        )
        case.status = "ready_for_review"
        first = steps_in_force[0] if steps_in_force else {"name": "Approval", "role_id": None}
        _notify_approvers(db, tenant_id, user_id, case, first, waiting_on="waiting for review")
        action = "repository.testcase.submitted"
    case.reviewer_id = None
    bump_row_version(case)
    db.flush()
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        action=action,
        entity_type="test_case",
        entity_id=case.id,
        metadata={"version_number": version.version_number, "mode": mode},
    )
    db.commit()


def _decide(
    db: Session,
    tenant_id: UUID,
    user_id: UUID,
    role_code: str,
    case_id: UUID,
    decision: str,
    reason: str | None,
    expected_version: int | None,
) -> None:
    case = _case_for_update(db, tenant_id, case_id)
    check_row_version(case, expected_version, "test case")
    if case.status != "ready_for_review":
        raise ConflictError(f"No review in progress (the test case is '{case.status}')")
    approval = _pending(db, tenant_id, case.id, lock=True)
    refusal = _can_decide(db, tenant_id, user_id, role_code, approval)
    if refusal:
        raise ForbiddenError(refusal)
    step = _step_of(approval)
    version = db.execute(
        select(TestCaseVersion).where(TestCaseVersion.id == approval.test_case_version_id)
    ).scalar_one()
    db.add(
        TestCaseApprovalDecision(
            tenant_id=tenant_id,
            approval_id=approval.id,
            step_order=approval.current_step,
            step_name=step["name"],
            decision=decision,
            decided_by=user_id,
            reason=(reason or None),
        )
    )
    now = datetime.now(UTC)
    if decision == "rejected":
        approval.status = "rejected"
        approval.completed_at = now
        case.status = "draft"
        action = "repository.testcase.rejected"
        _notify_submitter(db, tenant_id, user_id, case, approval, "rejected", reason)
    elif approval.current_step >= approval.total_steps:
        approval.status = "approved"
        approval.completed_at = now
        version.approved_by = user_id
        version.approved_at = now
        case.status = "approved"
        action = "repository.testcase.approved"
        _notify_submitter(db, tenant_id, user_id, case, approval, "approved", None)
    else:
        approval.current_step += 1
        action = "repository.testcase.step_approved"
        _notify_approvers(
            db, tenant_id, user_id, case, _step_of(approval), waiting_on="waiting for review"
        )
    bump_row_version(case)
    db.flush()
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        action=action,
        entity_type="test_case",
        entity_id=case.id,
        metadata={
            "version_number": version.version_number,
            "step": step["name"],
            **({"reason": reason} if reason else {}),
        },
    )
    db.commit()


def approve(
    db: Session,
    tenant_id: UUID,
    user_id: UUID,
    role_code: str,
    case_id: UUID,
    comment: str | None,
    expected_version: int | None,
) -> None:
    _decide(db, tenant_id, user_id, role_code, case_id, "approved", comment, expected_version)


MAX_SCOPE_CASES = 500  # cases handled per call; the caller repeats for the rest


def _scope_cases(
    db: Session, tenant_id: UUID, scope: RepoReviewScope, statuses: tuple[str, ...]
) -> list[tuple[UUID, str]]:
    """Live repository cases (not archived) in the scope, with their status, in id order."""
    from app.models.repository import RepoDomain, RepoModule, RepoProduct

    query = select(TestCase.id, TestCase.status).where(
        TestCase.tenant_id == tenant_id,
        TestCase.scope == "repository",
        TestCase.status.in_(statuses),
        TestCase.archived_at.is_(None),
    )
    if scope.level != "all":
        model, column = {
            "domain": (RepoDomain, TestCase.repo_domain_id),
            "product": (RepoProduct, TestCase.repo_product_id),
            "module": (RepoModule, TestCase.repo_module_id),
        }[scope.level]
        node = db.execute(
            select(model).where(model.tenant_id == tenant_id, model.id == scope.id)
        ).scalar_one_or_none()
        if node is None or getattr(node, "deleted_at", None) is not None:
            raise NotFoundError(f"The {scope.level} was not found")
        ids = (
            [scope.id]
            if scope.level == "domain"
            else repo._descendant_ids(db, model, tenant_id, scope.id)
        )
        query = query.where(column.in_(ids))
    rows = db.execute(
        query.order_by(TestCase.display_seq, TestCase.id).execution_options(include_repository=True)
    ).all()
    return [(r[0], r[1]) for r in rows]


def bulk_review(
    db: Session,
    tenant_id: UUID,
    user_id: UUID,
    role_code: str,
    permissions: set[str],
    req: RepoBulkReviewRequest,
) -> RepoBulkResult:
    """Submit or approve each case on its own, exactly as the single-case routes do (each
    commits by itself). A case that cannot be moved is reported with the reason. A scope picks
    the drafts (submit) or the cases waiting for review (approve) in it."""
    action = req.action
    if action == "approve" and APPROVE_PERMISSION not in permissions:
        raise ForbiddenError(f"Missing permission: {APPROVE_PERMISSION}")
    status_of: dict[UUID, str] = {}
    remaining = 0
    if req.scope is not None:
        wanted = ("draft",) if action == "submit" else ("ready_for_review",)
        if req.include_drafts:
            wanted = ("draft", "ready_for_review")
        found = _scope_cases(db, tenant_id, req.scope, wanted)[req.skip :]
        remaining = max(0, len(found) - MAX_SCOPE_CASES)
        found = found[:MAX_SCOPE_CASES]
        status_of = dict(found)
        case_ids = [c for c, _ in found]
    else:
        case_ids = req.test_case_ids or []
    items: list[RepoBulkItem] = []
    for case_id in dict.fromkeys(case_ids):  # each once, in order
        set_tenant_context(db, str(tenant_id))  # each case commits, which ends the binding
        try:
            if action == "approve":
                if status_of.get(case_id) == "draft":
                    submit(db, tenant_id, user_id, permissions, case_id, None)
                    set_tenant_context(db, str(tenant_id))
                    # With no review step the submit already published it.
                    if _status_of(db, case_id) == "approved":
                        items.append(RepoBulkItem(test_case_id=case_id, ok=True))
                        continue
                approve(db, tenant_id, user_id, role_code, case_id, None, None)
            else:
                submit(db, tenant_id, user_id, permissions, case_id, None)
            items.append(RepoBulkItem(test_case_id=case_id, ok=True))
        except AppError as exc:
            db.rollback()
            items.append(RepoBulkItem(test_case_id=case_id, ok=False, error=exc.message))
    ok = sum(1 for i in items if i.ok)
    return RepoBulkResult(succeeded=ok, failed=len(items) - ok, items=items, remaining=remaining)


def _status_of(db: Session, case_id: UUID) -> str | None:
    return db.execute(
        select(TestCase.status)
        .where(TestCase.id == case_id)
        .execution_options(include_repository=True)
    ).scalar_one_or_none()


def reject(
    db: Session,
    tenant_id: UUID,
    user_id: UUID,
    role_code: str,
    case_id: UUID,
    reason: str,
    expected_version: int | None,
) -> None:
    _decide(db, tenant_id, user_id, role_code, case_id, "rejected", reason, expected_version)


def withdraw(db: Session, tenant_id: UUID, user_id: UUID, role_code: str, case_id: UUID) -> None:
    case = _case_for_update(db, tenant_id, case_id)
    if case.status != "ready_for_review":
        raise ConflictError(f"No review in progress (the test case is '{case.status}')")
    approval = _pending(db, tenant_id, case.id, lock=True)
    if approval.submitted_by != user_id and role_code != "admin":
        raise ForbiddenError("Only the person who submitted it, or an Admin, can withdraw a review")
    approval.status = "withdrawn"
    approval.completed_at = datetime.now(UTC)
    case.status = "draft"
    bump_row_version(case)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        action="repository.testcase.withdrawn",
        entity_type="test_case",
        entity_id=case.id,
        metadata={},
    )
    db.commit()


def deprecate(db: Session, tenant_id: UUID, user_id: UUID, case_id: UUID) -> None:
    case = _case_for_update(db, tenant_id, case_id)
    if case.status != "approved":
        raise ConflictError("Only an approved test case can be deprecated")
    case.status = "deprecated"
    bump_row_version(case)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        action="repository.testcase.deprecated",
        entity_type="test_case",
        entity_id=case.id,
        metadata={},
    )
    db.commit()


# --- archive and restore ----------------------------------------------------------------------


def archive(db: Session, tenant_id: UUID, user_id: UUID, case_id: UUID) -> None:
    case = repo._get_case(db, tenant_id, case_id, lock=True)
    if case.archived_at is not None:
        raise ConflictError("This test case is already archived")
    if case.status == "ready_for_review":
        raise ConflictError("A review is in progress. Withdraw it before archiving.")
    case.archived_at = datetime.now(UTC)
    case.archived_by = user_id
    bump_row_version(case)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        action="repository.testcase.archived",
        entity_type="test_case",
        entity_id=case.id,
        metadata={},
    )
    db.commit()


def restore(db: Session, tenant_id: UUID, user_id: UUID, case_id: UUID) -> None:
    case = repo._get_case(db, tenant_id, case_id, lock=True)
    if case.archived_at is None:
        raise ConflictError("This test case is not archived")
    case.archived_at = None
    case.archived_by = None
    bump_row_version(case)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        action="repository.testcase.restored",
        entity_type="test_case",
        entity_id=case.id,
        metadata={},
    )
    db.commit()


# --- the inbox ----------------------------------------------------------------------------------


def inbox(
    db: Session,
    tenant_id: UUID,
    user_id: UUID,
    role_code: str,
    *,
    mine: bool,
    page: int,
    page_size: int,
) -> InboxResponse:
    """Reviews waiting for a decision. `mine` keeps only those the caller may decide now."""
    page_size = min(max(page_size, 1), 100)
    base = (
        select(TestCaseApproval, TestCase)
        .join(TestCase, TestCase.id == TestCaseApproval.test_case_id)
        .where(TestCaseApproval.tenant_id == tenant_id, TestCaseApproval.status == "pending")
        .order_by(TestCaseApproval.submitted_at)
        .execution_options(**repo._OPT)
    )
    rows = db.execute(base).all()
    items: list[InboxItem] = []
    for approval, case in rows:
        out = _approval_out(db, tenant_id, approval, viewer=(user_id, role_code))
        if mine and not out.can_decide:
            continue
        items.append(
            InboxItem(
                approval=out,
                test_case_id=case.id,
                display_id=case.display_id,
                title=case.title,
                priority=case.priority,
            )
        )
    total = len(items)
    start = (max(page, 1) - 1) * page_size
    return InboxResponse(items=items[start : start + page_size], total=total)


# --- versions, comparison and history ----------------------------------------------------------

_FIELDS = (
    ("prerequisite", "Preconditions"),
    ("test_data", "Test data"),
    ("expected_result", "Expected result"),
    ("postconditions", "Postconditions"),
    ("scenario_id", "Scenario ID"),
    ("scenario_description", "Scenario description"),
)


def list_versions(db: Session, tenant_id: UUID, case_id: UUID) -> list[TestCaseVersionOut]:
    repo._get_case(db, tenant_id, case_id)
    return tcs.versions_out(db, case_id)


def compare(
    db: Session, tenant_id: UUID, case_id: UUID, from_version: int, to_version: int
) -> RepoVersionCompare:
    repo._get_case(db, tenant_id, case_id)
    base = tcs.compare_versions_core(db, case_id, from_version, to_version)
    old = tcs._get_version_by_number(db, case_id, from_version)
    new = tcs._get_version_by_number(db, case_id, to_version)
    changes = [
        FieldChange(field=key, label=label, old=getattr(old, key), new=getattr(new, key))
        for key, label in _FIELDS
        if getattr(old, key) != getattr(new, key)
    ]
    return RepoVersionCompare(**base.model_dump(), field_changes=changes)


def history(db: Session, tenant_id: UUID, case_id: UUID) -> list[TestCaseHistoryEntryOut]:
    """Every audited action on the case, oldest first (the append-only audit log)."""
    repo._get_case(db, tenant_id, case_id)
    rows = db.execute(
        select(AuditLog, User.name)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(
            AuditLog.tenant_id == tenant_id,
            AuditLog.entity_type == "test_case",
            AuditLog.entity_id == case_id,
        )
        .order_by(AuditLog.created_at.asc())
    ).all()
    return [
        TestCaseHistoryEntryOut(
            id=log.id,
            action=log.action,
            user_id=log.user_id,
            user_name=name,
            event_metadata=log.event_metadata or {},
            created_at=log.created_at,
        )
        for log, name in rows
    ]


def count_pending(db: Session, tenant_id: UUID) -> int:
    return db.execute(
        select(func.count(TestCaseApproval.id)).where(
            TestCaseApproval.tenant_id == tenant_id, TestCaseApproval.status == "pending"
        )
    ).scalar_one()
