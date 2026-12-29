"""AI knowledge base and insurance rule routes (ADR-230).

Every route checks its organization-level permission here; the services check it again,
plus project access for project documents and maker-checker for approvals.
"""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from sqlalchemy.orm import Session

from app.api.attachments import _content_disposition
from app.core.auth import SessionContext, require_permission
from app.core.db import get_db
from app.core.rate_limit import limiter
from app.core.responses import envelope
from app.schemas.ai_knowledge import (
    ConditionCheckRequest,
    DecisionRequest,
    DocType,
    EvaluateRequest,
    FactsRequest,
    KnowledgeSourceUpdate,
    RuleCreate,
    RuleUpdate,
    RuleVersionDraft,
)
from app.services.ai import knowledge, rules
from app.services.ai.caller import from_context

router = APIRouter(tags=["ai-knowledge"])


def _dump(model) -> dict:
    return envelope(model.model_dump(mode="json"))


# --- knowledge ---------------------------------------------------------------------------


@router.get("/ai/knowledge/sources")
def list_sources(
    status: Literal["draft", "approved", "superseded", "retired"] | None = Query(default=None),
    doc_type: DocType | None = Query(default=None),
    project_id: UUID | None = Query(default=None),
    scope: Literal["tenant"] | None = Query(default=None),
    search: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    ctx: SessionContext = Depends(require_permission("ai.knowledge.view")),
    db: Session = Depends(get_db),
) -> dict:
    """`scope=tenant`: only organization-wide documents."""
    items, total = knowledge.list_sources(
        db,
        from_context(ctx),
        status=status,
        doc_type=doc_type,
        project_id=project_id,
        scope=scope,
        search=search,
        page=page,
        page_size=page_size,
    )
    return envelope({"items": [i.model_dump(mode="json") for i in items], "total": total})


@router.post("/ai/knowledge/sources", status_code=201)
@limiter.limit("20/minute")
def upload_source(
    request: Request,
    file: UploadFile = File(...),
    doc_type: DocType = Form(...),
    title: str | None = Form(default=None, max_length=200),
    version_label: str | None = Form(default=None, max_length=50),
    effective_from: date | None = Form(default=None),
    effective_to: date | None = Form(default=None),
    project_id: UUID | None = Form(default=None),
    ctx: SessionContext = Depends(require_permission("ai.knowledge.manage")),
    db: Session = Depends(get_db),
) -> dict:
    """Stores the file and queues text extraction; the source starts as a draft."""
    return _dump(
        knowledge.upload_source(
            db,
            from_context(ctx),
            file,
            title=title,
            doc_type=doc_type,
            version_label=version_label,
            effective_from=effective_from,
            effective_to=effective_to,
            project_id=project_id,
        )
    )


@router.get("/ai/knowledge/search")
def search_knowledge(
    q: str = Query(min_length=1, max_length=1000),
    project_id: UUID | None = Query(default=None),
    doc_type: list[DocType] | None = Query(default=None),
    as_of: date | None = Query(default=None),
    limit: int = Query(default=8, ge=1, le=knowledge.MAX_HITS),
    ctx: SessionContext = Depends(require_permission("ai.knowledge.view")),
    db: Session = Depends(get_db),
) -> dict:
    """Passages from approved, in-date documents, best match first, with citations."""
    hits = knowledge.search(
        db,
        from_context(ctx),
        q,
        project_id=project_id,
        doc_types=list(doc_type) if doc_type else None,
        as_of=as_of,
        limit=limit,
    )
    return envelope([h.model_dump(mode="json") for h in hits])


@router.get("/ai/knowledge/sources/{knowledge_source_id}")
def get_source(
    knowledge_source_id: UUID,
    offset: int = Query(default=0, ge=0),
    ctx: SessionContext = Depends(require_permission("ai.knowledge.view")),
    db: Session = Depends(get_db),
) -> dict:
    """The source and up to 50 of its chunks from `offset`."""
    return _dump(knowledge.get_source(db, from_context(ctx), knowledge_source_id, offset=offset))


@router.get("/ai/knowledge/sources/{knowledge_source_id}/file")
def download_source(
    knowledge_source_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.knowledge.view")),
    db: Session = Depends(get_db),
) -> Response:
    contents, file_name, mime_type = knowledge.get_file(db, from_context(ctx), knowledge_source_id)
    return Response(
        content=contents,
        media_type=mime_type,
        headers={
            "Content-Disposition": _content_disposition(file_name),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch("/ai/knowledge/sources/{knowledge_source_id}")
def update_source(
    knowledge_source_id: UUID,
    data: KnowledgeSourceUpdate,
    ctx: SessionContext = Depends(require_permission("ai.knowledge.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(knowledge.update_source(db, from_context(ctx), knowledge_source_id, data))


@router.delete("/ai/knowledge/sources/{knowledge_source_id}", status_code=204)
def delete_source(
    knowledge_source_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.knowledge.manage")),
    db: Session = Depends(get_db),
) -> Response:
    knowledge.delete_source(db, from_context(ctx), knowledge_source_id)
    return Response(status_code=204)


@router.post("/ai/knowledge/sources/{knowledge_source_id}/versions", status_code=201)
@limiter.limit("20/minute")
def upload_new_version(
    request: Request,
    knowledge_source_id: UUID,
    file: UploadFile = File(...),
    title: str | None = Form(default=None, max_length=200),
    version_label: str | None = Form(default=None, max_length=50),
    effective_from: date | None = Form(default=None),
    effective_to: date | None = Form(default=None),
    ctx: SessionContext = Depends(require_permission("ai.knowledge.manage")),
    db: Session = Depends(get_db),
) -> dict:
    """A new version of an approved document. Approving it supersedes the old one."""
    return _dump(
        knowledge.upload_source(
            db,
            from_context(ctx),
            file,
            title=title,
            doc_type="",
            version_label=version_label,
            effective_from=effective_from,
            effective_to=effective_to,
            project_id=None,
            supersedes=knowledge_source_id,
        )
    )


@router.post("/ai/knowledge/sources/{knowledge_source_id}/reextract")
def reextract_source(
    knowledge_source_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.knowledge.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(knowledge.reextract(db, from_context(ctx), knowledge_source_id))


@router.post("/ai/knowledge/sources/{knowledge_source_id}/approve")
def approve_source(
    knowledge_source_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.knowledge.approve")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(knowledge.approve_source(db, from_context(ctx), knowledge_source_id))


@router.post("/ai/knowledge/sources/{knowledge_source_id}/retire")
def retire_source(
    knowledge_source_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.knowledge.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(knowledge.retire_source(db, from_context(ctx), knowledge_source_id))


# --- insurance rules ---------------------------------------------------------------------
# Fixed paths come before /ai/rules/{insurance_rule_id}.


@router.get("/ai/rules/facts")
def suggested_facts(
    ctx: SessionContext = Depends(require_permission("ai.rules.view")),
) -> dict:
    return envelope([f.model_dump() for f in rules.suggested_facts()])


@router.post("/ai/rules/check-condition")
def check_condition(
    data: ConditionCheckRequest,
    ctx: SessionContext = Depends(require_permission("ai.rules.view")),
) -> dict:
    """Validates a condition tree and returns its readable form (the editor's live check)."""
    return _dump(rules.check_condition(data.condition))


@router.post("/ai/rules/evaluate")
def evaluate_rules(
    data: EvaluateRequest,
    ctx: SessionContext = Depends(require_permission("ai.rules.view")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(
        rules.evaluate(
            db,
            from_context(ctx),
            data.facts,
            as_of=data.as_of,
            rule_keys=data.rule_keys,
            category=data.category,
        )
    )


@router.get("/ai/rules")
def list_rules(
    category: str | None = Query(default=None, max_length=30),
    search: str | None = Query(default=None, max_length=200),
    awaiting_approval: bool = Query(default=False),
    ctx: SessionContext = Depends(require_permission("ai.rules.view")),
    db: Session = Depends(get_db),
) -> dict:
    items = rules.list_rules(
        db,
        from_context(ctx),
        category=category,
        search=search,
        awaiting_approval=awaiting_approval,
    )
    return envelope([i.model_dump(mode="json") for i in items])


@router.post("/ai/rules", status_code=201)
def create_rule(
    data: RuleCreate,
    ctx: SessionContext = Depends(require_permission("ai.rules.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(rules.create_rule(db, from_context(ctx), data))


@router.get("/ai/rules/{insurance_rule_id}")
def get_rule(
    insurance_rule_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.rules.view")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(rules.get_rule(db, from_context(ctx), insurance_rule_id))


@router.patch("/ai/rules/{insurance_rule_id}")
def update_rule(
    insurance_rule_id: UUID,
    data: RuleUpdate,
    ctx: SessionContext = Depends(require_permission("ai.rules.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(rules.update_rule(db, from_context(ctx), insurance_rule_id, data))


@router.post("/ai/rules/{insurance_rule_id}/versions", status_code=201)
def create_version(
    insurance_rule_id: UUID,
    data: RuleVersionDraft,
    ctx: SessionContext = Depends(require_permission("ai.rules.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(rules.create_version(db, from_context(ctx), insurance_rule_id, data))


@router.put("/ai/rules/{insurance_rule_id}/versions/{rule_version_id}")
def update_version(
    insurance_rule_id: UUID,
    rule_version_id: UUID,
    data: RuleVersionDraft,
    ctx: SessionContext = Depends(require_permission("ai.rules.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(
        rules.update_version(db, from_context(ctx), insurance_rule_id, rule_version_id, data)
    )


@router.delete("/ai/rules/{insurance_rule_id}/versions/{rule_version_id}", status_code=204)
def delete_version(
    insurance_rule_id: UUID,
    rule_version_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.rules.manage")),
    db: Session = Depends(get_db),
) -> Response:
    rules.delete_version(db, from_context(ctx), insurance_rule_id, rule_version_id)
    return Response(status_code=204)


@router.post("/ai/rules/{insurance_rule_id}/versions/{rule_version_id}/submit")
def submit_version(
    insurance_rule_id: UUID,
    rule_version_id: UUID,
    ctx: SessionContext = Depends(require_permission("ai.rules.manage")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(rules.submit_version(db, from_context(ctx), insurance_rule_id, rule_version_id))


@router.post("/ai/rules/{insurance_rule_id}/versions/{rule_version_id}/approve")
def approve_version(
    insurance_rule_id: UUID,
    rule_version_id: UUID,
    data: DecisionRequest | None = None,
    ctx: SessionContext = Depends(require_permission("ai.rules.approve")),
    db: Session = Depends(get_db),
) -> dict:
    note = data.note if data else None
    return _dump(
        rules.approve_version(db, from_context(ctx), insurance_rule_id, rule_version_id, note)
    )


@router.post("/ai/rules/{insurance_rule_id}/versions/{rule_version_id}/reject")
def reject_version(
    insurance_rule_id: UUID,
    rule_version_id: UUID,
    data: DecisionRequest,
    ctx: SessionContext = Depends(require_permission("ai.rules.approve")),
    db: Session = Depends(get_db),
) -> dict:
    return _dump(
        rules.reject_version(db, from_context(ctx), insurance_rule_id, rule_version_id, data.note)
    )


@router.post("/ai/rules/{insurance_rule_id}/versions/{rule_version_id}/retire")
def retire_version(
    insurance_rule_id: UUID,
    rule_version_id: UUID,
    data: DecisionRequest | None = None,
    ctx: SessionContext = Depends(require_permission("ai.rules.approve")),
    db: Session = Depends(get_db),
) -> dict:
    note = data.note if data else None
    return _dump(
        rules.retire_version(db, from_context(ctx), insurance_rule_id, rule_version_id, note)
    )


@router.post("/ai/rules/{insurance_rule_id}/versions/{rule_version_id}/test")
def try_version(
    insurance_rule_id: UUID,
    rule_version_id: UUID,
    data: FactsRequest,
    ctx: SessionContext = Depends(require_permission("ai.rules.view")),
    db: Session = Depends(get_db),
) -> dict:
    """Evaluates one version (any status) against sample facts. Nothing is stored."""
    return _dump(
        rules.try_version(db, from_context(ctx), insurance_rule_id, rule_version_id, data.facts)
    )
