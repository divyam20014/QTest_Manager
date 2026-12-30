"""Policy Document Validation agent (ADR-232): field-level checks of generated documents.

Each document is read by label first (`insurance_fields`). Only fields the labels missed,
on documents whose every page has text, are offered to the model, a few pages at a time and
within `AI_DOCUMENT_MODEL_CALLS` calls per run. A value the model gives is used only when
its quote is found on that page and the value is in the quote; a model value that differs
from the reference is never a mismatch on its own, only `requires_manual_review`.

Missing and unreadable are kept apart: a field not found on a document with unreadable
pages is `unable_to_extract`, never `missing_in_document`.
"""

from typing import Any

from app.core.ai import prompts
from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.models.ai_knowledge import VALIDATION_DOC_TYPES
from app.services.ai import insurance_fields as F
from app.services.ai.model_choice import max_tokens_for
from app.services.ai.runtime import RunContext

_BATCH_CHARS = 2400
_DELIMITER = "</document>"
HIGH = "High: found next to its label on the page"
MEDIUM = "Medium: found by the AI; its quote was checked against the page"


def _neutralize(text: str) -> str:
    return text.replace(_DELIMITER, "</ document>").replace("<document>", "< document>")


def _applies(key: str, reference: dict, not_applicable: set[str]) -> tuple[bool, str | None]:
    if key in not_applicable:
        return False, "Marked as not applicable for this check"
    given, value = F.reference_value(reference, key)
    if given and isinstance(value, str) and value.strip().lower() in F.NOT_APPLICABLE_WORDS:
        return False, "The reference says it does not apply"
    if key.startswith("appointee."):
        known, age = F.reference_value(reference, "nominee.age")
        number = F.normalize("number", age) if known else None
        if number is not None and number >= 18:
            return False, "An appointee is needed only for a nominee under 18"
    return True, None


def _row(field: F.FieldDef, doc: Any, role: str, result: str, **extra: Any) -> dict[str, Any]:
    return {
        "field": field.key,
        "label": field.label,
        "group": field.group,
        "source_id": str(doc.source_id),
        "document": doc.title,
        "role": role,
        "result": result,
        "found": None,
        "expected": None,
        "page": None,
        "evidence": None,
        "method": None,
        "confidence": None,
        "difference": None,
        "note": None,
        **extra,
    }


def _batches(doc: Any) -> list[tuple[str, list[int]]]:
    out: list[tuple[str, list[int]]] = []
    parts: list[str] = []
    pages: list[int] = []
    size = 0
    for page in doc.text.pages:
        text = "\n".join(page.lines)
        block = f"[page {page.number}]\n{_neutralize(text)}"
        if parts and size + len(block) > _BATCH_CHARS:
            out.append(("\n\n".join(parts), pages))
            parts, pages, size = [], [], 0
        parts.append(block[: _BATCH_CHARS * 2])
        pages.append(page.number)
        size += len(block)
    if parts:
        out.append(("\n\n".join(parts), pages))
    return out


_FIELDS_PER_CALL = 5


def _alnum(text: str) -> str:
    return "".join(c for c in text.casefold() if c.isalnum())


def _squash(text: str) -> str:
    return " ".join(text.casefold().split())


def _model_search(
    ctx: RunContext, doc: Any, wanted: list[F.FieldDef], budget: list[int]
) -> dict[str, F.Found]:
    """Fields the model found and the code verified, by key."""
    found: dict[str, F.Found] = {}
    rejected = 0
    for excerpt, pages in _batches(doc):
        remaining = [f for f in wanted if f.key not in found]
        # A few fields per call: the live evaluation showed nine at once overrunning the
        # output limit (ADR-232), and a long answer is slow on CPU.
        for start in range(0, len(remaining), _FIELDS_PER_CALL):
            group = [f for f in remaining[start : start + _FIELDS_PER_CALL] if f.key not in found]
            if not group or budget[0] <= 0 or ctx.turn_over():
                break
            budget[0] -= 1
            rejected += _search_group(ctx, doc, group, excerpt, pages, found)
    if rejected:
        ctx.warnings.append(
            f"'{doc.title[:80]}': {rejected} AI answer(s) were ignored because their quote "
            "was not on the page or did not contain the value."
        )
    return found


def _search_group(
    ctx: RunContext,
    doc: Any,
    group: list[F.FieldDef],
    excerpt: str,
    pages: list[int],
    found: dict[str, F.Found],
) -> int:
    """One model call for `group`; verified finds go into `found`. Returns answers rejected."""
    rejected = 0
    ctx.progress(f"Looking for {len(group)} field(s) in '{doc.title[:60]}' with the AI")
    answer = ctx.call_model(
        task="find_document_fields",
        prompt=prompts.build_field_search_prompt([(f.key, f.label) for f in group], excerpt, pages),
        contract=prompts.FieldSearchOut,
        schema=prompts.FIELD_SEARCH_SCHEMA,
        max_tokens=max_tokens_for("find_document_fields"),
    )
    for item in answer.items:
        field = F.BY_KEY.get(item.field)
        if field is None or field not in group or item.page not in pages:
            rejected += 1
            continue
        quote = item.quote.strip()
        if not quote or _squash(quote) not in _squash(doc.text.text_of(item.page)):
            rejected += 1  # not on the page: never trust it
            continue
        # The model's own value is used, and only when it is written in the quote: a quote
        # can hold two values ("from 15/06/2026 until 14/06/2027"), so parsing the quote
        # would take the first.
        value = F.parse(field.type, item.value)
        if value is None or not _alnum(item.value) or _alnum(item.value) not in _alnum(quote):
            rejected += 1
            continue
        found[field.key] = F.Found(field.key, value, item.page, quote[:300], method="model")
    return rejected


def _judge(
    field: F.FieldDef,
    doc: Any,
    role: str,
    reference: dict,
    hits: list[F.Found],
) -> dict[str, Any] | None:
    """The result for one field in one document, or None when there is nothing to report
    (no reference value and nothing found)."""
    given, raw_expected = F.reference_value(reference, field.key)
    expected = F.normalize(field.type, raw_expected) if given else None
    shown_expected = F.show(raw_expected) if given else None
    valued = [h for h in hits if h.value is not None]
    distinct: dict[Any, F.Found] = {}
    for h in valued:
        distinct.setdefault(F.normalize(field.type, h.value), h)

    if not valued:
        if hits:  # a label with nothing readable next to it
            h = hits[0]
            return _row(
                field,
                doc,
                role,
                "unable_to_extract",
                expected=shown_expected,
                page=h.page,
                evidence=h.evidence,
                method="label",
                confidence=f"Label found on page {h.page}, but no valid value next to it",
            )
        if not given or expected is None and raw_expected is None:
            return None
        if field.key not in F.ROLE_FIELDS.get(role, set()):
            return None  # not something this kind of document holds
        if doc.text.unreadable_pages:
            return _row(
                field,
                doc,
                role,
                "unable_to_extract",
                expected=shown_expected,
                confidence="Pages "
                + ", ".join(map(str, doc.text.unreadable_pages))
                + " have no readable text (a scan?); the field may be on them",
            )
        return _row(
            field,
            doc,
            role,
            "missing_in_document",
            expected=shown_expected,
            confidence="Every page was read; the field was not found",
        )

    first = next(iter(distinct.values()))
    base = {
        "found": F.show(first.value),
        "page": first.page,
        "evidence": first.evidence,
        "method": first.method,
        "confidence": HIGH if first.method == "label" else MEDIUM,
        "expected": shown_expected,
    }
    if len(distinct) > 1:
        values = "; ".join(f"{F.show(h.value)} (page {h.page})" for h in distinct.values())
        return _row(
            field,
            doc,
            role,
            "requires_manual_review",
            **base,
            note=f"The document gives {len(distinct)} different values: {values}",
        )
    if not given:
        return _row(field, doc, role, "missing_in_source", **base)
    if expected is None:
        return _row(
            field,
            doc,
            role,
            "requires_manual_review",
            **base,
            note=f"The reference value could not be read as a {field.type}",
        )
    found_norm = next(iter(distinct))
    verdict = F.compare(field.type, found_norm, expected)
    result = verdict.result
    note = None
    if result == "mismatch" and first.method == "model":
        result = "requires_manual_review"
        note = "Found by the AI and different from the reference: check the page by hand"
    return _row(field, doc, role, result, **base, difference=verdict.difference, note=note)


def validate_policy_document(ctx: RunContext) -> tuple[str, dict]:
    data = ctx.execution.input
    reference: dict = data.get("reference") or {}
    not_applicable = set(data.get("not_applicable") or [])
    requested = data.get("fields")
    unknown = [k for k in (requested or []) if k not in F.BY_KEY]
    unknown += [k for k in reference if k not in F.BY_KEY and "." in k]
    if unknown:
        ctx.warnings.append("Not known fields, ignored: " + ", ".join(sorted(set(unknown))))
    keys = [k for k in (requested or [f.key for f in F.FIELDS]) if k in F.BY_KEY]

    documents: list[tuple[Any, str]] = []
    for item in data["documents"]:
        ctx.progress(f"Reading document {len(documents) + 1} of {len(data['documents'])}")
        doc = ctx.use_tool("read_document_fields", source_id=item["source_id"])
        role = item.get("role") or (
            doc.doc_type if doc.doc_type in VALIDATION_DOC_TYPES else "policy_schedule"
        )
        if not item.get("role") and doc.doc_type not in VALIDATION_DOC_TYPES:
            ctx.warnings.append(
                f"'{doc.title[:80]}' is not typed as a document to validate; it was read as a "
                "policy schedule."
            )
        documents.append((doc, role))

    # Model search for fields the labels missed (reference given, expected for the role,
    # every page readable).
    use_model = bool(data.get("use_model", True))
    budget = [get_settings().ai_document_model_calls]
    model_found: dict[str, dict[str, F.Found]] = {}
    for doc, role in documents:
        if not use_model or doc.text.unreadable_pages or not doc.text.pages:
            continue
        wanted = [
            F.BY_KEY[k]
            for k in keys
            if k not in doc.found
            and F.reference_value(reference, k)[0]
            and k in F.ROLE_FIELDS.get(role, set())
            and _applies(k, reference, not_applicable)[0]
        ]
        if wanted and budget[0] > 0:
            model_found[str(doc.source_id)] = _model_search(ctx, doc, wanted, budget)
    if use_model and budget[0] <= 0:
        ctx.warnings.append(
            "The AI search stopped at its limit of "
            f"{get_settings().ai_document_model_calls} call(s); remaining fields were not "
            "searched."
        )

    rows: list[dict] = []
    for doc, role in documents:
        extra = model_found.get(str(doc.source_id), {})
        for key in keys:
            field = F.BY_KEY[key]
            applies, why = _applies(key, reference, not_applicable)
            if not applies:
                if F.reference_value(reference, key)[0] or key in doc.found:
                    rows.append(_row(field, doc, role, "not_applicable", note=why))
                continue
            hits = list(doc.found.get(key, []))
            if not hits and key in extra:
                hits = [extra[key]]
            row = _judge(field, doc, role, reference, hits)
            if row is not None:
                rows.append(row)

    # Cross-document: one field, different values in different documents.
    inconsistencies = []
    by_field: dict[str, list[dict]] = {}
    for row in rows:
        if row["found"] is not None and row["result"] != "requires_manual_review":
            by_field.setdefault(row["field"], []).append(row)
    for key, found_rows in by_field.items():
        field = F.BY_KEY[key]
        values = {F.normalize(field.type, r["found"]) for r in found_rows}
        if len(found_rows) > 1 and len(values) > 1:
            inconsistencies.append(
                {
                    "field": key,
                    "label": field.label,
                    "values": [
                        {
                            "source_id": r["source_id"],
                            "document": r["document"],
                            "page": r["page"],
                            "value": r["found"],
                        }
                        for r in found_rows
                    ],
                }
            )

    summary = {t: 0 for t in F.RESULT_TYPES}
    for row in rows:
        summary[row["result"]] += 1
    if summary["mismatch"] or summary["missing_in_document"] or inconsistencies:
        overall = "failed"
    elif summary["requires_manual_review"] or summary["unable_to_extract"]:
        # missing_in_source is information (the reference lacks the field), not a failure
        overall = "needs_review"
    else:
        overall = "passed"
    if not rows:
        overall = "needs_review"
        ctx.warnings.append(
            "Nothing could be compared: give reference values or documents that label their "
            "fields."
        )

    ctx.tenant_context()
    record_audit_event(
        ctx.db,
        tenant_id=ctx.actor.tenant_id,
        user_id=ctx.actor.user_id,
        action="ai.policy_documents_validated",
        entity_type="user",
        entity_id=ctx.actor.user_id,
        metadata={
            "execution_id": str(ctx.execution.id),
            "documents": len(documents),
            "overall": overall,
            "inconsistencies": len(inconsistencies),
            **{k: v for k, v in summary.items() if v},
        },
    )
    ctx.commit()
    status = "completed_with_warnings" if ctx.warnings else "completed"
    return status, {
        "overall": overall,
        "documents": [
            {
                "source_id": str(doc.source_id),
                "title": doc.title,
                "file_name": doc.file_name,
                "role": role,
                "pages": doc.text.page_count,
                "unreadable_pages": doc.text.unreadable_pages,
                "fields_found": len([k for k in doc.found if k in F.BY_KEY]),
            }
            for doc, role in documents
        ],
        "fields": rows,
        "inconsistencies": inconsistencies,
        "summary": summary,
        **ctx.token_fields(),
    }
