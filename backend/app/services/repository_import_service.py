"""ADR-166: import of repository test cases from Excel or CSV.

The same two phases as the standard import (ADR-120), reusing its file reader, header matching,
cell validators, session storage and job queue, with the repository's own rules:

* **Template compatibility.** The columns are the project test case template's 22 fields (so a
  file exported from a project, or from the repository, imports here) plus Domain, Product and
  Sub-product. Only Title, Priority and Steps are mandatory: a draft may be incomplete. The
  preview says which rows still lack what a review needs.
* **Column mapping.** Headers are matched automatically (labels, keys and aliases); a header
  the match missed can be mapped by hand with `column_map` and the preview run again.
* **Duplicates.** A row whose id is an existing repository test case is an *update candidate*;
  a title already used in the same place (in the repository or earlier in the file) is a
  *duplicate*. Neither is an error. At commit `update_existing` decides about the first and
  `skip_duplicates` about the second.
* **Updates need confirmation** (`update_existing`) and follow the rules of the API: nothing
  changes under review, archived or (content) when deprecated; an approved case with a content
  change gets a new version and returns to draft. An empty cell leaves the value as it is.
* **Partial import.** `skip_invalid` imports the valid rows and reports the rest;
  `all_or_nothing` imports nothing when any row is invalid.
* **History and error report.** Every commit is recorded in `repository_import_jobs`; the rows
  that were not imported, with the reason, are kept (capped) and downloadable as CSV.
* **Large files** run through the background job queue above `import_async_threshold` rows.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.audit import record_audit_events_bulk
from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.errors import (
    AppError,
    ForbiddenError,
    NotFoundError,
    ValidationAppError,
)
from app.core.field_standards import (
    AUTOMATION_STATUSES,
    CONTENT_TEXT_MAX,
    DEFAULT_AUTOMATION_STATUS,
    SHORT_TEXT_MAX,
    TEST_DATA_MAX,
)
from app.core.xlsx_report import safe_cell
from app.models.background_job import BackgroundJob
from app.models.import_session import ImportSession
from app.models.repository_io import RepositoryImportJob
from app.models.test_case import TestCase
from app.schemas.repository import RepoCaseCreate
from app.schemas.test_case import StepIn
from app.services import import_export_service as ies
from app.services import job_service
from app.services import repository_service as repo

settings = get_settings()

KIND = "repository_case"
COMMIT_JOB_TYPE = "repository_import_commit"
MODES = ies.MODES
ERRORS_CAP = 1000
NODE_NAME_MAX = 120
REVIEW_FIELDS = (
    ("module", "module"),
    ("preconditions", "preconditions"),
    ("test_data", "test data"),
    ("expected_result", "expected result"),
)
PREVIEW_COLUMNS = [
    ("action", "Action"),
    ("display_id", "Test Case ID"),
    ("title", "Title"),
    ("position", "Location"),
    ("priority", "Priority"),
    ("test_type", "Test Type"),
    ("automation_status", "Automation Status"),
    ("steps", "Test Steps"),
]


Issue = ies.Issue


@dataclass(frozen=True)
class Options:
    mode: str = "all_or_nothing"
    update_existing: bool = False
    skip_duplicates: bool = False


def _actor(actor: ies.Actor, *codes: str) -> None:
    missing = [c for c in codes if c not in actor.permissions]
    if missing:
        raise ForbiddenError(f"Missing permission: {missing[0]}")


# --- validation --------------------------------------------------------------------------------


def _existing_by_display_id(
    db: Session, tenant_id: UUID, ids: set[str]
) -> dict[str, dict[str, Any]]:
    """Every case (project or repository, deleted or not) that already holds one of the ids."""
    if not ids:
        return {}
    rows = db.execute(
        select(
            TestCase.display_id,
            TestCase.id,
            TestCase.scope,
            TestCase.status,
            TestCase.archived_at,
            TestCase.deleted_at,
        )
        .where(TestCase.tenant_id == tenant_id, TestCase.display_id.in_(sorted(ids)))
        .execution_options(include_deleted=True, include_repository=True)
    ).all()
    return {
        r.display_id: {
            "id": r.id,
            "scope": r.scope,
            "status": r.status,
            "archived": r.archived_at is not None,
            "deleted": r.deleted_at is not None,
        }
        for r in rows
    }


def _existing_titles(
    db: Session, tenant_id: UUID, titles: set[str]
) -> dict[tuple[str, UUID | None, UUID | None, UUID | None], str]:
    """(lowered title, domain, product, module) -> display id, for live repository cases."""
    if not titles:
        return {}
    rows = db.execute(
        select(
            func.lower(TestCase.title),
            TestCase.repo_domain_id,
            TestCase.repo_product_id,
            TestCase.repo_module_id,
            TestCase.display_id,
        )
        .where(
            TestCase.tenant_id == tenant_id,
            TestCase.scope == "repository",
            func.lower(TestCase.title).in_(sorted(titles)),
        )
        .execution_options(**repo._OPT)
    ).all()
    return {(r[0], r[1], r[2], r[3]): r[4] or "" for r in rows}


def _split(value: str) -> list[str]:
    return [p.strip() for p in value.replace("\\", "/").split("/") if p.strip()]


def _position(
    out: ies.RowOutcome, header: dict[str, str], cells: dict[str, str]
) -> dict[str, list[str] | str]:
    """Domain, product path and module path of a row (errors on the row when inconsistent)."""
    domain = ies._cell(cells, "domain")
    product = ies._cell(cells, "product")
    sub_product = ies._cell(cells, "sub_product")
    module_cell = ies._cell(cells, "module")
    sub_module = ies._cell(cells, "sub_module")
    modules = _split(module_cell) + _split(sub_module)
    products = ([product] if product else []) + _split(sub_product)
    if (products or modules) and not domain:
        # A file from a project has a Module but no Domain: keep it usable.
        domain = "General"
        out.warnings.append(
            Issue(header["domain"], "No Domain given: the test case goes under 'General'.")
        )
    if sub_product and not product:
        out.errors.append(Issue(header["product"], "A Sub-product needs a Product."))
    if modules and not products and domain:
        out.warnings.append(
            Issue(header["module"], "No Product given: the module goes under 'General'.")
        )
    for column, names in (
        ("domain", [domain] if domain else []),
        ("product", products),
        ("module", modules),
    ):
        for name in names:
            if len(name) > NODE_NAME_MAX:
                out.errors.append(
                    Issue(
                        header[column], f"'{name[:30]}…' is longer than {NODE_NAME_MAX} characters."
                    )
                )
    return {"domain": domain, "products": products, "modules": modules}


def validate_rows(
    db: Session,
    actor: ies.Actor,
    rows: list[tuple[int, dict[str, str]]],
    options: Options | None = None,
    *,
    present: set[str] | None = None,
) -> ies.Outcome:
    """Checks every row against the file's own rules and the current repository. `options`
    (given at commit) turns an update that cannot be applied into an error; the preview runs
    without them and shows such rows as warnings."""
    columns = ies._columns(KIND)
    header = {k: c.header for k, c in columns.items()}
    header.setdefault("sub_module", "Sub Module")
    tenant_id = actor.tenant_id
    priorities = ies._options(db, tenant_id, "test_case_priority", "Priority")
    test_types = ies._options(db, tenant_id, "test_type", "Test Type")
    severities = ies._options(db, tenant_id, "test_case_severity", "Severity")
    automation = ies._fixed("Automation Status", AUTOMATION_STATUSES)

    wanted_ids = {
        ies._cell(c, "display_id").strip().upper() for _, c in rows if ies._cell(c, "display_id")
    }
    existing = _existing_by_display_id(db, tenant_id, wanted_ids)
    wanted_titles = {
        ies.clean_plain(ies._cell(c, "title")).lower() for _, c in rows if ies._cell(c, "title")
    }
    titles_in_repo = _existing_titles(db, tenant_id, wanted_titles)
    position_cache: dict[tuple, tuple[tuple[UUID | None, ...], list[str]]] = {}

    seen_ids: dict[str, int] = {}
    seen_titles: dict[tuple, int] = {}
    results: list[ies.RowOutcome] = []
    to_create: list[str] = []

    for number, cells in rows:
        out = ies.RowOutcome(number)
        plan = out.plan
        plan["display_seq"] = None
        plan["update_id"] = None
        plan["update_block"] = None
        plan["duplicate_of"] = None

        title = ies._title(out, header["title"], ies._cell(cells, "title"))
        plan["title"] = title
        plan["priority"] = ies._enum(
            out, header["priority"], ies._cell(cells, "priority"), priorities, required=True
        )
        plan["test_type"] = ies._enum(
            out, header["test_type"], ies._cell(cells, "test_type"), test_types, required=False
        )
        plan["severity"] = ies._enum(
            out, header["severity"], ies._cell(cells, "severity"), severities, required=False
        )
        auto = ies._enum(
            out,
            header["automation_status"],
            ies._cell(cells, "automation_status"),
            automation,
            required=False,
        )
        plan["automation_status"] = auto
        plan["description"] = ies._text_field(
            out, header["description"], ies._cell(cells, "description"), ies._DESCRIPTION_MAX
        )
        plan["preconditions"] = ies._text_field(
            out, header["preconditions"], ies._cell(cells, "preconditions"), CONTENT_TEXT_MAX
        )
        plan["test_data"] = ies._text_field(
            out,
            header["test_data"],
            ies._cell(cells, "test_data"),
            TEST_DATA_MAX,
            markdown=False,
        )
        plan["expected_result"] = ies._text_field(
            out, header["expected_result"], ies._cell(cells, "expected_result"), CONTENT_TEXT_MAX
        )
        plan["postconditions"] = ies._text_field(
            out, header["postconditions"], ies._cell(cells, "postconditions"), CONTENT_TEXT_MAX
        )
        plan["requirement_ref"] = ies._text_field(
            out,
            header["requirement_ref"],
            ies._cell(cells, "requirement_ref"),
            SHORT_TEXT_MAX,
            markdown=False,
        )
        plan["environment"] = ies._text_field(
            out,
            header["environment"],
            ies._cell(cells, "environment"),
            SHORT_TEXT_MAX,
            markdown=False,
        )
        plan["scenario_id"] = ies._text_field(
            out,
            header["scenario_id"],
            ies._cell(cells, "scenario_id"),
            SHORT_TEXT_MAX,
            markdown=False,
        )
        plan["scenario_description"] = ies._text_field(
            out,
            header["scenario_description"],
            ies._cell(cells, "scenario_description"),
            CONTENT_TEXT_MAX,
        )
        steps = ies._steps(out, header["steps"], ies._cell(cells, "steps"), require_expected=True)
        plan["steps"] = steps

        pos = _position(out, header, cells)
        plan["position"] = pos
        domain = str(pos["domain"])
        products, modules = list(pos["products"]), list(pos["modules"])
        place = " > ".join([domain, *products, *modules]) if domain else ""

        # --- the id: update candidate, kept, or assigned --------------------------------------
        requested = ies._cell(cells, "display_id").strip().upper()
        if requested:
            match = ies._TC_ID_RE.match(requested)
            if match is None or not 0 < int(match.group(1)) <= ies._DISPLAY_SEQ_MAX:
                out.warnings.append(
                    Issue(
                        header["display_id"],
                        f"'{requested}' is not a valid id; a new id will be assigned.",
                    )
                )
            elif requested in seen_ids:
                out.errors.append(
                    Issue(
                        header["display_id"],
                        f"Duplicate id '{requested}' (also on row {seen_ids[requested]}).",
                    )
                )
            else:
                seen_ids[requested] = number
                found = existing.get(requested)
                if found is None:
                    plan["display_seq"] = int(match.group(1))
                    plan["display_id"] = requested
                elif found["scope"] == "repository" and not found["deleted"]:
                    plan["update_id"] = found["id"]
                    plan["display_id"] = requested
                    blocked = None
                    if found["archived"]:
                        blocked = "it is archived; restore it first"
                    elif found["status"] == "ready_for_review":
                        blocked = "it is under review; withdraw the review first"
                    plan["update_block"] = blocked
                    note = f"'{requested}' is already in the repository"
                    out.warnings.append(
                        Issue(
                            header["display_id"],
                            note
                            + "; it is updated only if you choose 'Update existing'"
                            + (f", and cannot be: {blocked}" if blocked else "")
                            + ".",
                        )
                    )
                    if options and options.update_existing and blocked:
                        out.errors.append(
                            Issue(
                                header["display_id"], f"{requested} cannot be updated: {blocked}."
                            )
                        )
                else:
                    why = (
                        "belongs to a project test case"
                        if found["scope"] == "project"
                        else "was deleted"
                    )
                    out.warnings.append(
                        Issue(
                            header["display_id"],
                            f"'{requested}' {why}; a new id will be assigned.",
                        )
                    )
        out.plan["is_update"] = plan["update_id"] is not None

        # --- duplicates by title and place ------------------------------------------------------
        if title:
            key = (
                title.lower(),
                domain.lower(),
                tuple(p.lower() for p in products),
                tuple(m.lower() for m in modules),
            )
            if key in seen_titles:
                plan["duplicate_of"] = f"row {seen_titles[key]}"
                out.warnings.append(
                    Issue(
                        header["title"],
                        f"Same title and location as row {seen_titles[key]} of this file.",
                    )
                )
            else:
                seen_titles[key] = number
        # the repository side needs the ids of the place, if it exists yet
        pos_key = (domain, tuple(products), tuple(modules))
        if pos_key not in position_cache and not out.errors:
            ids, missing = repo.lookup_position(
                db,
                tenant_id,
                domain=domain or None,
                product=products[0] if products else None,
                sub_product="/".join(products[1:]) or None,
                module="/".join(modules) or None,
            )
            position_cache[pos_key] = (ids, missing)
            to_create.extend(m for m in missing if m not in to_create)
        cached = position_cache.get(pos_key)
        if title and cached and plan["duplicate_of"] is None:
            found_ids = cached[0]
            hit = titles_in_repo.get((title.lower(), found_ids[0], found_ids[1], found_ids[2]))
            if hit and hit != plan.get("display_id"):
                plan["duplicate_of"] = hit
                out.warnings.append(
                    Issue(
                        header["title"],
                        f"A test case titled '{title}' already exists in this location ({hit}).",
                    )
                )

        # --- what is still missing before a review --------------------------------------------
        missing_for_review = [
            label
            for key, label in REVIEW_FIELDS
            if not (cells.get(key, "").strip() or (key == "module" and modules))
            and not (plan["update_id"] and key not in (present or set()))
        ]
        if missing_for_review and not out.errors:
            out.warnings.append(
                Issue(
                    None,
                    "Draft only for now: still needed before review: "
                    + ", ".join(missing_for_review)
                    + ".",
                )
            )

        action = "Update" if plan["update_id"] else "Create"
        if plan["duplicate_of"]:
            action += " (duplicate)" if action == "Create" else ""
        out.data = {
            "action": action,
            "display_id": plan.get("display_id") or ies._cell(cells, "display_id"),
            "title": title or ies._cell(cells, "title"),
            "position": place or "Unclassified",
            "priority": plan["priority"] or ies._cell(cells, "priority"),
            "test_type": plan["test_type"] or ies._cell(cells, "test_type"),
            "automation_status": auto or ies._cell(cells, "automation_status"),
            "steps": f"{len(steps)} step{'s' if len(steps) != 1 else ''}",
        }
        results.append(out)
    return ies.Outcome(KIND, results, to_create)


# --- preview -------------------------------------------------------------------------------------


def _parse_column_map(raw: str | None) -> dict[str, str]:
    if not raw:
        return {}
    if len(raw) > 20_000:
        raise ValidationAppError("The column mapping is too large")
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise ValidationAppError("The column mapping is not valid JSON") from exc
    if not isinstance(parsed, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in parsed.items()
    ):
        raise ValidationAppError("The column mapping must map header names to field keys")
    return parsed


def _mapping_table(mapped: ies.MappedFile) -> list[dict[str, Any]]:
    columns = ies._columns(KIND)
    out = [
        {"header": h, "field": k, "field_label": columns[k].header if k in columns else None}
        for h, k in mapped.mapping
    ]
    return out


def available_fields() -> list[dict[str, str]]:
    return [
        {"key": c.key, "label": c.header}
        for c in ies._columns(KIND).values()
        if not c.readonly and c.key != "status"
    ]


def create_preview(
    db: Session,
    actor: ies.Actor,
    filename: str | None,
    raw: bytes,
    column_map: str | None = None,
) -> dict[str, Any]:
    _actor(actor, "repository.import")
    mapped = ies.map_file(KIND, filename, raw, _parse_column_map(column_map))
    outcome = validate_rows(db, actor, mapped.rows, present=set(mapped.present_columns))
    meta = {
        "file_type": mapped.file_type,
        "file_warnings": mapped.file_warnings,
        "unknown_columns": mapped.unknown_columns,
        "ignored_columns": mapped.ignored_columns,
        "present_columns": mapped.present_columns,
        "mapping": _mapping_table(mapped),
    }
    counts = outcome.counts()
    payload = ies._pack(
        {
            "meta": meta,
            "rows": [[n, cells] for n, cells in mapped.rows],
            "results": [r.as_dict() for r in outcome.rows],
            "positions_to_create": outcome.modules_to_create,
        }
    )
    if len(payload) > settings.import_session_max_bytes:
        raise ValidationAppError("The file is too large to preview; split it into smaller files")
    ies.purge_expired(db, actor.tenant_id)
    session = ImportSession(
        tenant_id=actor.tenant_id,
        user_id=actor.user_id,
        kind=KIND,
        project_id=None,
        filename=(filename or "")[:255] or None,
        status="pending",
        payload=payload,
        row_count=counts["rows"],
        valid_count=counts["importable"],
        error_count=counts["errors"],
        expires_at=datetime.now(UTC) + timedelta(minutes=settings.import_session_ttl_minutes),
    )
    db.add(session)
    db.commit()
    updates = sum(1 for r in outcome.rows if r.plan.get("update_id") and not r.errors)
    duplicates = sum(1 for r in outcome.rows if r.plan.get("duplicate_of") and not r.errors)
    issues, truncated = ies._issues(outcome)
    return {
        "token": str(session.id),
        "expires_at": session.expires_at.isoformat(),
        "kind": KIND,
        "filename": session.filename,
        "file_type": mapped.file_type,
        "totals": counts,
        "update_candidates": updates,
        "duplicates": duplicates,
        "async_commit": counts["importable"] > settings.import_async_threshold,
        "file_warnings": mapped.file_warnings,
        "unknown_columns": mapped.unknown_columns,
        "ignored_columns": mapped.ignored_columns,
        "mapping": meta["mapping"],
        "available_fields": available_fields(),
        "positions_to_create": outcome.modules_to_create,
        "preview_columns": [{"key": k, "label": label} for k, label in PREVIEW_COLUMNS],
        "rows": [r.as_dict() for r in outcome.rows[: ies.PREVIEW_ROWS]],
        "rows_shown": min(len(outcome.rows), ies.PREVIEW_ROWS),
        "issues": issues,
        "issues_truncated": truncated,
    }


def preview_rows(
    db: Session, actor: ies.Actor, token: str, *, status: str | None, offset: int, limit: int
) -> dict[str, Any]:
    _actor(actor, "repository.import")
    return ies.preview_rows(db, actor, KIND, token, status=status, offset=offset, limit=limit)


# --- commit --------------------------------------------------------------------------------------


def _changes_for_update(plan: dict[str, Any], present: set[str]) -> dict[str, Any]:
    """Only non-empty cells overwrite; an empty cell leaves the value as it is."""
    changes: dict[str, Any] = {}
    for key in (
        "title",
        "priority",
        "description",
        "test_type",
        "severity",
        "automation_status",
        "environment",
        "requirement_ref",
        "scenario_id",
        "scenario_description",
        "postconditions",
        "preconditions",
        "test_data",
        "expected_result",
    ):
        if plan.get(key):
            changes[key] = plan[key]
    return changes


def _steps_in(plan: dict[str, Any]) -> list[StepIn]:
    return [
        StepIn(action=s.action, expected=s.expected or "", test_data=s.test_data)
        for s in plan["steps"]
    ]


def _run_commit(
    db: Session,
    actor: ies.Actor,
    session: ImportSession,
    options: Options,
) -> dict[str, Any]:
    """Validate again and write in the caller's transaction (no commit here)."""
    data = ies._unpack(session.payload)
    rows = [(int(n), cells) for n, cells in data["rows"]]
    present = set(data["meta"].get("present_columns", []))
    outcome = validate_rows(db, actor, rows, options, present=present)
    counts = outcome.counts()
    bad = [r for r in outcome.rows if r.errors]
    if bad and options.mode == "all_or_nothing":
        raise ValidationAppError(
            f"{len(bad)} row(s) have errors; nothing was imported. Fix the file and upload it "
            "again, or import the valid rows only.",
            fields={"mode": "all_or_nothing"},
        )
    problems: list[dict[str, Any]] = [
        {"row_number": r.row_number, "column": i.column, "message": i.message, "kind": "error"}
        for r in bad
        for i in r.errors
    ]
    todo_create: list[ies.RowOutcome] = []
    todo_update: list[ies.RowOutcome] = []
    for r in outcome.rows:
        if r.errors:
            continue
        plan = r.plan
        if plan["update_id"]:
            if options.update_existing:
                todo_update.append(r)
            else:
                problems.append(
                    {
                        "row_number": r.row_number,
                        "column": None,
                        "message": f"Skipped: {plan['display_id']} already exists and "
                        "'Update existing' was not chosen.",
                        "kind": "skipped",
                    }
                )
        elif plan["duplicate_of"] and options.skip_duplicates:
            problems.append(
                {
                    "row_number": r.row_number,
                    "column": None,
                    "message": f"Skipped as a duplicate ({plan['duplicate_of']}).",
                    "kind": "skipped",
                }
            )
        else:
            todo_create.append(r)
    if not todo_create and not todo_update:
        raise ValidationAppError(
            "There is nothing to import: every valid row was skipped as an existing test case "
            "or a duplicate."
            if not bad
            else "There are no valid rows to import"
        )
    if todo_update:
        _actor(actor, "repository.edit")

    batch_id = uuid4()
    extra = {"source": "import", "import_batch": str(batch_id)}
    cache: dict[tuple, tuple[UUID | None, UUID | None, UUID | None]] = {}

    def position_of(plan: dict[str, Any]) -> tuple[UUID | None, UUID | None, UUID | None]:
        pos = plan["position"]
        key = (pos["domain"], tuple(pos["products"]), tuple(pos["modules"]))
        if key not in cache:
            products, modules = pos["products"], pos["modules"]
            cache[key] = repo.ensure_position(
                db,
                actor.tenant_id,
                actor.user_id,
                domain=pos["domain"] or None,
                product=products[0] if products else None,
                sub_product="/".join(products[1:]) or None,
                module="/".join(modules) or None,
            )
        return cache[key]

    # ids: the kept ones first (the counter moves past them), then one range for the rest
    new_plans = [r.plan for r in todo_create]
    ies._assign_display_ids(db, actor.tenant_id, "test_case", new_plans)

    created = updated = unchanged = 0
    failures: list[dict[str, Any]] = []
    events: list[tuple[str, str, UUID, dict | None]] = []
    for r in todo_create:
        plan = r.plan
        try:
            with db.begin_nested():
                req = RepoCaseCreate(
                    title=plan["title"],
                    priority=plan["priority"],
                    description=plan["description"] or "",
                    preconditions=plan["preconditions"],
                    test_data=plan["test_data"],
                    expected_result=plan["expected_result"],
                    postconditions=plan["postconditions"],
                    scenario_id=plan["scenario_id"],
                    scenario_description=plan["scenario_description"],
                    test_type=plan["test_type"],
                    severity=plan["severity"],
                    automation_status=plan["automation_status"]  # type: ignore[arg-type]
                    or DEFAULT_AUTOMATION_STATUS,
                    environment=plan["environment"],
                    requirement_ref=plan["requirement_ref"],
                    steps=_steps_in(plan),
                )
                repo.insert_case(
                    db,
                    actor.tenant_id,
                    actor.user_id,
                    req,
                    position_of(plan),
                    display=(plan["display_seq"], plan["display_id"]),
                    audit_extra=extra,
                )
            created += 1
        except AppError as exc:
            failures.append(
                {
                    "row_number": r.row_number,
                    "column": None,
                    "message": exc.message,
                    "kind": "error",
                }
            )
    for r in todo_update:
        plan = r.plan
        try:
            with db.begin_nested():
                case = repo._get_case(db, actor.tenant_id, plan["update_id"], lock=True)
                changes = _changes_for_update(plan, present)
                if present & {"domain", "product", "sub_product", "module", "sub_module"}:
                    domain_id, product_id, module_id = position_of(plan)
                    changes.update(
                        repo_domain_id=domain_id,
                        repo_product_id=product_id,
                        repo_module_id=module_id,
                    )
                steps = _steps_in(plan) if plan["steps"] else None
                if repo.apply_update(
                    db, actor.tenant_id, actor.user_id, case, changes, steps, audit_extra=extra
                ):
                    updated += 1
                else:
                    unchanged += 1
                    failures.append(
                        {
                            "row_number": r.row_number,
                            "column": None,
                            "message": f"Skipped: {plan['display_id']} already has these values.",
                            "kind": "skipped",
                        }
                    )
        except AppError as exc:
            failures.append(
                {
                    "row_number": r.row_number,
                    "column": None,
                    "message": exc.message,
                    "kind": "error",
                }
            )
    problems += failures
    problems.sort(key=lambda p: p["row_number"])
    failed = sum(1 for f in failures if f["kind"] == "error")
    skipped = sum(1 for p in problems if p["kind"] == "skipped")
    errors = sum(1 for p in problems if p["kind"] == "error")

    events.append(
        (
            "repository.testcase.bulk_imported",
            "repository_import_batch",
            batch_id,
            {
                "created_count": created,
                "updated_count": updated,
                "skipped_count": skipped,
                "error_count": errors,
                "total_rows": counts["rows"],
                "mode": options.mode,
                "update_existing": options.update_existing,
                "skip_duplicates": options.skip_duplicates,
                "file": session.filename,
            },
        )
    )
    record_audit_events_bulk(db, tenant_id=actor.tenant_id, user_id=actor.user_id, events=events)
    session.status = "committed"
    return {
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
        "total_rows": counts["rows"],
        "positions_created": len(outcome.modules_to_create),
        "mode": options.mode,
        "update_existing": options.update_existing,
        "skip_duplicates": options.skip_duplicates,
        "errors": problems[:ERRORS_CAP],
        "batch_id": str(batch_id),
    }


def _record(
    db: Session,
    actor: ies.Actor,
    session: ImportSession,
    options: Options,
    *,
    status: str,
    summary: dict[str, Any] | None = None,
    error: str | None = None,
    job_id: UUID | None = None,
    history_id: UUID | None = None,
) -> RepositoryImportJob:
    row = (
        db.execute(
            select(RepositoryImportJob).where(
                RepositoryImportJob.tenant_id == actor.tenant_id,
                RepositoryImportJob.id == history_id,
            )
        ).scalar_one()
        if history_id
        else RepositoryImportJob(
            tenant_id=actor.tenant_id,
            user_id=actor.user_id,
            filename=session.filename,
            file_type=(ies._unpack(session.payload).get("meta", {}) or {}).get("file_type"),
            mode=options.mode,
            update_existing=options.update_existing,
            skip_duplicates=options.skip_duplicates,
            total_rows=session.row_count,
        )
    )
    row.status = status
    row.background_job_id = job_id or row.background_job_id
    if summary is not None:
        row.created_count = summary["created"]
        row.updated_count = summary["updated"]
        row.skipped_count = summary["skipped"]
        row.error_count = sum(1 for e in summary["errors"] if e["kind"] == "error")
        row.total_rows = summary["total_rows"]
        row.errors = summary["errors"]
    if error is not None:
        row.error = error
    if status in ("succeeded", "failed"):
        row.finished_at = datetime.now(UTC)
    db.add(row)
    return row


def commit(
    db: Session, actor: ies.Actor, token: str, options: Options, *, allow_async: bool = True
) -> dict[str, Any]:
    _actor(actor, "repository.import")
    if options.mode not in MODES:
        raise ValidationAppError("mode must be 'all_or_nothing' or 'skip_invalid'")
    if options.update_existing:
        _actor(actor, "repository.edit")
    session = ies._load_session(db, actor, KIND, token, lock=True)
    if options.mode == "all_or_nothing" and session.error_count:
        raise ValidationAppError(
            f"{session.error_count} row(s) have errors; nothing was imported. Fix the file and "
            "upload it again, or import the valid rows only.",
            fields={"mode": "all_or_nothing"},
        )
    if session.valid_count < 1:
        raise ValidationAppError("There are no valid rows to import")
    if allow_async and session.valid_count > settings.import_async_threshold:
        session.status = "queued"
        history = _record(db, actor, session, options, status="queued")
        db.flush()
        job = job_service.enqueue(
            db,
            actor.tenant_id,
            actor.user_id,
            COMMIT_JOB_TYPE,
            {
                "session_id": str(session.id),
                "history_id": str(history.id),
                "options": {
                    "mode": options.mode,
                    "update_existing": options.update_existing,
                    "skip_duplicates": options.skip_duplicates,
                },
                "role_code": actor.role_code,
                "actor_user_id": str(actor.user_id),
                "permissions": sorted(actor.permissions),
            },
        )
        # `enqueue` committed, which ended the tenant setting of this transaction.
        set_tenant_context(db, str(actor.tenant_id))
        history.background_job_id = job.id
        db.commit()
        return {
            "async": True,
            "job_id": str(job.id),
            "history_id": str(history.id),
            "status": "queued",
        }
    session_id, snapshot = session.id, session
    try:
        summary = _run_commit(db, actor, session, options)
        history = _record(db, actor, snapshot, options, status="succeeded", summary=summary)
        db.commit()
    except Exception as exc:
        db.rollback()
        set_tenant_context(db, str(actor.tenant_id))
        if isinstance(exc, AppError):
            _record_failure(db, actor, session_id, options, exc.message)
        raise
    summary["async"] = False
    summary["history_id"] = str(history.id)
    return summary


def _record_failure(
    db: Session, actor: ies.Actor, session_id: UUID, options: Options, message: str
) -> None:
    """A refused commit is part of the history too (its own short transaction)."""
    session = db.execute(
        select(ImportSession).where(
            ImportSession.tenant_id == actor.tenant_id, ImportSession.id == session_id
        )
    ).scalar_one_or_none()
    if session is None:
        return
    _record(db, actor, session, options, status="failed", error=message)
    db.commit()


def run_commit_job(db: Session, job: Any) -> dict[str, Any]:
    """Worker side of an asynchronous commit (`job_service.run_job`)."""
    payload = job.payload
    actor = ies.Actor(
        tenant_id=job.tenant_id,
        user_id=UUID(payload["actor_user_id"]),
        role_code=payload["role_code"],
        permissions=frozenset(payload.get("permissions", [])),
    )
    options = Options(**payload["options"])
    session = db.execute(
        select(ImportSession)
        .where(
            ImportSession.tenant_id == actor.tenant_id,
            ImportSession.id == UUID(payload["session_id"]),
        )
        .with_for_update()
    ).scalar_one_or_none()
    if session is None:
        raise NotFoundError("The import preview was not found or has expired")
    history_id = UUID(payload["history_id"])
    try:
        summary = _run_commit(db, actor, session, options)
        _record(
            db, actor, session, options, status="succeeded", summary=summary, history_id=history_id
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        set_tenant_context(db, str(actor.tenant_id))
        message = exc.message if isinstance(exc, AppError) else str(exc)
        row = db.execute(
            select(RepositoryImportJob).where(
                RepositoryImportJob.tenant_id == actor.tenant_id,
                RepositoryImportJob.id == history_id,
            )
        ).scalar_one_or_none()
        if row is not None:
            row.status = "failed"
            row.error = message
            row.finished_at = datetime.now(UTC)
        db.execute(
            update(ImportSession)
            .where(ImportSession.tenant_id == actor.tenant_id, ImportSession.id == session.id)
            .values(status="pending")
        )
        db.commit()
        raise
    summary["async"] = True
    summary["history_id"] = str(history_id)
    return summary


# --- status, history and the error report ------------------------------------------


def _history_out(row: RepositoryImportJob, user_name: str | None = None) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "filename": row.filename,
        "file_type": row.file_type,
        "status": row.status,
        "mode": row.mode,
        "update_existing": row.update_existing,
        "skip_duplicates": row.skip_duplicates,
        "total_rows": row.total_rows,
        "created": row.created_count,
        "updated": row.updated_count,
        "skipped": row.skipped_count,
        "errors": row.error_count,
        "error": row.error,
        "has_report": bool(row.errors),
        "user_id": str(row.user_id),
        "user_name": user_name,
        "created_at": row.created_at.isoformat(),
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }


def get_job_status(db: Session, actor: ies.Actor, job_id: UUID) -> dict[str, Any]:
    """Status of an asynchronous import; only its creator reads it."""
    _actor(actor, "repository.import")
    job = db.execute(
        select(BackgroundJob).where(
            BackgroundJob.tenant_id == actor.tenant_id,
            BackgroundJob.id == job_id,
            BackgroundJob.created_by == actor.user_id,
            BackgroundJob.job_type == COMMIT_JOB_TYPE,
        )
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Job not found")
    return job_service._to_out(job).model_dump(mode="json")


def list_history(db: Session, actor: ies.Actor, *, page: int, page_size: int) -> dict[str, Any]:
    _actor(actor, "repository.import")
    from app.models.identity import User

    page_size = min(max(page_size, 1), 100)
    total = db.execute(
        select(func.count(RepositoryImportJob.id)).where(
            RepositoryImportJob.tenant_id == actor.tenant_id
        )
    ).scalar_one()
    rows = db.execute(
        select(RepositoryImportJob, User.name)
        .outerjoin(User, User.id == RepositoryImportJob.user_id)
        .where(RepositoryImportJob.tenant_id == actor.tenant_id)
        .order_by(RepositoryImportJob.created_at.desc())
        .offset((max(page, 1) - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [_history_out(r, name) for r, name in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def _report_csv(entries: list[dict[str, Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Row", "Result", "Column", "Message"])
    for e in entries:
        writer.writerow(
            [
                e["row_number"],
                safe_cell(e.get("kind") or e.get("severity") or "error"),
                safe_cell(e.get("column") or ""),
                safe_cell(e["message"]),
            ]
        )
    return buffer.getvalue()


def history_error_report(db: Session, actor: ies.Actor, history_id: UUID) -> str:
    """The rows of one import that were not imported, with the reason, as CSV."""
    _actor(actor, "repository.import")
    row = db.execute(
        select(RepositoryImportJob).where(
            RepositoryImportJob.tenant_id == actor.tenant_id, RepositoryImportJob.id == history_id
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Import not found")
    if not row.errors:
        raise NotFoundError("This import has no error report")
    return _report_csv(row.errors)


def preview_error_report(db: Session, actor: ies.Actor, token: str) -> str:
    """The rows of a preview that have errors or warnings, as CSV, before committing."""
    _actor(actor, "repository.import")
    session = ies._load_session(db, actor, KIND, token, any_status=True)
    results = ies._unpack(session.payload)["results"]
    entries = [
        {
            "row_number": r["row_number"],
            "kind": severity,
            "column": i["column"],
            "message": i["message"],
        }
        for r in results
        for severity, items in (("error", r["errors"]), ("warning", r["warnings"]))
        for i in items
    ]
    if not entries:
        raise NotFoundError("The preview has no issues")
    return _report_csv(entries)
