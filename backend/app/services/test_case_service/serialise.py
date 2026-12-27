"""Turning test cases into their API shapes, with last executions, linked defects, owners and
origins."""

from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import set_tenant_context
from app.core.field_standards import (
    EXECUTION_STATUS_BY_RUN_CASE_STATUS,
    NOT_RUN,
)
from app.core.text_sanitize import detect_text_format
from app.models.comment import Comment
from app.models.defect import Defect, DefectLink
from app.models.execution import ExecutionStep, TestRun, TestRunCase
from app.models.identity import User
from app.models.test_case import Attachment, TestCase, TestCaseVersion, TestCaseVersionStep
from app.models.test_module import TestModule
from app.schemas.test_case import (
    LinkedDefectOut,
    Priority,
    StepOut,
    TestCaseOut,
    TestCaseStatus,
)
from app.services import (
    custom_field_service,
    lookups,
    status_label_service,
)
from app.services.test_case_service.common import (
    EXECUTED_RUN_CASE_STATUSES,
    MAX_LINKED_DEFECTS_PER_CASE,
)


def _last_executions(
    db: Session, tenant_id: UUID, test_case_ids: list[UUID]
) -> dict[UUID, tuple[str | None, str | None, datetime | None]]:
    """Batch form of `_last_execution` (ADR-113): one DISTINCT ON query for all
    the given cases instead of one query (plus a user-name lookup) per case.
    Backed by ix_test_run_cases_tenant_case + ix_execution_steps_case_closed."""
    if not test_case_ids:
        return {}
    rows = db.execute(
        select(
            TestRunCase.test_case_id,
            ExecutionStep.verdict,
            ExecutionStep.executed_by,
            ExecutionStep.closed_at,
        )
        .join(TestRunCase, TestRunCase.id == ExecutionStep.test_run_case_id)
        .where(
            TestRunCase.tenant_id == tenant_id,
            TestRunCase.test_case_id.in_(test_case_ids),
            ExecutionStep.closed_at.is_not(None),
        )
        .distinct(TestRunCase.test_case_id)
        .order_by(TestRunCase.test_case_id, ExecutionStep.closed_at.desc())
    ).all()
    names = lookups.value_map(db, User.id, User.name, (r.executed_by for r in rows))
    return {r.test_case_id: (r.verdict, names.get(r.executed_by), r.closed_at) for r in rows}


def _last_execution(
    db: Session, tenant_id: UUID, test_case_id: UUID
) -> tuple[str | None, str | None, datetime | None]:
    """Pass 2: Actual_Result/Executed_By/Execution_Date are NOT stored
    fields -- derived read-only from this test case's most recent executed
    step across any test run (highest closed_at), never settable via
    create/update/import."""
    return _last_executions(db, tenant_id, [test_case_id]).get(test_case_id, (None, None, None))


def _latest_exec_select(
    tenant_id: UUID,
    case_ids: list[UUID] | None = None,
    project_id: UUID | None = None,
    *,
    lean: bool = False,
):
    """ADR-116: the latest EXECUTED run case of each test case (status passed /
    failed / blocked / ignored, in a live run). Execution status, executed-by and
    last-executed-at are derived from it; nothing is stored on the test case.

    A run case still pending or in progress does not hide the last result: the
    case keeps showing it until a newer run case is actually executed. Legacy run
    cases (no `executed_at`) fall back to completed_at / started_at, and a missing
    `executed_by` falls back to the last step executor.

    `lean=True` (ADR-123 aggregates) skips that per-row step-executor lookup and
    `actual_result`: it keeps the same winner per case (same ORDER BY) but exposes the
    raw `executed_by`, so a caller aggregating many cases applies the fallback only to
    the winning rows."""
    when = func.coalesce(TestRunCase.executed_at, TestRunCase.completed_at, TestRunCase.started_at)
    step_executor = (
        select(ExecutionStep.executed_by)
        .where(
            ExecutionStep.test_run_case_id == TestRunCase.id,
            ExecutionStep.executed_by.is_not(None),
        )
        .order_by(ExecutionStep.closed_at.desc().nulls_last())
        .limit(1)
        .correlate(TestRunCase)
        .scalar_subquery()
    )
    columns: list[Any] = [
        TestRunCase.test_case_id.label("test_case_id"),
        TestRunCase.id.label("run_case_id"),
        TestRunCase.status.label("status"),
        (
            TestRunCase.executed_by
            if lean
            else func.coalesce(TestRunCase.executed_by, step_executor)
        ).label("executed_by"),
        when.label("executed_at"),
    ]
    if not lean:
        columns.append(TestRunCase.actual_result.label("actual_result"))
    stmt = (
        select(*columns)
        .join(TestRun, TestRun.id == TestRunCase.test_run_id)
        .where(
            TestRunCase.tenant_id == tenant_id,
            TestRun.deleted_at.is_(None),
            TestRunCase.status.in_(EXECUTED_RUN_CASE_STATUSES),
        )
        .distinct(TestRunCase.test_case_id)
        .order_by(TestRunCase.test_case_id, when.desc().nulls_last(), TestRunCase.id.desc())
    )
    if project_id is not None:
        # ADR-123: a run only bundles cases of its own project, so narrowing the runs
        # narrows the DISTINCT ON to one project's run cases (project dashboard aggregates).
        stmt = stmt.where(TestRun.project_id == project_id)
    if case_ids is not None:
        stmt = stmt.where(TestRunCase.test_case_id.in_(case_ids))
    return stmt


def execution_status_label(run_case_status: str | None) -> str:
    """passed -> Pass, failed -> Fail, blocked -> Blocked, ignored -> Skipped;
    pending / in_progress / no run case -> Not Run."""
    return EXECUTION_STATUS_BY_RUN_CASE_STATUS.get(run_case_status or "", NOT_RUN)


def _module_paths(db: Session, module_ids: set[UUID]) -> dict[UUID, tuple[str, str]]:
    """{module_id: (leaf name, 'Module/Submodule/Feature' path)} from the
    test_modules nesting. Parents are fetched level by level (nesting is shallow;
    a cycle or absurd depth stops the walk)."""
    if not module_ids:
        return {}
    known: dict[UUID, tuple[str, UUID | None]] = {}
    wanted = set(module_ids)
    for _ in range(12):
        wanted -= set(known)
        if not wanted:
            break
        for mid, name, parent_id in db.execute(
            select(TestModule.id, TestModule.name, TestModule.parent_id).where(
                TestModule.id.in_(wanted)
            )
        ):
            known[mid] = (name, parent_id)
        wanted = {p for _, p in known.values() if p is not None and p not in known}
    out: dict[UUID, tuple[str, str]] = {}
    for mid in module_ids:
        if mid not in known:
            continue
        parts: list[str] = []
        seen: set[UUID] = set()
        cursor: UUID | None = mid
        while cursor is not None and cursor in known and cursor not in seen:
            seen.add(cursor)
            name, parent = known[cursor]
            parts.append(name)
            cursor = parent
        out[mid] = (known[mid][0], "/".join(reversed(parts)))
    return out


def _linked_defects_by_case(db: Session, case_ids: list[UUID]) -> dict[UUID, list[LinkedDefectOut]]:
    """Defects tied to a case by either path: the primary `defects.test_case_id`
    and `defect_links` rows of type 'test_case' (soft-deleted defects are hidden
    by the ORM hook)."""
    found: dict[UUID, dict[UUID, LinkedDefectOut]] = {cid: {} for cid in case_ids}
    for d in db.execute(
        select(Defect.id, Defect.display_id, Defect.title, Defect.status, Defect.test_case_id)
        .where(Defect.test_case_id.in_(case_ids))
        .order_by(Defect.created_at)
    ):
        found[d.test_case_id][d.id] = LinkedDefectOut(
            id=d.id, display_id=d.display_id, title=d.title, status=d.status
        )
    for link in db.execute(
        select(Defect.id, Defect.display_id, Defect.title, Defect.status, DefectLink.linkable_id)
        .join(DefectLink, DefectLink.defect_id == Defect.id)
        .where(DefectLink.linkable_type == "test_case", DefectLink.linkable_id.in_(case_ids))
        .order_by(Defect.created_at)
    ):
        found[link.linkable_id].setdefault(
            link.id,
            LinkedDefectOut(
                id=link.id, display_id=link.display_id, title=link.title, status=link.status
            ),
        )
    return {cid: list(v.values()) for cid, v in found.items()}


def _owner_counts(
    db: Session, model: Any, owner_type: str, case_ids: list[UUID]
) -> dict[UUID, int]:
    return {
        owner_id: n
        for owner_id, n in db.execute(
            select(model.owner_id, func.count())
            .where(model.owner_type == owner_type, model.owner_id.in_(case_ids))
            .group_by(model.owner_id)
        )
    }


def _repo_origins(db: Session, cases: list[TestCase]) -> dict[UUID, tuple[str | None, int | None]]:
    """For project copies of repository cases: `{repo case id: (display id, current version)}`.
    Only these two facts are read, so a person who cannot open the repository learns no more
    than where the copy came from."""
    source_ids = {c.source_repo_case_id for c in cases if c.source_repo_case_id is not None}
    if not source_ids:
        return {}
    rows = db.execute(
        select(TestCase.id, TestCase.display_id, TestCaseVersion.version_number)
        .outerjoin(TestCaseVersion, TestCaseVersion.id == TestCase.current_version_id)
        .where(TestCase.id.in_(source_ids))
        .execution_options(include_repository=True, include_deleted=True)
    ).all()
    return {rid: (display_id, version) for rid, display_id, version in rows}


def to_out(db: Session, case: TestCase) -> TestCaseOut:
    return to_out_many(db, [case])[0]


def to_out_many(db: Session, cases: list[TestCase]) -> list[TestCaseOut]:
    """Serialize a page of cases with a constant number of queries (ADR-113),
    instead of ~10 per case. All `cases` must belong to one tenant (they come
    from one tenant-scoped listing)."""
    if not cases:
        return []
    tenant_id = cases[0].tenant_id
    # Callers may invoke this right after a service function committed
    # (ending the transaction that held app.current_tenant); re-assert it
    # from the already-loaded object before issuing further RLS-protected
    # queries (test_case_versions/test_case_version_steps both have RLS).
    set_tenant_context(db, str(tenant_id))
    case_ids = [c.id for c in cases]
    versions = {
        v.id: v
        for v in db.execute(
            select(TestCaseVersion).where(
                TestCaseVersion.id.in_([c.current_version_id for c in cases])
            )
        ).scalars()
    }
    steps_by_version: dict[UUID, list[StepOut]] = {vid: [] for vid in versions}
    for row in db.execute(
        select(TestCaseVersionStep)
        .where(TestCaseVersionStep.test_case_version_id.in_(list(versions)))
        .order_by(TestCaseVersionStep.test_case_version_id, TestCaseVersionStep.step_number)
    ).scalars():
        steps_by_version[row.test_case_version_id].append(
            StepOut(
                step_number=row.step_number,
                action=row.action,
                expected=row.expected,
                test_data=row.test_data,
            )
        )
    reviewer_names = lookups.value_map(db, User.id, User.name, (c.reviewer_id for c in cases))
    status_labels = status_label_service.get_labels_map(db, tenant_id, "test_case")
    custom_fields = custom_field_service.get_values_for_owners(db, tenant_id, "test_case", case_ids)
    last_executions = _last_executions(db, tenant_id, case_ids)
    latest = {r.test_case_id: r for r in db.execute(_latest_exec_select(tenant_id, case_ids)).all()}
    user_names = lookups.value_map(
        db,
        User.id,
        User.name,
        [c.created_by for c in cases] + [r.executed_by for r in latest.values()],
    )
    module_paths = _module_paths(db, {c.module_id for c in cases if c.module_id is not None})
    defects_by_case = _linked_defects_by_case(db, case_ids)
    attachment_counts = _owner_counts(db, Attachment, "test_case", case_ids)
    comment_counts = _owner_counts(db, Comment, "test_case", case_ids)
    repo_origins = _repo_origins(db, cases)

    out: list[TestCaseOut] = []
    for case in cases:
        version = versions[cast(UUID, case.current_version_id)]
        last_result, last_executed_by_name, last_execution_date = last_executions.get(
            case.id, (None, None, None)
        )
        run = latest.get(case.id)
        module_name, module_path = module_paths.get(case.module_id, (None, None))  # type: ignore[arg-type]
        linked = defects_by_case.get(case.id, [])
        repo_display_id, repo_version = repo_origins.get(case.source_repo_case_id, (None, None))  # type: ignore[arg-type]
        out.append(
            TestCaseOut(
                id=case.id,
                project_id=case.own_project_id,
                row_version=case.row_version,
                title=case.title,
                description=version.description,
                priority=cast(Priority, case.priority),
                status=cast(TestCaseStatus, case.status),
                status_label=status_labels.get(case.status, case.status),
                review_status=cast(TestCaseStatus, case.status),
                review_status_label=status_labels.get(case.status, case.status),
                assignee_id=case.assignee_id,
                module_id=case.module_id,
                module_name=module_name,
                module_path=module_path,
                reviewer_id=case.reviewer_id,
                reviewer_name=reviewer_names.get(case.reviewer_id),
                version_number=version.version_number,
                created_by=case.created_by,
                created_by_name=user_names.get(case.created_by),
                created_at=case.created_at,
                steps=steps_by_version[version.id],
                custom_fields=custom_fields[case.id],
                display_id=case.display_id,
                test_type=case.test_type,
                severity=case.severity,
                automation_status=case.automation_status,
                environment=case.environment,
                requirement_ref=case.requirement_ref,
                postconditions=version.postconditions,
                expected_result=version.expected_result,
                scenario_id=version.scenario_id,
                scenario_description=version.scenario_description,
                prerequisite=version.prerequisite,
                preconditions=version.prerequisite,
                test_data=version.test_data,
                test_data_format=detect_text_format(version.test_data),
                last_execution_result=last_result,
                last_executed_by_name=last_executed_by_name,
                last_execution_date=last_execution_date,
                execution_status=execution_status_label(run.status if run else None),
                last_executed_by=user_names.get(run.executed_by) if run else None,
                last_executed_by_id=run.executed_by if run else None,
                last_executed_at=run.executed_at if run else None,
                last_actual_result=run.actual_result if run else None,
                linked_defects=linked[:MAX_LINKED_DEFECTS_PER_CASE],
                linked_defect_count=len(linked),
                attachment_count=attachment_counts.get(case.id, 0),
                comment_count=comment_counts.get(case.id, 0),
                quarantined=case.quarantined,
                quarantine_reason=case.quarantine_reason,
                quarantined_at=case.quarantined_at,
                source_repo_case_id=case.source_repo_case_id,
                source_repo_display_id=repo_display_id,
                source_repo_version=case.source_repo_version,
                repo_current_version=repo_version,
            )
        )
    return out
