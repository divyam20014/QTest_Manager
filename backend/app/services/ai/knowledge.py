"""Knowledge base (ADR-230): upload, extraction job, lifecycle, retrieval with citations.

Deterministic throughout: no model call. A source is a document uploaded by a person,
tenant-wide or of one project. A background job (`knowledge_extract`, main worker lane)
extracts its text into chunks. It becomes usable by agents only once someone other than
the uploader (an Admin excepted, ADR-165) approves it, and only while it is in date.
Approving a new version supersedes the one it replaces.

Retrieval is Postgres full-text search: the question's words are OR-ed (a natural question
rarely has every word in one passage) and ranked with `ts_rank_cd`, which rewards passages
holding more of them close together. Headings weigh more than body text.
"""

import hashlib
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import UploadFile
from sqlalchemy import Select, Text, cast, delete, func, literal, literal_column, or_, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import allow_archived_write, set_tenant_context
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.logging import logger
from app.core.malware_scan import scan_upload
from app.core.storage import get_storage_backend
from app.models.ai_knowledge import VALIDATION_DOC_TYPES, AIKnowledgeChunk, AIKnowledgeSource
from app.models.background_job import BackgroundJob
from app.models.identity import User
from app.models.project import Project, ProjectMember
from app.models.tenant import Tenant
from app.schemas.ai_knowledge import (
    Citation,
    KnowledgeChunkOut,
    KnowledgeHit,
    KnowledgeSourceDetailOut,
    KnowledgeSourceOut,
    KnowledgeSourceUpdate,
)
from app.services import plan_limits
from app.services.ai import extraction
from app.services.ai.caller import Caller

JOB_TYPE = "knowledge_extract"
VIEW, MANAGE, APPROVE = "ai.knowledge.view", "ai.knowledge.manage", "ai.knowledge.approve"
_MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
}
_PREVIEW_CHUNKS = 50
MAX_HITS = 20
_EXCERPT_TAG = re.compile(r"<\s*/?\s*document_excerpt[^>]*>?", re.IGNORECASE)


def _require(caller: Caller, code: str) -> None:
    if code not in caller.permissions:
        raise ForbiddenError(f"Missing permission: {code}")


def _now() -> datetime:
    return datetime.now(UTC)


def _audit(db: Session, caller: Caller, action: str, source: AIKnowledgeSource, **meta) -> None:
    record_audit_event(
        db,
        tenant_id=caller.tenant_id,
        user_id=caller.user_id,
        action=f"ai.knowledge.{action}",
        entity_type="ai_knowledge_source",
        entity_id=source.id,
        metadata={"title": source.title, "status": source.status, **meta},
    )


# --- visibility --------------------------------------------------------------------------


def _visible_projects(caller: Caller) -> Select | None:
    """Project ids the caller may see, or None for every project (FR-PROJ-002)."""
    if caller.role_code != "tester":
        return None
    return select(Project.id).where(
        Project.tenant_id == caller.tenant_id,
        or_(
            Project.owner_id == caller.user_id,
            Project.id.in_(
                select(ProjectMember.project_id).where(ProjectMember.user_id == caller.user_id)
            ),
        ),
    )


def _scope(query: Select, caller: Caller) -> Select:
    visible = _visible_projects(caller)
    if visible is None:
        return query
    return query.where(
        or_(AIKnowledgeSource.project_id.is_(None), AIKnowledgeSource.project_id.in_(visible))
    )


def _check_project(db: Session, caller: Caller, project_id: UUID) -> None:
    query = select(Project.id).where(
        Project.tenant_id == caller.tenant_id, Project.id == project_id
    )
    visible = _visible_projects(caller)
    if visible is not None:
        query = query.where(Project.id.in_(visible))
    if db.execute(query).first() is None:
        raise NotFoundError("Project not found")


def _get(db: Session, caller: Caller, source_id: UUID) -> AIKnowledgeSource:
    set_tenant_context(db, str(caller.tenant_id))
    query = _scope(
        select(AIKnowledgeSource).where(
            AIKnowledgeSource.tenant_id == caller.tenant_id, AIKnowledgeSource.id == source_id
        ),
        caller,
    )
    source = db.execute(query).scalar_one_or_none()
    if source is None:
        raise NotFoundError("Document not found")
    return source


# --- serialization -----------------------------------------------------------------------


def _can_approve(caller: Caller, source: AIKnowledgeSource) -> bool:
    return (
        APPROVE in caller.permissions
        and source.status == "draft"
        and source.doc_type not in VALIDATION_DOC_TYPES
        and source.extraction_status in ("extracted", "partial")
        and (caller.is_admin or source.uploaded_by != caller.user_id)
    )


def _to_out_many(
    db: Session, caller: Caller, sources: list[AIKnowledgeSource]
) -> list[KnowledgeSourceOut]:
    set_tenant_context(db, str(caller.tenant_id))
    if not sources:
        return []
    user_ids = {s.uploaded_by for s in sources} | {s.approved_by for s in sources if s.approved_by}
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_(user_ids))).tuples().all())
    project_ids = {s.project_id for s in sources if s.project_id}
    projects = (
        dict(
            db.execute(select(Project.id, Project.name).where(Project.id.in_(project_ids)))
            .tuples()
            .all()
        )
        if project_ids
        else {}
    )
    successors = dict(
        db.execute(
            select(AIKnowledgeSource.supersedes_id, AIKnowledgeSource.id).where(
                AIKnowledgeSource.tenant_id == caller.tenant_id,
                AIKnowledgeSource.supersedes_id.in_([s.id for s in sources]),
                AIKnowledgeSource.status.in_(("draft", "approved")),
            )
        )
        .tuples()
        .all()
    )
    return [
        KnowledgeSourceOut(
            id=s.id,
            project_id=s.project_id,
            project_name=projects.get(s.project_id) if s.project_id else None,
            title=s.title,
            doc_type=s.doc_type,  # type: ignore[arg-type]
            version_label=s.version_label,
            effective_from=s.effective_from,
            effective_to=s.effective_to,
            status=s.status,  # type: ignore[arg-type]
            supersedes_id=s.supersedes_id,
            superseded_by_id=successors.get(s.id),
            file_name=s.file_name,
            mime_type=s.mime_type,
            size_bytes=s.size_bytes,
            extraction_status=s.extraction_status,  # type: ignore[arg-type]
            extraction_error=s.extraction_error,
            page_count=s.page_count,
            unreadable_pages=list(s.unreadable_pages or []),
            chunk_count=s.chunk_count,
            char_count=s.char_count,
            uploaded_by=s.uploaded_by,
            uploaded_by_name=names.get(s.uploaded_by),
            approved_by=s.approved_by,
            approved_by_name=names.get(s.approved_by) if s.approved_by else None,
            approved_at=s.approved_at,
            retired_at=s.retired_at,
            created_at=s.created_at,
            updated_at=s.updated_at,
            can_approve=_can_approve(caller, s),
        )
        for s in sources
    ]


def to_out(db: Session, caller: Caller, source: AIKnowledgeSource) -> KnowledgeSourceOut:
    return _to_out_many(db, caller, [source])[0]


# --- upload ------------------------------------------------------------------------------


def _signature_ok(extension: str, contents: bytes) -> bool:
    if extension == ".pdf":
        return contents.startswith(b"%PDF-")
    if extension == ".docx":
        return contents.startswith(b"PK\x03\x04")
    sample = contents[:8192]
    if b"\x00" in sample:
        return False
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError as exc:
        # A multi-byte character cut at the sample's end is still text.
        return exc.start >= len(sample) - 3
    return True


def _read_upload(file: UploadFile) -> tuple[str, bytes]:
    extension = Path(file.filename or "").suffix.lower()
    if extension not in extraction.SUPPORTED_EXTENSIONS:
        raise ValidationAppError(
            f"File type '{extension or '(none)'}' cannot be added to the knowledge base. "
            f"Allowed types: {', '.join(extraction.SUPPORTED_EXTENSIONS)}"
        )
    limit = get_settings().ai_knowledge_max_bytes
    contents = file.file.read(limit + 1)
    if len(contents) > limit:
        raise ValidationAppError(f"The file exceeds the {limit // (1024 * 1024)} MB limit")
    if not contents:
        raise ValidationAppError("The file is empty")
    if not _signature_ok(extension, contents):
        raise ValidationAppError(
            f"File content does not match its extension '{extension}' "
            "(failed content-signature check)"
        )
    return extension, contents


def _safe_name(filename: str | None) -> str:
    name = Path(filename or "document").name.replace("\x00", "").replace("..", "")
    return name.lstrip("/\\")[:200] or "document"


def upload_source(
    db: Session,
    caller: Caller,
    file: UploadFile,
    *,
    title: str | None,
    doc_type: str,
    version_label: str | None,
    effective_from: date | None,
    effective_to: date | None,
    project_id: UUID | None,
    supersedes: UUID | None = None,
) -> KnowledgeSourceOut:
    _require(caller, MANAGE)
    set_tenant_context(db, str(caller.tenant_id))
    previous: AIKnowledgeSource | None = None
    if supersedes is not None:
        previous = _get(db, caller, supersedes)
        if previous.status != "approved":
            raise ConflictError("Only an approved document can get a new version")
        live = db.execute(
            select(AIKnowledgeSource.id).where(
                AIKnowledgeSource.supersedes_id == previous.id,
                AIKnowledgeSource.status.in_(("draft", "approved")),
            )
        ).first()
        if live is not None:
            raise ConflictError("This document already has a new version waiting for approval")
        project_id = previous.project_id  # a new version stays where the old one was
        doc_type = doc_type or previous.doc_type
        title = title or previous.title
    elif project_id is not None:
        _check_project(db, caller, project_id)
    if effective_from and effective_to and effective_to < effective_from:
        raise ValidationAppError("effective_to must not be before effective_from")

    extension, contents = _read_upload(file)
    plan_limits.enforce_storage_limit(db, caller.tenant_id, len(contents))
    scan_upload(contents)

    key = f"{caller.tenant_id}/knowledge/{uuid.uuid4()}_{_safe_name(file.filename)}"
    reference = get_storage_backend().save(key, contents)
    set_tenant_context(db, str(caller.tenant_id))
    source = AIKnowledgeSource(
        tenant_id=caller.tenant_id,
        project_id=project_id,
        title=(title or Path(file.filename or "document").stem)[:200],
        doc_type=doc_type,
        version_label=version_label,
        effective_from=effective_from,
        effective_to=effective_to,
        status="draft",
        supersedes_id=previous.id if previous else None,
        file_name=_safe_name(file.filename),
        mime_type=_MIME[extension],
        storage_path=reference,
        size_bytes=len(contents),
        checksum_sha256=hashlib.sha256(contents).hexdigest(),
        extraction_status="pending",
        unreadable_pages=[],
        uploaded_by=caller.user_id,
    )
    db.add(source)
    db.flush()
    _audit(
        db,
        caller,
        "uploaded",
        source,
        file_name=source.file_name,
        size_bytes=source.size_bytes,
        supersedes_id=str(previous.id) if previous else None,
    )
    out = to_out(db, caller, source)
    db.commit()
    _enqueue(db, caller, source.id)
    return out


def _enqueue(db: Session, caller: Caller, source_id: UUID) -> None:
    # The same row job_service.enqueue writes; inserted here so this module does not import
    # job_service (which imports it to run the job).
    db.add(
        BackgroundJob(
            tenant_id=caller.tenant_id,
            job_type=JOB_TYPE,
            payload={"source_id": str(source_id)},
            created_by=caller.user_id,
        )
    )
    db.commit()
    set_tenant_context(db, str(caller.tenant_id))


def reextract(db: Session, caller: Caller, source_id: UUID) -> KnowledgeSourceOut:
    _require(caller, MANAGE)
    source = _get(db, caller, source_id)
    if source.status != "draft" or source.extraction_status in ("pending", "processing"):
        raise ConflictError("Only a draft whose extraction has finished can be extracted again")
    source.extraction_status = "pending"
    source.extraction_error = None
    out = to_out(db, caller, source)
    db.commit()
    _enqueue(db, caller, source.id)
    return out


# --- extraction job ----------------------------------------------------------------------


def run_extract_job(db: Session, job: BackgroundJob) -> dict:
    """Worker entry point. The outcome is recorded on the source; the job only points at it."""
    tenant_key = str(job.tenant_id)
    set_tenant_context(db, tenant_key)
    source = db.get(AIKnowledgeSource, UUID(job.payload["source_id"]))
    if source is None or source.status != "draft":
        return {"skipped": True}
    source.extraction_status = "processing"
    db.commit()
    set_tenant_context(db, tenant_key)

    settings = get_settings()
    try:
        contents = get_storage_backend().read(source.storage_path)
        extracted = extraction.extract(
            source.file_name,
            contents,
            max_pages=settings.ai_knowledge_max_pages,
            max_unzipped=settings.ai_knowledge_docx_max_unzipped_bytes,
        )
        chunks = extraction.chunk(extracted.blocks, settings.ai_knowledge_chunk_chars)
        if not chunks:
            raise extraction.ExtractionError(
                "No text was found. A scanned document needs a text layer (OCR) first"
                if extracted.unreadable_pages
                else "No text was found in the document"
            )
    except extraction.ExtractionError as exc:
        error: str = str(exc)
        chunks, extracted = [], extraction.Extracted()
    except Exception:  # noqa: BLE001 -- recorded on the source; the worker keeps going
        logger.exception("knowledge extraction failed (source %s)", source.id)
        error = "The document could not be processed"
        chunks, extracted = [], extraction.Extracted()
    else:
        error = ""

    db.execute(delete(AIKnowledgeChunk).where(AIKnowledgeChunk.source_id == source.id))
    for c in chunks:
        db.add(
            AIKnowledgeChunk(
                tenant_id=source.tenant_id,
                source_id=source.id,
                seq=c.seq,
                page=c.page,
                section=c.section,
                text=c.text,
                char_count=len(c.text),
            )
        )
    source.page_count = extracted.page_count
    source.unreadable_pages = extracted.unreadable_pages
    source.chunk_count = len(chunks)
    source.char_count = sum(len(c.text) for c in chunks)
    if error:
        source.extraction_status, source.extraction_error = "failed", error
    else:
        source.extraction_status = "partial" if extracted.unreadable_pages else "extracted"
        source.extraction_error = None
    record_audit_event(
        db,
        tenant_id=source.tenant_id,
        user_id=job.created_by,
        action="ai.knowledge.extracted",
        entity_type="ai_knowledge_source",
        entity_id=source.id,
        metadata={
            "extraction_status": source.extraction_status,
            "chunks": source.chunk_count,
            "pages": source.page_count,
            "unreadable_pages": len(source.unreadable_pages),
        },
    )
    db.commit()
    set_tenant_context(db, tenant_key)
    return {"source_id": str(source.id), "extraction_status": source.extraction_status}


# --- lifecycle ---------------------------------------------------------------------------


def update_source(
    db: Session, caller: Caller, source_id: UUID, data: KnowledgeSourceUpdate
) -> KnowledgeSourceOut:
    _require(caller, MANAGE)
    source = _get(db, caller, source_id)
    if source.status != "draft":
        raise ConflictError("Only a draft can be edited; upload a new version instead")
    changes = data.model_dump(exclude_unset=True)
    for name in ("title", "doc_type"):
        if name in changes and changes[name] is None:
            raise ValidationAppError(f"{name} cannot be empty")
    for name, value in changes.items():
        setattr(source, name, value)
    if (
        source.effective_from
        and source.effective_to
        and source.effective_to < source.effective_from
    ):
        raise ValidationAppError("effective_to must not be before effective_from")
    _audit(db, caller, "updated", source, fields=sorted(changes))
    out = to_out(db, caller, source)
    db.commit()
    return out


def approve_source(db: Session, caller: Caller, source_id: UUID) -> KnowledgeSourceOut:
    _require(caller, APPROVE)
    source = _get(db, caller, source_id)
    if source.status != "draft":
        raise ConflictError("Only a draft can be approved")
    if source.doc_type in VALIDATION_DOC_TYPES:
        raise ConflictError(
            "A document to validate is evidence, not knowledge, so it is never approved"
        )
    if source.extraction_status not in ("extracted", "partial"):
        raise ConflictError("The text must be extracted before the document can be approved")
    if source.uploaded_by == caller.user_id and not caller.is_admin:
        raise ForbiddenError("You cannot approve a document you uploaded")
    source.status = "approved"
    source.approved_by = caller.user_id
    source.approved_at = _now()
    if source.supersedes_id:
        previous = db.get(AIKnowledgeSource, source.supersedes_id)
        if previous is not None and previous.status == "approved":
            previous.status = "superseded"
            _audit(db, caller, "superseded", previous, superseded_by=str(source.id))
    _audit(db, caller, "approved", source)
    out = to_out(db, caller, source)
    db.commit()
    return out


def retire_source(db: Session, caller: Caller, source_id: UUID) -> KnowledgeSourceOut:
    _require(caller, MANAGE)
    source = _get(db, caller, source_id)
    if source.status != "approved":
        raise ConflictError("Only an approved document can be retired")
    source.status = "retired"
    source.retired_at = _now()
    _audit(db, caller, "retired", source)
    out = to_out(db, caller, source)
    db.commit()
    return out


def delete_source(db: Session, caller: Caller, source_id: UUID) -> None:
    _require(caller, MANAGE)
    source = _get(db, caller, source_id)
    if source.status != "draft":
        raise ConflictError("Only a draft can be deleted; retire an approved document instead")
    if source.extraction_status in ("pending", "processing"):
        raise ConflictError("Wait for the extraction to finish before deleting")
    reference = source.storage_path
    _audit(db, caller, "deleted", source, file_name=source.file_name)
    db.delete(source)
    db.commit()
    try:
        get_storage_backend().delete(reference)
    except Exception:  # noqa: BLE001 -- the row is gone; a leftover file is only storage
        logger.warning("could not delete knowledge file %s", reference)


def purge_validation_documents(db: Session, batch: int = 200) -> int:
    """Retention (ADR-234): documents uploaded only to be validated hold customer data and are
    never searched. Those older than ai_validation_doc_retention_days are deleted with their
    text and stored file. A document still being read is skipped. Saved check results stay
    (they are run results, kept by run retention)."""
    days = get_settings().ai_validation_doc_retention_days
    if days <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(days=days)
    purged = 0
    tenant_ids = db.execute(select(Tenant.id)).scalars().all()
    for tenant_id in tenant_ids:
        set_tenant_context(db, str(tenant_id))
        rows = db.execute(
            select(AIKnowledgeSource.id, AIKnowledgeSource.storage_path)
            .where(
                AIKnowledgeSource.tenant_id == tenant_id,
                AIKnowledgeSource.doc_type.in_(VALIDATION_DOC_TYPES),
                AIKnowledgeSource.created_at < cutoff,
                AIKnowledgeSource.extraction_status.notin_(("pending", "processing")),
            )
            .limit(batch)
        ).all()
        if not rows:
            db.rollback()
            continue
        # Customer data must go even from an archived project: the one retention purge the
        # archive guard lets through (ADR-234, like erasure).
        allow_archived_write(db)
        db.execute(delete(AIKnowledgeSource).where(AIKnowledgeSource.id.in_([r[0] for r in rows])))
        record_audit_event(
            db,
            tenant_id=tenant_id,
            user_id=None,
            action="ai.knowledge.purged",
            entity_type="tenant",
            entity_id=tenant_id,
            metadata={"documents": len(rows), "retention_days": days},
        )
        db.commit()
        purged += len(rows)
        storage = get_storage_backend()
        for _, reference in rows:
            try:
                storage.delete(reference)
            except Exception:  # noqa: BLE001 -- the row is gone; a leftover file is only storage
                logger.warning("could not delete purged validation file %s", reference)
    return purged


# --- reads -------------------------------------------------------------------------------


def list_sources(
    db: Session,
    caller: Caller,
    *,
    status: str | None = None,
    doc_type: str | None = None,
    project_id: UUID | None = None,
    scope: str | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[KnowledgeSourceOut], int]:
    _require(caller, VIEW)
    set_tenant_context(db, str(caller.tenant_id))
    query = _scope(
        select(AIKnowledgeSource).where(AIKnowledgeSource.tenant_id == caller.tenant_id), caller
    )
    if status:
        query = query.where(AIKnowledgeSource.status == status)
    if doc_type:
        query = query.where(AIKnowledgeSource.doc_type == doc_type)
    if project_id:
        query = query.where(AIKnowledgeSource.project_id == project_id)
    elif scope == "tenant":
        query = query.where(AIKnowledgeSource.project_id.is_(None))
    if search:
        query = query.where(AIKnowledgeSource.title.ilike(f"%{search}%"))
    total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    page_size = min(max(page_size, 1), 200)
    rows = (
        db.execute(
            query.order_by(AIKnowledgeSource.created_at.desc(), AIKnowledgeSource.id)
            .limit(page_size)
            .offset((max(page, 1) - 1) * page_size)
        )
        .scalars()
        .all()
    )
    return _to_out_many(db, caller, list(rows)), total


def get_source(
    db: Session, caller: Caller, source_id: UUID, *, offset: int = 0
) -> KnowledgeSourceDetailOut:
    _require(caller, VIEW)
    source = _get(db, caller, source_id)
    chunks = db.execute(
        select(AIKnowledgeChunk)
        .where(AIKnowledgeChunk.source_id == source.id)
        .order_by(AIKnowledgeChunk.seq)
        .offset(max(offset, 0))
        .limit(_PREVIEW_CHUNKS)
    ).scalars()
    base = to_out(db, caller, source)
    return KnowledgeSourceDetailOut(
        **base.model_dump(),
        chunks=[
            KnowledgeChunkOut(
                id=c.id,
                seq=c.seq,
                page=c.page,
                section=c.section,
                text=c.text,
                char_count=c.char_count,
            )
            for c in chunks
        ],
        chunks_total=source.chunk_count,
    )


def read_for_agent(
    db: Session, caller: Caller, source_id: UUID
) -> tuple[AIKnowledgeSource, list[AIKnowledgeChunk]]:
    """ADR-231: a source with all its chunks in order, for an agent that works through the
    whole document (the BRD workflow). Same visibility as the source's own page; the
    source must have been extracted."""
    _require(caller, VIEW)
    source = _get(db, caller, source_id)
    if source.extraction_status not in ("extracted", "partial"):
        raise ConflictError("This document has no extracted text yet")
    chunks = list(
        db.execute(
            select(AIKnowledgeChunk)
            .where(AIKnowledgeChunk.source_id == source.id)
            .order_by(AIKnowledgeChunk.seq)
        )
        .scalars()
        .all()
    )
    return source, chunks


def get_source_row(db: Session, caller: Caller, source_id: UUID) -> AIKnowledgeSource:
    """ADR-232: the source row itself, with the same visibility as its page."""
    _require(caller, VIEW)
    return _get(db, caller, source_id)


def get_file(db: Session, caller: Caller, source_id: UUID) -> tuple[bytes, str, str]:
    _require(caller, VIEW)
    source = _get(db, caller, source_id)
    return get_storage_backend().read(source.storage_path), source.file_name, source.mime_type


# --- retrieval ---------------------------------------------------------------------------

_TSV: Any = literal_column("ai_knowledge_chunks.tsv")


def _or_query(question: str):
    """The question's words OR-ed: plainto_tsquery normalizes and stems them, then '&' becomes
    '|'. A question of only stop words gives an empty query (no hits)."""
    return func.replace(cast(func.plainto_tsquery("english", question), Text), "&", "|")


def search(
    db: Session,
    caller: Caller,
    question: str,
    *,
    project_id: UUID | None = None,
    doc_types: list[str] | None = None,
    exclude_doc_types: list[str] | None = None,
    as_of: date | None = None,
    limit: int = 8,
) -> list[KnowledgeHit]:
    """Approved, in-date passages that best match the question, each with its citation.

    With `project_id`, the project's own documents and the tenant-wide ones; without it,
    tenant-wide documents and those of every project the caller can see."""
    _require(caller, VIEW)
    question = (question or "").strip()[:1000]
    if not question:
        return []
    set_tenant_context(db, str(caller.tenant_id))
    if project_id is not None:
        _check_project(db, caller, project_id)
    as_of = as_of or date.today()
    tsquery_text = db.execute(select(_or_query(question))).scalar_one()
    if not tsquery_text:
        return []
    tsquery = literal(tsquery_text).cast(TSQUERY)
    rank = func.ts_rank_cd(_TSV, tsquery, 1)
    query = (
        select(AIKnowledgeChunk, AIKnowledgeSource, rank.label("rank"))
        .join(AIKnowledgeSource, AIKnowledgeSource.id == AIKnowledgeChunk.source_id)
        .where(
            AIKnowledgeChunk.tenant_id == caller.tenant_id,
            AIKnowledgeSource.status == "approved",
            # ADR-232: documents to validate are evidence with personal data, never knowledge
            AIKnowledgeSource.doc_type.notin_(VALIDATION_DOC_TYPES),
            or_(
                AIKnowledgeSource.effective_from.is_(None),
                AIKnowledgeSource.effective_from <= as_of,
            ),
            or_(AIKnowledgeSource.effective_to.is_(None), AIKnowledgeSource.effective_to >= as_of),
            _TSV.op("@@")(tsquery),
        )
    )
    if project_id is not None:
        query = query.where(
            or_(
                AIKnowledgeSource.project_id.is_(None),
                AIKnowledgeSource.project_id == project_id,
            )
        )
    else:
        query = _scope(query, caller)
    if doc_types:
        query = query.where(AIKnowledgeSource.doc_type.in_(doc_types))
    if exclude_doc_types:
        query = query.where(AIKnowledgeSource.doc_type.notin_(exclude_doc_types))
    rows = db.execute(
        query.order_by(rank.desc(), AIKnowledgeChunk.id).limit(min(max(limit, 1), MAX_HITS))
    ).all()
    return [
        KnowledgeHit(
            citation=Citation(
                source_id=source.id,
                title=source.title,
                version_label=source.version_label,
                doc_type=source.doc_type,  # type: ignore[arg-type]
                page=chunk.page,
                section=chunk.section,
                chunk_id=chunk.id,
            ),
            text=chunk.text,
            rank=float(score),
        )
        for chunk, source, score in rows
    ]


def neutralize(text: str, tag: str) -> str:
    """Removes anything that imitates the `<tag>` delimiter, so text placed inside it
    cannot close it early and speak as the instructions (ADR-230, ADR-231)."""
    pattern = re.compile(rf"<\s*/?\s*{re.escape(tag)}[^>]*>?", re.IGNORECASE)
    return pattern.sub("[tag removed]", text)


def _attr(value: Any) -> str:
    return re.sub(r"[\"<>\n\r]", " ", str(value))[:200]


def format_excerpts(hits: list[KnowledgeHit]) -> str:
    """Passages for a prompt, each inside <document_excerpt> delimiters. Text that imitates
    the delimiter is neutralized, so a document cannot close its excerpt and speak as the
    system. Whatever a passage says, it is data (shared agent rules, ADR-229)."""
    parts = []
    for i, hit in enumerate(hits, start=1):
        c = hit.citation
        body = _EXCERPT_TAG.sub("[tag removed]", hit.text)
        version = f" {c.version_label}" if c.version_label else ""
        page = f' page="{c.page}"' if c.page else ""
        parts.append(
            f'<document_excerpt ref="{i}" source="{_attr(c.title)}{_attr(version)}"{page}>\n'
            f"{body}\n</document_excerpt>"
        )
    return "\n".join(parts)
