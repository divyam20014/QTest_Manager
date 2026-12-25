import hashlib
import uuid
from pathlib import Path
from uuid import UUID

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.errors import NotFoundError, ValidationAppError
from app.core.malware_scan import scan_upload
from app.core.pagination import DEFAULT_LIST_CAP
from app.core.storage import get_storage_backend
from app.models.identity import User
from app.models.test_case import Attachment
from app.schemas.attachment import AttachmentOut
from app.services import plan_limits
from app.services.owner_access import authorize_owner_access

settings = get_settings()

# test_case_version is in the owner_type CHECK constraint's headroom but
# deliberately left unwired (Phase 7, ADR-049): nothing in the product
# needs per-historical-version evidence today -- test_case already covers
# "evidence for this case," and immutable version snapshots have no
# in-progress-editing moment that would generate version-specific files.

# Screenshots and documents only (FR-TC-001/ADR-012) -- an allowlist by
# extension, since a client-supplied Content-Type header is not trustworthy
# on its own. Rejects anything else (e.g. .exe, .sh) outright.
ALLOWED_ATTACHMENT_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".bmp",
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".csv",
    ".txt",
    ".log",
}

# GAP-66 fix: the extension allowlist above only checks the *filename*,
# which is trivial to spoof (a malicious binary renamed to "photo.png"
# passes it). These are the real magic-byte signatures for every
# binary-ish type in the allowlist -- content is read and checked against
# these before being accepted, not just the extension.
_BINARY_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".bmp": (b"BM",),
    ".pdf": (b"%PDF-",),
    # Legacy OLE Compound File Binary Format (.doc/.xls).
    ".doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
    ".xls": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
    # Office Open XML (.docx/.xlsx) is a ZIP archive.
    ".docx": (b"PK\x03\x04",),
    ".xlsx": (b"PK\x03\x04",),
}
# WEBP's signature isn't a simple fixed prefix: bytes 0-3 are "RIFF", the
# next 4 are a little-endian file-size field (varies per file), and bytes
# 8-11 are "WEBP".
_WEBP_RIFF_PREFIX = b"RIFF"
_WEBP_TAG = b"WEBP"
# No reliable magic-byte signature exists for plain text formats -- these
# are instead checked for "looks like text" (no NUL bytes, valid UTF-8)
# rather than a fixed signature.
_TEXT_LIKE_EXTENSIONS = {".csv", ".txt", ".log"}


def _content_matches_extension(extension: str, contents: bytes) -> bool:
    if extension == ".webp":
        return contents[:4] == _WEBP_RIFF_PREFIX and contents[8:12] == _WEBP_TAG
    if extension in _BINARY_SIGNATURES:
        return any(contents.startswith(sig) for sig in _BINARY_SIGNATURES[extension])
    if extension in _TEXT_LIKE_EXTENSIONS:
        sample = contents[:8192]
        if b"\x00" in sample:
            return False
        try:
            sample.decode("utf-8")
            return True
        except UnicodeDecodeError:
            return False
    # Every extension in ALLOWED_ATTACHMENT_EXTENSIONS is covered above;
    # this branch should be unreachable given the allowlist check already
    # ran, but fails closed (reject) rather than open if it's ever hit.
    return False


def _to_out_many(
    db: Session, tenant_id: UUID, attachments: list[Attachment]
) -> list[AttachmentOut]:
    """Serialises attachments with the uploader names loaded in one query in total."""
    # ADR-007 addendum: re-assert tenant context before every serializer
    # query, in case this runs after a commit in the same request.
    set_tenant_context(db, str(tenant_id))
    if not attachments:
        return []
    names = {
        uid: name
        for uid, name in db.execute(
            select(User.id, User.name).where(User.id.in_({a.uploaded_by for a in attachments}))
        )
    }
    return [
        AttachmentOut(
            id=a.id,
            file_name=a.file_name,
            mime_type=a.mime_type,
            size_bytes=a.size_bytes,
            uploaded_by=a.uploaded_by,
            uploaded_by_name=names.get(a.uploaded_by),
            uploaded_at=a.uploaded_at,
        )
        for a in attachments
    ]


def _to_out(db: Session, tenant_id: UUID, attachment: Attachment) -> AttachmentOut:
    return _to_out_many(db, tenant_id, [attachment])[0]


def _storage_key(tenant_id: UUID, owner_type: str, owner_id: UUID, stored_name: str) -> str:
    return f"{tenant_id}/{owner_type}/{owner_id}/{stored_name}"


def _safe_stored_name(filename: str | None) -> str:
    """Sanitizes a client-supplied filename before it is ever used to build
    a storage key/path. ``Path(...).name`` strips directory components and
    leading slashes (defeats ``../../etc/...``-style traversal); stripping
    any residual ``..`` and NUL bytes is defense in depth for edge cases
    (e.g. a filename that is literally ``".."``). The UUID prefix already
    added by the caller is the actual uniqueness guarantee -- this function
    only has to guarantee the result can never escape the owner's directory
    or contain a path separator."""
    name = Path(filename or "upload").name.replace("\x00", "")
    name = name.replace("..", "")
    name = name.lstrip("/\\")
    return name or "upload"


def list_attachments(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    owner_type: str,
    owner_id: UUID,
    limit: int = DEFAULT_LIST_CAP,
) -> list[AttachmentOut]:
    """The newest `limit` attachments, newest first."""
    authorize_owner_access(db, tenant_id, role_code, user_id, owner_type, owner_id)
    set_tenant_context(db, str(tenant_id))
    rows = db.execute(
        select(Attachment)
        .where(
            Attachment.tenant_id == tenant_id,
            Attachment.owner_type == owner_type,
            Attachment.owner_id == owner_id,
        )
        .order_by(Attachment.uploaded_at.desc())
        .limit(limit)
    ).scalars()
    return _to_out_many(db, tenant_id, list(rows))


def upload_attachment(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    owner_type: str,
    owner_id: UUID,
    file: UploadFile,
) -> AttachmentOut:
    authorize_owner_access(db, tenant_id, role_code, user_id, owner_type, owner_id)

    extension = Path(file.filename or "").suffix.lower()
    if extension not in ALLOWED_ATTACHMENT_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_ATTACHMENT_EXTENSIONS))
        raise ValidationAppError(
            f"File type '{extension or '(none)'}' is not allowed. Allowed types: {allowed}"
        )

    contents = file.file.read(settings.attachment_max_bytes + 1)
    if len(contents) > settings.attachment_max_bytes:
        raise ValidationAppError(
            f"Attachment exceeds the {settings.attachment_max_bytes // (1024 * 1024)}MB limit"
        )
    if not contents:
        raise ValidationAppError("Attachment file is empty")

    plan_limits.enforce_storage_limit(db, tenant_id, len(contents))

    if not _content_matches_extension(extension, contents):
        raise ValidationAppError(
            f"File content does not match its extension '{extension}' "
            "(failed content-signature check)"
        )

    scan_upload(contents)

    checksum = hashlib.sha256(contents).hexdigest()
    stored_name = f"{uuid.uuid4()}_{_safe_stored_name(file.filename)}"
    storage_key = _storage_key(tenant_id, owner_type, owner_id, stored_name)
    storage_reference = get_storage_backend().save(storage_key, contents)

    set_tenant_context(db, str(tenant_id))
    attachment = Attachment(
        tenant_id=tenant_id,
        owner_type=owner_type,
        owner_id=owner_id,
        file_name=file.filename or "upload",
        mime_type=file.content_type or "application/octet-stream",
        storage_path=storage_reference,
        size_bytes=len(contents),
        checksum_sha256=checksum,
        uploaded_by=user_id,
    )
    db.add(attachment)
    db.flush()
    _audit(db, tenant_id, user_id, "attachment_added", attachment)
    out = _to_out(db, tenant_id, attachment)
    db.commit()
    return out


def _audit(db: Session, tenant_id: UUID, user_id: UUID, verb: str, attachment: Attachment) -> None:
    """ADR-118: upload and delete are audited on the owner's history (`defect.attachment_added`,
    `test_case.attachment_removed`, ...)."""
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        action=f"{attachment.owner_type}.{verb}",
        entity_type=attachment.owner_type,
        entity_id=attachment.owner_id,
        metadata={
            "attachment_id": str(attachment.id),
            "file_name": attachment.file_name,
            "size_bytes": attachment.size_bytes,
            "changes": {
                "attachments": (
                    {"from": None, "to": attachment.file_name}
                    if verb == "attachment_added"
                    else {"from": attachment.file_name, "to": None}
                )
            },
        },
    )


def _file_still_referenced(db: Session, storage_path: str) -> bool:
    """A file copied by reference (a defect raised from an execution shares the
    execution's evidence) is only removed with its last attachment row."""
    return (
        db.execute(
            select(Attachment.id).where(Attachment.storage_path == storage_path).limit(1)
        ).first()
        is not None
    )


def _get_attachment_or_404(db: Session, tenant_id: UUID, attachment_id: UUID) -> Attachment:
    set_tenant_context(db, str(tenant_id))
    attachment = db.execute(
        select(Attachment).where(Attachment.tenant_id == tenant_id, Attachment.id == attachment_id)
    ).scalar_one_or_none()
    if attachment is None:
        raise NotFoundError("Attachment not found")
    return attachment


def get_attachment_for_download(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, attachment_id: UUID
) -> Attachment:
    attachment = _get_attachment_or_404(db, tenant_id, attachment_id)
    authorize_owner_access(
        db, tenant_id, role_code, user_id, attachment.owner_type, attachment.owner_id
    )
    return attachment


def read_attachment_bytes(attachment: Attachment) -> bytes:
    """Backend-agnostic read, for routes that can't rely on FileResponse
    streaming directly off local disk (e.g. the S3 backend)."""
    return get_storage_backend().read(attachment.storage_path)


def delete_attachments_for_owner(
    db: Session, tenant_id: UUID, owner_type: str, owner_id: UUID
) -> None:
    """Call from every hard-delete path for an attachment-capable owner
    (test_case, requirement, ...) before/alongside deleting the parent row.
    Without this, Attachment rows become orphaned (owner_type/owner_id is a
    polymorphic reference with no FK to enforce cleanup) and the underlying
    files/S3 objects leak forever, since nothing else ever reclaims them."""
    set_tenant_context(db, str(tenant_id))
    rows = (
        db.execute(
            select(Attachment).where(
                Attachment.tenant_id == tenant_id,
                Attachment.owner_type == owner_type,
                Attachment.owner_id == owner_id,
            )
        )
        .scalars()
        .all()
    )
    storage_references = [row.storage_path for row in rows]
    for row in rows:
        db.delete(row)
    db.flush()
    backend = get_storage_backend()
    for reference in storage_references:
        if not _file_still_referenced(db, reference):
            backend.delete(reference)


def delete_attachment(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, attachment_id: UUID
) -> None:
    attachment = _get_attachment_or_404(db, tenant_id, attachment_id)
    authorize_owner_access(
        db, tenant_id, role_code, user_id, attachment.owner_type, attachment.owner_id
    )
    storage_reference = attachment.storage_path
    _audit(db, tenant_id, user_id, "attachment_removed", attachment)
    db.delete(attachment)
    db.flush()
    keep_file = _file_still_referenced(db, storage_reference)
    db.commit()
    if not keep_file:
        get_storage_backend().delete(storage_reference)
