"""The compliance report, its period trend and its CSV and XLSX exports."""

import csv
import io
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.field_standards import (
    CLOSED_DEFECT_STATUSES,
)
from app.core.xlsx_report import SheetSpec, build_workbook
from app.models.audit import AuditLog
from app.models.defect import Defect
from app.models.identity import User
from app.models.project import Project
from app.models.tenant import Tenant
from app.models.test_case import TestCase
from app.schemas.project import NO_DOMAIN
from app.schemas.reporting import (
    ComplianceDefectRow,
    CompliancePeriodComparison,
    ComplianceProjectSection,
    ComplianceReport,
    ComplianceTestCaseRow,
    QualityMetricsReport,
)
from app.services.reporting_service.quality import (
    quality_metrics_sheets,
)
from app.services.reporting_service.trends import (
    get_defect_aging_summary,
)


def get_compliance_report(
    db: Session,
    tenant_id: UUID,
    reporting_officer: User,
    role_code: str,
    user_id: UUID,
    period_from: datetime | None = None,
    period_to: datetime | None = None,
) -> ComplianceReport:
    from app.services.requirement_service import get_coverage_report

    tenant = db.execute(select(Tenant).where(Tenant.id == tenant_id)).scalar_one()
    projects = list(db.execute(select(Project).where(Project.tenant_id == tenant_id)).scalars())

    sections: list[ComplianceProjectSection] = []
    for project in projects:
        tc_query = select(TestCase).where(TestCase.project_id == project.id)
        if period_from is not None:
            tc_query = tc_query.where(TestCase.created_at >= period_from)
        if period_to is not None:
            tc_query = tc_query.where(TestCase.created_at <= period_to)
        test_cases = list(db.execute(tc_query).scalars())
        tc_counts: dict[str, int] = {}
        for tc in test_cases:
            tc_counts[tc.status] = tc_counts.get(tc.status, 0) + 1

        defect_query = select(Defect).where(Defect.project_id == project.id)
        if period_from is not None:
            defect_query = defect_query.where(Defect.created_at >= period_from)
        if period_to is not None:
            defect_query = defect_query.where(Defect.created_at <= period_to)
        defects = list(db.execute(defect_query).scalars())
        open_defects = [d for d in defects if d.status not in CLOSED_DEFECT_STATUSES]

        coverage = get_coverage_report(db, tenant_id, role_code, user_id, project.id)
        aging = get_defect_aging_summary(db, tenant_id, role_code, user_id, project.id)

        sections.append(
            ComplianceProjectSection(
                project_id=project.id,
                name=project.name,
                domain=project.domain or NO_DOMAIN,
                total_test_cases=len(test_cases),
                approved_test_cases=tc_counts.get("approved", 0),
                draft_test_cases=tc_counts.get("draft", 0),
                ready_for_review_test_cases=tc_counts.get("ready_for_review", 0),
                open_defects=len(open_defects),
                critical_defects=sum(1 for d in open_defects if d.severity == "Critical"),
                test_cases=[
                    ComplianceTestCaseRow(
                        id=tc.id, title=tc.title, status=tc.status, priority=tc.priority
                    )
                    for tc in test_cases
                ],
                defects=[
                    ComplianceDefectRow(
                        id=d.id, title=d.title, severity=d.severity, status=d.status
                    )
                    for d in defects
                ],
                requirement_total=coverage.total_requirements,
                requirement_covered=coverage.covered_requirements,
                requirement_coverage_percentage=coverage.coverage_percentage,
                defect_aging=aging,
            )
        )

    trend = _compliance_period_trend(db, tenant_id, period_from, period_to)

    return ComplianceReport(
        tenant_name=tenant.name,
        generated_at=datetime.now(UTC),
        reporting_officer_name=reporting_officer.name,
        reporting_officer_email=reporting_officer.email,
        period_from=period_from,
        period_to=period_to,
        projects=sections,
        trend=trend,
    )


def _compliance_period_trend(
    db: Session,
    tenant_id: UUID,
    period_from: datetime | None,
    period_to: datetime | None,
) -> CompliancePeriodComparison | None:
    """Cheap this-period-vs-prior-period comparison: the prior window is the
    same length immediately before period_from. No trend if no period was
    specified -- there is no meaningful "prior" to an all-time report."""
    if period_from is None or period_to is None:
        return None
    window = period_to - period_from
    if window.total_seconds() <= 0:
        return None
    prior_from = period_from - window
    prior_to = period_from

    def _count(model: type[TestCase] | type[Defect], gte: datetime, lt: datetime) -> int:
        return db.execute(
            select(func.count())
            .select_from(model)
            .join(Project, Project.id == model.project_id)
            .where(
                Project.tenant_id == tenant_id,
                model.created_at >= gte,
                model.created_at < lt,
            )
        ).scalar_one()

    def _count_defects_closed(gte: datetime, lt: datetime) -> int:
        # Defect has no updated_at column -- the audit log (already
        # hash-chained, already the source of truth for every defect history
        # view elsewhere in this app) is the only reliable record of *when*
        # a status transition happened, not just its current status.
        return db.execute(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.tenant_id == tenant_id,
                AuditLog.entity_type == "defect",
                AuditLog.action == "defect.status_changed",
                AuditLog.event_metadata["to"].astext.in_(CLOSED_DEFECT_STATUSES),
                AuditLog.created_at >= gte,
                AuditLog.created_at < lt,
            )
        ).scalar_one()

    return CompliancePeriodComparison(
        test_cases_created_current=_count(TestCase, period_from, period_to),
        test_cases_created_prior=_count(TestCase, prior_from, prior_to),
        defects_opened_current=_count(Defect, period_from, period_to),
        defects_opened_prior=_count(Defect, prior_from, prior_to),
        defects_closed_current=_count_defects_closed(period_from, period_to),
        defects_closed_prior=_count_defects_closed(prior_from, prior_to),
    )


def compliance_report_to_csv(report: ComplianceReport) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Q-Vera Compliance Summary"])
    writer.writerow(["Tenant", report.tenant_name])
    writer.writerow(["Generated At (UTC)", report.generated_at.isoformat()])
    writer.writerow(
        ["Reporting Officer", f"{report.reporting_officer_name} ({report.reporting_officer_email})"]
    )
    writer.writerow(
        [
            "Reporting Period",
            f"{report.period_from.isoformat() if report.period_from else 'All time'}"
            f" to {report.period_to.isoformat() if report.period_to else 'present'}",
        ]
    )
    writer.writerow([])
    writer.writerow(
        [
            "Project",
            "Domain",
            "Total Test Cases",
            "Approved",
            "Draft",
            "Ready for Review",
            "Open Defects",
            "Critical Defects",
            "Requirements Covered",
            "Requirement Coverage %",
            "Defects Open",
            "Defects SLA-Breached",
        ]
    )
    for section in report.projects:
        writer.writerow(
            [
                section.name,
                section.domain,
                section.total_test_cases,
                section.approved_test_cases,
                section.draft_test_cases,
                section.ready_for_review_test_cases,
                section.open_defects,
                section.critical_defects,
                f"{section.requirement_covered}/{section.requirement_total}",
                section.requirement_coverage_percentage,
                section.defect_aging.total_open,
                section.defect_aging.total_breached,
            ]
        )

    if report.trend is not None:
        writer.writerow([])
        writer.writerow(["Period-over-Period Trend", "Current Period", "Prior Period"])
        writer.writerow(
            [
                "Test Cases Created",
                report.trend.test_cases_created_current,
                report.trend.test_cases_created_prior,
            ]
        )
        writer.writerow(
            [
                "Defects Opened",
                report.trend.defects_opened_current,
                report.trend.defects_opened_prior,
            ]
        )
        writer.writerow(
            [
                "Defects Closed",
                report.trend.defects_closed_current,
                report.trend.defects_closed_prior,
            ]
        )

    for section in report.projects:
        writer.writerow([])
        writer.writerow([f"{section.name} -- Defect Aging by Severity"])
        writer.writerow(["Severity", "Open", "SLA-Breached"])
        for bucket in section.defect_aging.buckets:
            writer.writerow([bucket.severity, bucket.open_count, bucket.breached_count])

        writer.writerow([])
        writer.writerow([f"{section.name} -- Test Cases"])
        writer.writerow(["ID", "Title", "Status", "Priority"])
        for tc in section.test_cases:
            writer.writerow([str(tc.id), tc.title, tc.status, tc.priority])

        writer.writerow([])
        writer.writerow([f"{section.name} -- Defects"])
        writer.writerow(["ID", "Title", "Severity", "Status"])
        for d in section.defects:
            writer.writerow([str(d.id), d.title, d.severity, d.status])

    return buffer.getvalue()


def compliance_report_to_xlsx(
    report: ComplianceReport, quality: QualityMetricsReport | None = None
) -> bytes:
    period = (
        f"{report.period_from.isoformat() if report.period_from else 'All time'}"
        f" to {report.period_to.isoformat() if report.period_to else 'present'}"
    )
    sheets = [
        SheetSpec(
            "Compliance Summary",
            [
                "Project",
                "Domain",
                "Total Test Cases",
                "Approved",
                "Draft",
                "Ready for Review",
                "Open Defects",
                "Critical Defects",
                "Requirements Covered",
                "Requirements Total",
                "Requirement Coverage %",
                "Defects Open",
                "Defects SLA-Breached",
            ],
            [
                (
                    s.name,
                    s.domain,
                    s.total_test_cases,
                    s.approved_test_cases,
                    s.draft_test_cases,
                    s.ready_for_review_test_cases,
                    s.open_defects,
                    s.critical_defects,
                    s.requirement_covered,
                    s.requirement_total,
                    s.requirement_coverage_percentage,
                    s.defect_aging.total_open,
                    s.defect_aging.total_breached,
                )
                for s in report.projects
            ],
            title="Q-Vera Compliance Summary",
            notes=[
                ("Tenant", report.tenant_name),
                ("Generated At (UTC)", report.generated_at),
                (
                    "Reporting Officer",
                    f"{report.reporting_officer_name} ({report.reporting_officer_email})",
                ),
                ("Reporting Period", period),
            ],
        )
    ]
    if report.trend is not None:
        t = report.trend
        sheets.append(
            SheetSpec(
                "Period Trend",
                ["Measure", "Current Period", "Prior Period"],
                [
                    (
                        "Test Cases Created",
                        t.test_cases_created_current,
                        t.test_cases_created_prior,
                    ),
                    ("Defects Opened", t.defects_opened_current, t.defects_opened_prior),
                    ("Defects Closed", t.defects_closed_current, t.defects_closed_prior),
                ],
            )
        )
    if quality is not None:
        sheets.extend(quality_metrics_sheets(quality))
    return build_workbook(sheets)
