import copy
import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import event as sa_event
from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session

from app.models.audit import AuditLog

GENESIS_HASH = "0" * 64

# ADR-186: events worth a human's attention. Each one is also logged as a WARNING on the
# "security.audit" logger once it is really written, so an operator can route that logger to
# email, chat or a SIEM without reading the whole audit trail.
SENSITIVE_ACTIONS = frozenset(
    {
        "auth.sessions_revoked_others",
        "role.created",
        "role.updated",
        "role.deactivated",
        "tenant.service_token_created",
        "tenant.service_token_revoked",
        "tenant.ip_allowlist_cleared_by_platform_admin",
        "tenant.data_region_changed",
        "tenant.export_requested",
        "tenant.export_downloaded",
        "tenant.status_changed",
        "user.erased",
        "user.password_reset",
    }
)
security_log = logging.getLogger("security.audit")


def _canonical(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


_PENDING_KEY = "pending_audit_events"


@dataclass
class _PendingEvent:
    tenant_id: UUID
    user_id: UUID | None
    action: str
    entity_type: str
    entity_id: UUID
    metadata: dict | None
    platform_admin_id: UUID | None
    service_token_id: UUID | None
    # The savepoints open when the event was recorded, so a rolled-back savepoint can
    # drop the events that belonged to it.
    savepoints: list[Any]


def record_audit_event(
    db: Session,
    *,
    tenant_id: UUID,
    user_id: UUID | None,
    action: str,
    entity_type: str,
    entity_id: UUID,
    metadata: dict | None = None,
    platform_admin_id: UUID | None = None,
    service_token_id: UUID | None = None,
) -> None:
    """Append-only, hash-chained audit entry (ADR-006).

    The event is queued on the session and written just before the transaction commits
    (`_write_pending_events`). Chaining needs the tenant's advisory lock (ADR-016), and a
    lock taken here would be held for the rest of the request, so every write in a
    tenant waited behind the previous one's whole transaction (52 ms mean wait at 20
    users); taken at commit it is held for a head read, the inserts and the commit.
    An event whose transaction (or savepoint) rolls back is never written, exactly as
    before."""
    savepoints: list[Any] = []
    # `get_transaction()` is the root; the innermost open savepoint is `get_nested_transaction()`.
    tx = db.get_nested_transaction()
    while tx is not None:
        if tx.nested:
            savepoints.append(tx)
        tx = tx.parent
    db.info.setdefault(_PENDING_KEY, []).append(
        _PendingEvent(
            tenant_id=tenant_id,
            user_id=user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            metadata=copy.deepcopy(metadata),
            platform_admin_id=platform_admin_id,
            service_token_id=service_token_id,
            savepoints=savepoints,
        )
    )


def _write_pending_events(session: Session) -> None:
    """`before_commit`: chain and insert the events queued by `record_audit_event`.

    The chain order must equal the order `verify_chain` re-walks: (created_at, id).
    `id` is a random UUID, so it can only break a tie arbitrarily -- and the Python
    clock ticks coarsely on some platforms (about 1-16 ms on Windows), so back-to-back
    events can get the same timestamp. A tied pair was then chained in write order but
    re-walked in random-UUID order, which looked like tampering on an untouched log. So
    under the advisory lock each event is stamped strictly later than the chain head
    and than the event before it, whatever the clock says (this also covers a clock
    that steps backwards)."""
    pending: list[_PendingEvent] | None = session.info.pop(_PENDING_KEY, None)
    if not pending:
        return
    # Rows the events refer to (the acting user, a tenant created in this transaction)
    # must exist before the audit rows are inserted.
    session.flush()
    by_tenant: dict[UUID, list[_PendingEvent]] = {}
    for event in pending:
        by_tenant.setdefault(event.tenant_id, []).append(event)
    table = AuditLog.__table__  # type: ignore[attr-defined]
    for tenant_id, events in by_tenant.items():
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:tenant_id))"),
            {"tenant_id": str(tenant_id)},
        )
        head = session.execute(
            select(AuditLog.record_hash, AuditLog.created_at)
            .where(AuditLog.tenant_id == tenant_id)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(1)
        ).first()
        prev_hash = head.record_hash if head else GENESIS_HASH
        last_at = head.created_at if head else None
        rows: list[dict] = []
        for event in events:
            created_at = datetime.now(UTC)
            if last_at is not None and created_at <= last_at:
                created_at = last_at + timedelta(microseconds=1)
            payload = {
                "tenant_id": str(tenant_id),
                "user_id": str(event.user_id) if event.user_id else None,
                "platform_admin_id": (
                    str(event.platform_admin_id) if event.platform_admin_id else None
                ),
                "service_token_id": (
                    str(event.service_token_id) if event.service_token_id else None
                ),
                "action": event.action,
                "entity_type": event.entity_type,
                "entity_id": str(event.entity_id),
                "metadata": event.metadata,
                "created_at": created_at.isoformat(),
                "prev_hash": prev_hash,
            }
            record_hash = hashlib.sha256(_canonical(payload).encode()).hexdigest()
            rows.append(
                {
                    "tenant_id": tenant_id,
                    "user_id": event.user_id,
                    "platform_admin_id": event.platform_admin_id,
                    "service_token_id": event.service_token_id,
                    "action": event.action,
                    "entity_type": event.entity_type,
                    "entity_id": event.entity_id,
                    "metadata": event.metadata,
                    "prev_hash": prev_hash,
                    "record_hash": record_hash,
                    "created_at": created_at,
                }
            )
            prev_hash = record_hash
            last_at = created_at
        session.execute(insert(table), rows)  # type: ignore[arg-type]
        for row in rows:
            if row["action"] in SENSITIVE_ACTIONS:
                security_log.warning(
                    "sensitive audit event",
                    extra={
                        "audit_action": row["action"],
                        "tenant_id": str(row["tenant_id"]),
                        "user_id": str(row["user_id"]) if row["user_id"] else None,
                        "entity_type": row["entity_type"],
                        "entity_id": str(row["entity_id"]),
                    },
                )


def _drop_rolled_back_events(session: Session, previous_transaction: Any) -> None:
    """`after_soft_rollback`: a full rollback discards every queued event, a savepoint
    rollback the ones recorded inside it."""
    pending: list[_PendingEvent] | None = session.info.get(_PENDING_KEY)
    if not pending:
        return
    if previous_transaction.parent is None:
        session.info.pop(_PENDING_KEY, None)
        return
    pending[:] = [e for e in pending if previous_transaction not in e.savepoints]


sa_event.listen(Session, "before_commit", _write_pending_events)
sa_event.listen(Session, "after_soft_rollback", _drop_rolled_back_events)


def record_audit_events_bulk(
    db: Session,
    *,
    tenant_id: UUID,
    user_id: UUID | None,
    events: list[tuple[str, str, UUID, dict | None]],
) -> int:
    """Append many events `(action, entity_type, entity_id, metadata)` to the hash chain in
    one go (ADR-120: an import writes one compact event per created record). Same chain
    rules as `record_audit_event` -- advisory lock, strictly increasing timestamps, each
    hash covering the previous one -- but the head is read once and the rows are inserted
    in batches, so 5,000 events cost a handful of statements instead of 10,000."""
    if not events:
        return 0
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:tenant_id))"), {"tenant_id": str(tenant_id)}
    )
    head = db.execute(
        select(AuditLog.record_hash, AuditLog.created_at)
        .where(AuditLog.tenant_id == tenant_id)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(1)
    ).first()
    prev_hash = head.record_hash if head else GENESIS_HASH
    created_at = datetime.now(UTC)
    if head is not None and created_at <= head.created_at:
        created_at = head.created_at + timedelta(microseconds=1)

    rows: list[dict] = []
    for action, entity_type, entity_id, metadata in events:
        payload = {
            "tenant_id": str(tenant_id),
            "user_id": str(user_id) if user_id else None,
            "platform_admin_id": None,
            "service_token_id": None,
            "action": action,
            "entity_type": entity_type,
            "entity_id": str(entity_id),
            "metadata": metadata,
            "created_at": created_at.isoformat(),
            "prev_hash": prev_hash,
        }
        record_hash = hashlib.sha256(_canonical(payload).encode()).hexdigest()
        rows.append(
            {
                "tenant_id": tenant_id,
                "user_id": user_id,
                "platform_admin_id": None,
                "service_token_id": None,
                "action": action,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "metadata": metadata,
                "prev_hash": prev_hash,
                "record_hash": record_hash,
                "created_at": created_at,
            }
        )
        prev_hash = record_hash
        created_at = created_at + timedelta(microseconds=1)

    table = AuditLog.__table__  # type: ignore[attr-defined]
    for start in range(0, len(rows), 1000):
        db.execute(insert(table), rows[start : start + 1000])  # type: ignore[arg-type]
    return len(rows)
