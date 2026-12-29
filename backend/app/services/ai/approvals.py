"""Approvals for AI-suggested changes to existing records (ADR-233, plan level L2).

An approval carries exactly what an analysis run suggested: the target defect, the fields
with their old and new values, the defect's version when the run read it, and a SHA-256 hash
of all of that. It is applied only if, at that moment:

- it is still pending and not past `expires_at` (otherwise it becomes `expired`);
- the defect is still at the version the suggestion was made against (otherwise `stale`);
- the stored hash still matches what it says (the database trigger already forbids edits);
- the person applying may edit the defect on its project.

Owner decision 2026-12-28: an editor confirms. Anyone who can edit the defect applies the
change in one step (`apply_now`), which is still recorded as an approval; someone without
edit rights proposes it and an editor approves. Applying goes through the existing defect
update service, so its validation, history and audit apply unchanged.
"""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.auth import SessionContext, context_for_project
from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    StaleWriteError,
    ValidationAppError,
)
from app.models.ai_platform import AIApproval
from app.models.defect import Defect
from app.models.identity import User
from app.models.project import Project
from app.schemas.ai_approvals import ApprovalChange, ApprovalOut
from app.schemas.defect import DefectUpdateRequest
from app.services import defect_service
from app.services.ai import executions, knowledge
from app.services.ai.caller import from_context

ACTION = "defect.update_fields"
EDIT_PERMISSIONS = ("defect.edit", "defect.create")
PROPOSE_PERMISSION = "record.contribute"
ANALYSIS = "analyze_defect"
_DONE = ("completed", "completed_with_warnings")
_LIST_LIMIT = 200


def params_hash(target_id: UUID, target_version: int, changes: list[dict[str, Any]]) -> str:
    payload = {
        "action": ACTION,
        "target_type": "defect",
        "target_id": str(target_id),
        "target_version": target_version,
        "changes": sorted(changes, key=lambda c: c["field"]),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _can_edit(db: Session, ctx: SessionContext, project_id: UUID) -> bool:
    effective = context_for_project(db, ctx, project_id)
    return any(code in effective.permissions for code in EDIT_PERMISSIONS)


def expire_due(db: Session, tenant_id: UUID) -> int:
    """Marks pending approvals past their expiry. Cheap, so callers run it before reading."""
    now = datetime.now(UTC)
    result = db.execute(
        update(AIApproval)
        .where(
            AIApproval.tenant_id == tenant_id,
            AIApproval.status == "pending",
            AIApproval.expires_at <= now,
        )
        .values(status="expired", decided_at=now)
    )
    db.commit()
    set_tenant_context(db, str(tenant_id))
    return result.rowcount or 0  # type: ignore[attr-defined]


# --- reading -----------------------------------------------------------------------------


def _out(
    db: Session,
    ctx: SessionContext,
    approvals: list[AIApproval],
) -> list[ApprovalOut]:
    if not approvals:
        return []
    user_ids = {a.requested_by for a in approvals} | {
        a.decided_by for a in approvals if a.decided_by
    }
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_(user_ids))).tuples().all())
    project_ids = {a.project_id for a in approvals}
    projects = dict(
        db.execute(select(Project.id, Project.name).where(Project.id.in_(project_ids)))
        .tuples()
        .all()
    )
    defects = {
        d.id: d
        for d in db.execute(
            select(Defect)
            .where(Defect.id.in_({a.target_id for a in approvals}))
            .execution_options(include_deleted=True)
        ).scalars()
    }
    can_edit = {pid: _can_edit(db, ctx, pid) for pid in project_ids}
    out = []
    for a in approvals:
        defect = defects.get(a.target_id)
        out.append(
            ApprovalOut(
                id=a.id,
                project_id=a.project_id,
                project_name=projects.get(a.project_id, "?"),
                execution_id=a.execution_id,
                action=a.action,
                target_type=a.target_type,
                target_id=a.target_id,
                target_title=defect.title if defect else "(deleted defect)",
                target_display_id=defect.display_id if defect else None,
                target_version=a.target_version,
                changes=[ApprovalChange(**c) for c in a.changes],
                status=a.status,  # type: ignore[arg-type]
                requested_by=a.requested_by,
                requested_by_name=names.get(a.requested_by, "?"),
                created_at=a.created_at,
                expires_at=a.expires_at,
                decided_by=a.decided_by,
                decided_by_name=names.get(a.decided_by) if a.decided_by else None,
                decided_at=a.decided_at,
                note=a.note,
                can_decide=a.status == "pending" and can_edit[a.project_id],
                can_withdraw=a.status == "pending" and a.requested_by == ctx.user_id,
            )
        )
    return out


def list_approvals(
    db: Session,
    ctx: SessionContext,
    *,
    status: str = "pending",
    target_id: UUID | None = None,
) -> list[ApprovalOut]:
    """`pending`: those the caller can decide or asked for. `all`: every approval on the
    projects the caller can see, newest first."""
    set_tenant_context(db, str(ctx.tenant_id))
    expire_due(db, ctx.tenant_id)
    query = select(AIApproval).where(AIApproval.tenant_id == ctx.tenant_id)
    visible = knowledge._visible_projects(from_context(ctx))
    if visible is not None:
        query = query.where(AIApproval.project_id.in_(visible))
    if target_id is not None:
        query = query.where(AIApproval.target_id == target_id)
    if status == "pending":
        query = query.where(AIApproval.status == "pending")
    rows = list(
        db.execute(query.order_by(AIApproval.created_at.desc()).limit(_LIST_LIMIT)).scalars()
    )
    items = _out(db, ctx, rows)
    if status == "pending":
        items = [i for i in items if i.can_decide or i.can_withdraw]
    return items


def _get(db: Session, ctx: SessionContext, approval_id: UUID, *, lock: bool = False) -> AIApproval:
    set_tenant_context(db, str(ctx.tenant_id))
    query = select(AIApproval).where(
        AIApproval.tenant_id == ctx.tenant_id, AIApproval.id == approval_id
    )
    if lock:
        query = query.with_for_update()
    approval = db.execute(query).scalar_one_or_none()
    visible = knowledge._visible_projects(from_context(ctx))
    if approval is None or (
        visible is not None
        and db.execute(
            select(Project.id).where(Project.id == approval.project_id, Project.id.in_(visible))
        ).first()
        is None
    ):
        raise NotFoundError("Approval not found")
    return approval


# --- proposing ---------------------------------------------------------------------------


def propose(
    db: Session,
    ctx: SessionContext,
    execution_id: UUID,
    fields: list[str],
    *,
    apply_now: bool = False,
) -> ApprovalOut:
    execution = executions._get(db, ctx, execution_id)
    if execution.capability != ANALYSIS or execution.target_id is None:
        raise ValidationAppError("Only a defect analysis can propose changes to a defect")
    if execution.status not in _DONE or not execution.result:
        raise ConflictError("The analysis has not finished")
    suggested = {c["field"]: c for c in execution.result.get("suggested_changes", [])}
    missing = [f for f in fields if f not in suggested]
    if missing:
        raise ValidationAppError(
            f"The analysis did not suggest a change to: {', '.join(missing)}",
            fields={"fields": "Choose only the suggested changes"},
        )
    changes = [suggested[f] for f in sorted(set(fields))]
    target_version = int(execution.result["defect_version"])

    project_id = execution.project_id
    assert project_id is not None
    effective = context_for_project(db, ctx, project_id)
    if PROPOSE_PERMISSION not in effective.permissions:
        raise ForbiddenError(f"Missing permission: {PROPOSE_PERMISSION}")
    defect = defect_service.get_defect(
        db, ctx.tenant_id, effective.role_code, ctx.user_id, execution.target_id
    )
    if apply_now and not _can_edit(db, ctx, project_id):
        raise ForbiddenError(f"Missing permission: {' or '.join(EDIT_PERMISSIONS)}")
    if defect.row_version != target_version:
        raise ConflictError("The defect has changed since the analysis. Run it again.")

    expire_due(db, ctx.tenant_id)
    clash = db.execute(
        select(AIApproval.id).where(
            AIApproval.tenant_id == ctx.tenant_id,
            AIApproval.target_id == defect.id,
            AIApproval.status == "pending",
            AIApproval.fields.overlap(list(suggested[f]["field"] for f in fields)),
        )
    ).first()
    if clash is not None:
        raise ConflictError("A change to this field is already waiting for approval")

    now = datetime.now(UTC)
    approval = AIApproval(
        tenant_id=ctx.tenant_id,
        project_id=project_id,
        execution_id=execution.id,
        action=ACTION,
        target_type="defect",
        target_id=defect.id,
        target_version=target_version,
        changes=changes,
        fields=[c["field"] for c in changes],
        params_hash=params_hash(defect.id, target_version, changes),
        status="pending",
        requested_by=ctx.user_id,
        expires_at=now + timedelta(hours=get_settings().ai_approval_ttl_hours),
    )
    db.add(approval)
    db.flush()
    _audit(db, ctx, "ai.approval.requested", approval)
    db.commit()
    set_tenant_context(db, str(ctx.tenant_id))
    if apply_now:
        return approve(db, ctx, approval.id)
    return _out(db, ctx, [approval])[0]


# --- deciding ----------------------------------------------------------------------------


def _audit(db: Session, ctx: SessionContext, action: str, approval: AIApproval) -> None:
    # Field names only: values may carry personal data (5.4).
    record_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        action=action,
        entity_type="defect",
        entity_id=approval.target_id,
        metadata={
            "approval_id": str(approval.id),
            "execution_id": str(approval.execution_id) if approval.execution_id else None,
            "fields": list(approval.fields),
            "target_version": approval.target_version,
        },
    )


def _close(
    db: Session, ctx: SessionContext, approval: AIApproval, status: str, note: str | None = None
) -> None:
    approval.status = status
    approval.decided_at = datetime.now(UTC)
    if status in ("applied", "rejected", "withdrawn"):
        approval.decided_by = ctx.user_id
    approval.note = note


def _refuse(
    db: Session, ctx: SessionContext, approval_id: UUID, status: str, message: str
) -> ConflictError:
    """Records a final refusal (`expired` or `stale`) in its own transaction."""
    db.rollback()
    approval = _get(db, ctx, approval_id, lock=True)
    if approval.status == "pending":
        _close(db, ctx, approval, status)
        _audit(db, ctx, f"ai.approval.{status}", approval)
        db.commit()
        set_tenant_context(db, str(ctx.tenant_id))
    return ConflictError(message)


def approve(
    db: Session, ctx: SessionContext, approval_id: UUID, note: str | None = None
) -> ApprovalOut:
    approval = _get(db, ctx, approval_id, lock=True)
    if approval.status != "pending":
        raise ConflictError(f"This approval is already {approval.status}")
    effective = context_for_project(db, ctx, approval.project_id)
    if not any(code in effective.permissions for code in EDIT_PERMISSIONS):
        raise ForbiddenError(f"Missing permission: {' or '.join(EDIT_PERMISSIONS)}")
    if approval.expires_at <= datetime.now(UTC):
        raise _refuse(db, ctx, approval_id, "expired", "This approval has expired")
    if approval.params_hash != params_hash(
        approval.target_id, approval.target_version, approval.changes
    ):
        raise ConflictError("This approval does not match what was proposed")
    defect = db.execute(
        select(Defect).where(Defect.id == approval.target_id, Defect.tenant_id == ctx.tenant_id)
    ).scalar_one_or_none()
    if defect is None or defect.row_version != approval.target_version:
        raise _refuse(
            db,
            ctx,
            approval_id,
            "stale",
            "The defect has changed since this was suggested. Run the analysis again.",
        )

    _close(db, ctx, approval, "applied", note)
    _audit(db, ctx, "ai.approval.applied", approval)
    req = DefectUpdateRequest(
        **{c["field"]: c["new"] for c in approval.changes},
        expected_version=approval.target_version,
    )
    try:
        # Commits the defect change, its history and audit, and this approval together.
        defect_service.update_defect(
            db,
            ctx.tenant_id,
            effective.role_code,
            ctx.user_id,
            approval.target_id,
            req,
            permissions=effective.permissions,
        )
    except StaleWriteError:
        raise _refuse(
            db,
            ctx,
            approval_id,
            "stale",
            "The defect has changed since this was suggested. Run the analysis again.",
        ) from None
    except Exception:
        db.rollback()
        set_tenant_context(db, str(ctx.tenant_id))
        raise
    set_tenant_context(db, str(ctx.tenant_id))
    db.refresh(approval)
    return _out(db, ctx, [approval])[0]


def reject(
    db: Session, ctx: SessionContext, approval_id: UUID, note: str | None = None
) -> ApprovalOut:
    approval = _get(db, ctx, approval_id, lock=True)
    if approval.status != "pending":
        raise ConflictError(f"This approval is already {approval.status}")
    if not _can_edit(db, ctx, approval.project_id):
        raise ForbiddenError(f"Missing permission: {' or '.join(EDIT_PERMISSIONS)}")
    _close(db, ctx, approval, "rejected", note)
    _audit(db, ctx, "ai.approval.rejected", approval)
    db.commit()
    set_tenant_context(db, str(ctx.tenant_id))
    return _out(db, ctx, [approval])[0]


def withdraw(db: Session, ctx: SessionContext, approval_id: UUID) -> ApprovalOut:
    approval = _get(db, ctx, approval_id, lock=True)
    if approval.status != "pending":
        raise ConflictError(f"This approval is already {approval.status}")
    if approval.requested_by != ctx.user_id:
        raise ForbiddenError("Only the person who proposed it can withdraw it")
    _close(db, ctx, approval, "withdrawn")
    _audit(db, ctx, "ai.approval.withdrawn", approval)
    db.commit()
    set_tenant_context(db, str(ctx.tenant_id))
    return _out(db, ctx, [approval])[0]
