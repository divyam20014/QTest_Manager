"""Reporting: the dashboard, the trend and delivery reports, traceability, compliance, quality
metrics and the execution reports, with their CSV and XLSX exports.

The service is a package; this module keeps the old import surface, so callers still write
`reporting_service.some_function(...)`. The parts:

- `common`: Shared by every report: project access, project lookup, percentages and the date
  helpers.
- `dashboard`: The tenant dashboard: step totals with a cached baseline, the domain split and
  the activity stream.
- `trends`: The aggregate report builder, execution and defect trends, defect ageing and reopen
  counts.
- `delivery`: Release readiness, workload, flaky tests and upcoming milestones.
- `traceability`: The requirement-to-test traceability matrix and its CSV and XLSX exports.
- `compliance`: The compliance report, its period trend and its CSV and XLSX exports.
- `quality`: Quality metrics and defect leakage, with their XLSX exports.
- `execution`: A project's test status, module coverage, tester performance and overdue run
  cases.
"""

from app.core.field_standards import (
    OPEN_DEFECT_STATUSES,  # noqa: F401  (re-exported: other modules import it from here)
)
from app.services.reporting_service.common import (
    _EPOCH,
    COMPLETED_RUN_CASE_STATUSES,
    DEFAULT_SLA_DAYS,
    _get_project_or_404,
    _pct,
    _percentage,
    _require_project_scope,
    _resolve_user_names,
    _today,
    accessible_project_ids,
)
from app.services.reporting_service.compliance import (
    _compliance_period_trend,
    compliance_report_to_csv,
    compliance_report_to_xlsx,
    get_compliance_report,
)
from app.services.reporting_service.dashboard import (
    _ACTIVITY_FEED_CANDIDATE_WINDOW,
    _BASELINE_TTL_SECONDS,
    _DIRECT_PROJECT_MODELS,
    _NO_PROJECT_ENTITY_TYPES,
    _STEP_TOTALS,
    ACTIVITY_FEED_LIMIT,
    PREVIOUS_PERIOD_DAYS,
    _baseline_cache,
    _resolve_entity_project_ids,
    _step_counts_with_baseline,
    _step_query,
    get_activity_stream,
    get_dashboard_summary,
    get_domain_distribution,
)
from app.services.reporting_service.delivery import (
    MILESTONE_LIMIT,
    OPEN_RELEASE_STATUSES,
    _release_scoped_readiness,
    get_flaky_tests,
    get_release_readiness,
    get_upcoming_milestones,
    get_workload_summary,
)
from app.services.reporting_service.execution import (
    _BUCKET_BY_STATUS,
    EXECUTED_RUN_CASE_STATUSES,
    OVERDUE_LIMIT,
    OVERDUE_RUN_CASE_STATUSES,
    _latest_status_join,
    _overdue_base,
    _status_buckets,
    get_module_coverage,
    get_overdue_run_cases,
    get_project_test_status,
    get_tester_performance,
)
from app.services.reporting_service.quality import (
    PRODUCTION_ENV_NAMES,
    _quality_metrics_rows,
    defect_leakage_to_xlsx,
    get_defect_leakage,
    get_quality_metrics,
    quality_metrics_sheets,
    quality_metrics_to_xlsx,
)
from app.services.reporting_service.traceability import (
    TRACEABILITY_MAX_REQUIREMENTS,
    get_traceability_matrix,
    traceability_matrix_to_csv,
    traceability_matrix_to_xlsx,
)
from app.services.reporting_service.trends import (
    aggregate_report_to_xlsx,
    get_aggregate_report,
    get_defect_aging_summary,
    get_defect_trend,
    get_execution_trend,
    get_reopen_summary,
)

__all__ = [
    "ACTIVITY_FEED_LIMIT",
    "COMPLETED_RUN_CASE_STATUSES",
    "DEFAULT_SLA_DAYS",
    "EXECUTED_RUN_CASE_STATUSES",
    "MILESTONE_LIMIT",
    "OPEN_DEFECT_STATUSES",
    "OPEN_RELEASE_STATUSES",
    "OVERDUE_LIMIT",
    "OVERDUE_RUN_CASE_STATUSES",
    "PREVIOUS_PERIOD_DAYS",
    "PRODUCTION_ENV_NAMES",
    "TRACEABILITY_MAX_REQUIREMENTS",
    "_ACTIVITY_FEED_CANDIDATE_WINDOW",
    "_BASELINE_TTL_SECONDS",
    "_BUCKET_BY_STATUS",
    "_DIRECT_PROJECT_MODELS",
    "_EPOCH",
    "_NO_PROJECT_ENTITY_TYPES",
    "_STEP_TOTALS",
    "_baseline_cache",
    "_compliance_period_trend",
    "_get_project_or_404",
    "_latest_status_join",
    "_overdue_base",
    "_pct",
    "_percentage",
    "_quality_metrics_rows",
    "_release_scoped_readiness",
    "_require_project_scope",
    "_resolve_entity_project_ids",
    "_resolve_user_names",
    "_status_buckets",
    "_step_counts_with_baseline",
    "_step_query",
    "_today",
    "accessible_project_ids",
    "aggregate_report_to_xlsx",
    "compliance_report_to_csv",
    "compliance_report_to_xlsx",
    "defect_leakage_to_xlsx",
    "get_activity_stream",
    "get_aggregate_report",
    "get_compliance_report",
    "get_dashboard_summary",
    "get_defect_aging_summary",
    "get_defect_leakage",
    "get_defect_trend",
    "get_domain_distribution",
    "get_execution_trend",
    "get_flaky_tests",
    "get_module_coverage",
    "get_overdue_run_cases",
    "get_project_test_status",
    "get_quality_metrics",
    "get_release_readiness",
    "get_reopen_summary",
    "get_tester_performance",
    "get_traceability_matrix",
    "get_upcoming_milestones",
    "get_workload_summary",
    "quality_metrics_sheets",
    "quality_metrics_to_xlsx",
    "traceability_matrix_to_csv",
    "traceability_matrix_to_xlsx",
]
