"""Defect SLA budgets, aging and the SLA-breach sweep."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import set_tenant_context
from app.core.field_standards import (
    CLOSED_DEFECT_STATUSES,
    PARKED_DEFECT_STATUSES,
)
from app.core.field_standards import SLA_DAYS_BY_SEVERITY as _ALL_SLA_DAYS
from app.models.defect import Defect
from app.models.identity import User
from app.models.project import Project
from app.models.tenant import Tenant
from app.schemas.defect import (
    DefectStatus,
)
from app.services import (
    notification_service,
)

# ADR-026 (legacy sequence, kept for reference by older callers): the original strictly
# sequential flow. The transition table in `field_standards` supersedes it; the legacy
# sequence is a path through that table.
STATUS_ORDER: list[DefectStatus] = ["New", "Open", "Fixed", "Verified", "Closed"]

# Phase 6 (PV-6.2): fixed SLA budget in days per severity, not tenant-
# configurable (Phase 22 is where tenant-configurable taxonomies/thresholds
# belong -- this is a simple, additive default, not a full SLA engine).
# `SLA_DAYS_BY_SEVERITY` stays the legacy four (the aging report lists one bucket for
# each); `SLA_DAYS_ALL` adds the brief's Major / Minor.
SLA_DAYS_BY_SEVERITY: dict[str, int] = {
    "Critical": 2,
    "High": 5,
    "Medium": 10,
    "Low": 20,
}
SLA_DAYS_ALL: dict[str, int] = dict(_ALL_SLA_DAYS)


def compute_aging(defect: Defect) -> tuple[int, bool]:
    """Returns (age_days, sla_breached). age_days measures the full
    lifecycle to date: time-to-close for a closed defect, time-still-open
    for an open one. sla_breached flags either case where that duration
    exceeds the severity's budget -- a currently-overdue open defect, or a
    closed one that took longer than budget to resolve. A deferred defect is
    parked on purpose: it ages but never counts as breached (ADR-118)."""
    end = defect.closed_at if defect.closed_at is not None else datetime.now(UTC)
    age_days = (end - defect.created_at).days
    if defect.status in PARKED_DEFECT_STATUSES:
        return age_days, False
    threshold = SLA_DAYS_ALL.get(defect.severity, 10)
    return age_days, age_days > threshold


# Statuses the SLA sweep never notifies about: finished (Closed, Rejected) or parked.
_TERMINAL_STATUSES = set(CLOSED_DEFECT_STATUSES) | set(PARKED_DEFECT_STATUSES)


def sweep_sla_breaches(db: Session) -> int:
    """Pass C (deferred item #4, bug #19): `sla_breached` is computed
    lazily at read-time from `created_at` -- there is no mutation event to
    hook a notification onto, since a defect crosses into breach purely by
    time passing, not by anyone editing it. Run periodically by the worker
    (app.worker) rather than at request time. `sla_breach_notified_at`
    guards against re-notifying the same breach on every poll. Returns the
    number of notifications sent, for the worker's own logging."""
    notified = 0
    tenant_ids = db.execute(select(Tenant.id).where(Tenant.status == "approved")).scalars().all()
    for tenant_id in tenant_ids:
        set_tenant_context(db, str(tenant_id))
        candidates = (
            db.execute(
                select(Defect).where(
                    Defect.tenant_id == tenant_id,
                    Defect.status.notin_(_TERMINAL_STATUSES),
                    Defect.sla_breach_notified_at.is_(None),
                    # ADR-140: archived projects are read-only and need no reminders.
                    Defect.project_id.not_in(
                        select(Project.id).where(Project.archived_at.is_not(None))
                    ),
                )
            )
            .scalars()
            .all()
        )
        # Every recipient in one query, instead of one query per defect and recipient.
        people = {d.reported_by for d in candidates} | {
            d.assigned_to for d in candidates if d.assigned_to is not None
        }
        emails = (
            {
                uid: email
                for uid, email in db.execute(select(User.id, User.email).where(User.id.in_(people)))
            }
            if people
            else {}
        )
        for defect in candidates:
            _, breached = compute_aging(defect)
            if not breached:
                continue
            recipients = {defect.reported_by}
            if defect.assigned_to is not None:
                recipients.add(defect.assigned_to)
            for recipient_id in recipients:
                if recipient_id not in emails:
                    continue
                notification_service.notify(
                    db,
                    tenant_id,
                    None,
                    recipient_id,
                    emails[recipient_id],
                    "defect_sla_breach",
                    "A defect has breached its SLA",
                    f'"{defect.title}" has exceeded its SLA budget for {defect.severity} severity.',
                    "defect",
                    defect.id,
                )
                notified += 1
            defect.sla_breach_notified_at = datetime.now(UTC)
        if candidates:
            db.commit()
    return notified
