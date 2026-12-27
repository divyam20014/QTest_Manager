"""The requirement-to-test traceability matrix and its CSV and XLSX exports."""

import csv
import io
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError, ValidationAppError
from app.core.ttl_cache import cached_report
from app.core.xlsx_report import SheetSpec, build_workbook
from app.models.execution import TestRun, TestRunCase
from app.models.requirement import Requirement, RequirementTestCaseLink
from app.models.task import Task
from app.models.test_case import TestCase
from app.schemas.reporting import (
    TraceabilityMatrixEntry,
    TraceabilityMatrixReport,
)
from app.services import (
    requirement_links,
    requirement_service,
    task_service,
)
from app.services.reporting_service.common import (
    _EPOCH,
    _get_project_or_404,
    accessible_project_ids,
)

# The matrix is built in memory and fans out per requirement, so it has a ceiling.
TRACEABILITY_MAX_REQUIREMENTS = 5000


@cached_report("traceability_matrix")
def get_traceability_matrix(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    project_id: UUID,
    task_id: UUID | None = None,
    include_sub_tasks: bool = False,
) -> TraceabilityMatrixReport:
    """Phase 3 RTM: per-requirement pass/fail/blocked/not-executed breakdown,
    not just the linked-test-case COUNT that RequirementCoverageReport gives.
    'Latest status per test case' is picked the same way get_flaky_tests
    already orders executions -- by recency -- here across (run creation,
    started_at, completed_at) since a case's run can still be in progress
    (no completed_at yet) and should still count as the most recent attempt
    if its run is the newest one touching that case."""
    accessible = accessible_project_ids(db, tenant_id, role_code, user_id)
    if accessible is not None and project_id not in accessible:
        raise ForbiddenError("Project not accessible")
    _get_project_or_404(db, tenant_id, project_id)

    scope: list[Any] = [Requirement.tenant_id == tenant_id, Requirement.project_id == project_id]
    if task_id is not None:  # ADR-127: one task requirements, optionally with its sub-tasks
        task_ids = (
            task_service.subtree_task_ids(db, tenant_id, task_id)
            if include_sub_tasks
            else [task_id]
        )
        scope.append(Requirement.task_id.in_(task_ids))
    requirements = list(
        db.execute(
            select(Requirement)
            .where(*scope)
            .order_by(Requirement.created_at)
            .limit(TRACEABILITY_MAX_REQUIREMENTS + 1)
        ).scalars()
    )
    if len(requirements) > TRACEABILITY_MAX_REQUIREMENTS:
        # Refuse rather than silently drop rows: a matrix that omits requirements looks complete.
        raise ValidationAppError(
            f"This project has more than {TRACEABILITY_MAX_REQUIREMENTS} requirements. "
            "Narrow the matrix to one task."
        )
    owner_ids = {r.task_id for r in requirements if r.task_id is not None}
    task_labels = (
        {
            t_id: display_id
            for t_id, display_id in db.execute(
                select(Task.id, Task.display_id).where(Task.id.in_(owner_ids))
            )
        }
        if owner_ids
        else {}
    )

    overall_coverage = requirement_service.get_coverage_report(
        db,
        tenant_id,
        role_code,
        user_id,
        project_id,
        task_id=task_id,
        include_sub_tasks=include_sub_tasks,
    )

    if not requirements:
        return TraceabilityMatrixReport(
            project_id=project_id,
            total_requirements=0,
            overall_requirement_coverage_percentage=overall_coverage.coverage_percentage,
            entries=[],
        )

    requirement_ids = [r.id for r in requirements]
    links = db.execute(
        select(RequirementTestCaseLink.requirement_id, RequirementTestCaseLink.test_case_id)
        # ADR-116: links to soft-deleted cases are left out (ORM hook on TestCase).
        .join(TestCase, TestCase.id == RequirementTestCaseLink.test_case_id)
        .where(RequirementTestCaseLink.requirement_id.in_(requirement_ids))
    ).all()
    req_to_cases: dict[UUID, list[UUID]] = {}
    all_case_ids: set[UUID] = set()
    for req_id, case_id in links:
        req_to_cases.setdefault(req_id, []).append(case_id)
        all_case_ids.add(case_id)

    latest_status: dict[UUID, str] = {}
    if all_case_ids:
        rows = db.execute(
            select(
                TestRunCase.test_case_id,
                TestRunCase.status,
                TestRun.created_at,
                TestRunCase.started_at,
                TestRunCase.completed_at,
                TestRunCase.id,
            )
            .join(TestRun, TestRun.id == TestRunCase.test_run_id)
            .where(TestRun.project_id == project_id, TestRunCase.test_case_id.in_(all_case_ids))
        ).all()
        ordered = sorted(
            rows,
            key=lambda r: (r[2], r[3] or _EPOCH, r[4] or _EPOCH, r[5]),
        )
        for test_case_id, status, *_rest in ordered:
            latest_status[test_case_id] = status  # last write wins == most recent

    reviews = requirement_links.review_counts(db, requirement_ids)
    entries = []
    for req in requirements:
        case_ids = req_to_cases.get(req.id, [])
        total = len(case_ids)
        passed = failed = blocked = 0
        for cid in case_ids:
            status = latest_status.get(cid)
            if status == "passed":
                passed += 1
            elif status == "failed":
                failed += 1
            elif status == "blocked":
                blocked += 1
        not_executed = total - passed - failed - blocked
        coverage_pct = round(((passed + failed + blocked) / total) * 100, 1) if total else 0.0
        entries.append(
            TraceabilityMatrixEntry(
                requirement_id=req.id,
                display_id=req.display_id,
                requirement_title=req.title,
                status=req.status,
                review_count=reviews.get(req.id, 0),
                task_id=req.task_id,
                task_display_id=task_labels.get(req.task_id),
                linked_test_case_count=total,
                passed_count=passed,
                failed_count=failed,
                blocked_count=blocked,
                not_executed_count=not_executed,
                coverage_percentage=coverage_pct,
            )
        )

    return TraceabilityMatrixReport(
        project_id=project_id,
        total_requirements=len(requirements),
        retired_requirements=overall_coverage.retired_requirements,
        overall_requirement_coverage_percentage=overall_coverage.coverage_percentage,
        entries=entries,
    )


def traceability_matrix_to_csv(report: TraceabilityMatrixReport) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "ID",
            "Requirement",
            "Status",
            "Task",
            "Linked Test Cases",
            "Needs Review",
            "Passed",
            "Failed",
            "Blocked",
            "Not Executed",
            "Coverage %",
        ]
    )
    for e in report.entries:
        writer.writerow(
            [
                e.display_id or "",
                e.requirement_title,
                e.status.capitalize(),
                e.task_display_id or "",
                e.linked_test_case_count,
                e.review_count,
                e.passed_count,
                e.failed_count,
                e.blocked_count,
                e.not_executed_count,
                e.coverage_percentage,
            ]
        )
    return buf.getvalue()


def traceability_matrix_to_xlsx(report: TraceabilityMatrixReport) -> bytes:
    return build_workbook(
        [
            SheetSpec(
                "Traceability",
                [
                    "ID",
                    "Requirement",
                    "Status",
                    "Task",
                    "Linked Test Cases",
                    "Needs Review",
                    "Passed",
                    "Failed",
                    "Blocked",
                    "Not Executed",
                    "Coverage %",
                ],
                [
                    (
                        e.display_id or "",
                        e.requirement_title,
                        e.status.capitalize(),
                        e.task_display_id or "",
                        e.linked_test_case_count,
                        e.review_count,
                        e.passed_count,
                        e.failed_count,
                        e.blocked_count,
                        e.not_executed_count,
                        e.coverage_percentage,
                    )
                    for e in report.entries
                ],
                title="Q-Vera Requirements Traceability Matrix",
                notes=[
                    ("Total requirements", report.total_requirements),
                    ("Retired (not in coverage)", report.retired_requirements),
                    ("Overall coverage %", report.overall_requirement_coverage_percentage),
                ],
            )
        ]
    )
