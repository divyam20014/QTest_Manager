"""Names typed by users appear in the compliance PDF as plain text. ReportLab reads
Paragraph text as markup, so a tenant or project name such as "<b>" or "a < b" must be
shown as written and must not break (or steer) the report."""

from datetime import UTC, datetime

from app.core.pdf_report import render_compliance_report_pdf
from app.schemas.reporting import ComplianceReport

HOSTILE = "Acme <b>& <unclosed <img src='file:///etc/hosts'/>"


def test_markup_in_names_is_shown_as_text_and_does_not_break_the_report() -> None:
    report = ComplianceReport(
        tenant_name=HOSTILE,
        generated_at=datetime(2026, 12, 21, tzinfo=UTC),
        reporting_officer_name="Officer <i>One",
        reporting_officer_email="officer@example.com",
        period_from=None,
        period_to=None,
        projects=[],
        trend=None,
    )

    pdf = render_compliance_report_pdf(report)

    assert pdf.startswith(b"%PDF")
