"""The shared part of every two-phase import (preview, then commit).

Three imports follow the same shape: the standard import of test cases, defects and
requirements (`import_export_service`, ADR-120) and the repository import
(`repository_import_service`, ADR-166). Each reads a file, validates every row against the
current database, keeps what it read in an `import_sessions` row under an unguessable token,
and later commits that row. The bookkeeping of that session is the same whatever is imported,
so it lives here once:

- `store_preview`: pack the parsed rows, refuse an oversized preview, drop expired sessions,
  save the new session.
- `load_session`: find a session for its owner, in its kind, while it is still pending.
- `reset_to_pending`: after a failed commit, make the session usable again.
- `pack` / `unpack` / `purge_expired`: the payload encoding and the expiry sweep.

What is validated and inserted stays in each importer: it differs per kind. The older
`csv_import_service` (presets for TestRail, Zephyr and Jira, direct insert with no preview
session) is not part of this pipeline yet; ADR-227 says why and what is left.
"""

import gzip
import json
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.models.import_session import ImportSession

settings = get_settings()

PREVIEW_GONE = "The import preview was not found or has expired"


class _Actor(Protocol):
    @property
    def tenant_id(self) -> UUID: ...

    @property
    def user_id(self) -> UUID: ...


def pack(payload: dict[str, Any]) -> bytes:
    return gzip.compress(json.dumps(payload, separators=(",", ":")).encode("utf-8"), 3)


def unpack(blob: bytes) -> dict[str, Any]:
    return json.loads(gzip.decompress(blob).decode("utf-8"))


def purge_expired(db: Session, tenant_id: UUID) -> None:
    db.execute(
        text("DELETE FROM import_sessions WHERE tenant_id = :t AND expires_at < now()"),
        {"t": str(tenant_id)},
    )


def store_preview(
    db: Session,
    actor: _Actor,
    *,
    kind: str,
    project_id: UUID | None,
    filename: str | None,
    payload: dict[str, Any],
    counts: dict[str, int],
) -> ImportSession:
    """Save one preview. `counts` carries `rows`, `importable` and `errors`."""
    blob = pack(payload)
    if len(blob) > settings.import_session_max_bytes:
        raise ValidationAppError("The file is too large to preview; split it into smaller files")
    purge_expired(db, actor.tenant_id)
    session = ImportSession(
        tenant_id=actor.tenant_id,
        user_id=actor.user_id,
        kind=kind,
        project_id=project_id,
        filename=(filename or "")[:255] or None,
        status="pending",
        payload=blob,
        row_count=counts["rows"],
        valid_count=counts["importable"],
        error_count=counts["errors"],
        expires_at=datetime.now(UTC) + timedelta(minutes=settings.import_session_ttl_minutes),
    )
    db.add(session)
    db.commit()
    return session


def load_session(
    db: Session,
    actor: _Actor,
    kind: str,
    token: str,
    *,
    lock: bool = False,
    any_status: bool = False,
) -> ImportSession:
    """A session of this kind that belongs to the actor. Unless `any_status`, it must still be
    pending (a preview is imported once)."""
    try:
        session_id = UUID(token)
    except ValueError as exc:
        raise NotFoundError(PREVIEW_GONE) from exc
    query = select(ImportSession).where(
        ImportSession.tenant_id == actor.tenant_id,
        ImportSession.user_id == actor.user_id,
        ImportSession.kind == kind,
        ImportSession.id == session_id,
    )
    if lock:
        query = query.with_for_update()
    session = db.execute(query).scalar_one_or_none()
    if session is None or session.expires_at < datetime.now(UTC):
        raise NotFoundError(PREVIEW_GONE)
    if not any_status and session.status != "pending":
        raise ConflictError("This preview has already been imported")
    return session


def lock_session_for_job(db: Session, tenant_id: UUID, session_id: UUID) -> ImportSession:
    """The worker's view of a queued commit: by id and tenant only (the job already carries
    who asked), locked for the length of the commit."""
    session = db.execute(
        select(ImportSession)
        .where(ImportSession.tenant_id == tenant_id, ImportSession.id == session_id)
        .with_for_update()
    ).scalar_one_or_none()
    if session is None:
        raise NotFoundError(PREVIEW_GONE)
    return session


def reset_to_pending(db: Session, tenant_id: UUID, session_id: UUID) -> None:
    """After a failed commit: the transaction was rolled back (which also clears the tenant
    setting), so set it again, then let the person retry the same preview."""
    set_tenant_context(db, str(tenant_id))
    db.execute(
        text("UPDATE import_sessions SET status = 'pending' WHERE id = :i AND tenant_id = :t"),
        {"i": str(session_id), "t": str(tenant_id)},
    )
    db.commit()
