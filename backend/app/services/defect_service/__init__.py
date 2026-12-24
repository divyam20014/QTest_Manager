"""Defects: the 22-field standard (ADR-118).

Create / edit with per-field validation, the status workflow (transition table and
resolution rules in `app/core/field_standards.py`), unified test case links, listing,
search and sorting, and serialisation. Retest runs and the failed-execution draft live
in `defect_retest_service`, the export in `defect_export_service`.

The service is a package; this module keeps the old import surface, so callers still write
`defect_service.create_defect(...)`. The parts:

- `sla`: SLA budgets, aging and the SLA-breach sweep.
- `access`: defect lookups, project access and the close / verify / assign rights.
- `validation`: per-field validation shared by create and update.
- `steps`: reproduction steps, text to structured steps and back.
- `snapshot`: the tracked-field snapshot and the verification / fix-build checks.
- `create`: creating a defect, including from a failed run case.
- `update`: updating and deleting a defect.
- `listing`: listing, filtering, sorting, counts and the field catalogue.
- `duplicates`: possible-duplicate detection.
- `workflow`: status transitions, reopen, environment, build / release and root cause.
- `links`: links between defects and test cases.
- `history`: a defect's change history.
- `serialise`: turning defects into their API shapes.
"""

from app.services.defect_service.access import (
    _get_project_or_404,
    _require_project_access,
    can_assign,
    can_close,
    can_verify,
    get_defect,
)
from app.services.defect_service.create import (
    Origin,
    create_defect,
    enforce_create_requirements,
    origin_from_run_case,
    project_of_new_defect,
)
from app.services.defect_service.duplicates import (
    DUPLICATE_MAX_RESULTS,
    DUPLICATE_SIMILARITY_THRESHOLD,
    find_possible_duplicates,
)
from app.services.defect_service.history import (
    get_defect_history,
)
from app.services.defect_service.links import (
    add_link,
    case_ids_of_defect,
    insert_link,
    link_test_case,
    list_defect_test_cases,
    list_defects_for_test_case,
    remove_link,
    unlink_test_case,
)
from app.services.defect_service.listing import (
    DEFAULT_SORT,
    DEFECT_MAX_PAGE_SIZE,
    DEFECT_PLAIN_LIST_CAP,
    SORT_FIELDS,
    DefectFilters,
    _apply_sort,
    _defects_query,
    defect_status_counts,
    get_field_catalog,
    list_defects,
    list_defects_page,
    parse_sort,
    split_values,
)
from app.services.defect_service.serialise import (
    to_out,
    to_out_many,
)
from app.services.defect_service.sla import (
    SLA_DAYS_ALL,
    SLA_DAYS_BY_SEVERITY,
    STATUS_ORDER,
    compute_aging,
    sweep_sla_breaches,
)
from app.services.defect_service.snapshot import (
    check_independent_verification,
    requires_verify_before_close,
)
from app.services.defect_service.steps import (
    effective_repro_steps,
    render_steps_text,
    steps_from_text,
    steps_to_json,
)
from app.services.defect_service.update import (
    delete_defect,
    update_defect,
)
from app.services.defect_service.workflow import (
    REOPENABLE_STATUSES,
    apply_transition,
    next_statuses,
    reopen_defect,
    set_defect_environment,
    update_build_release,
    update_root_cause,
    update_status,
)

__all__ = [
    "DEFAULT_SORT",
    "DEFECT_MAX_PAGE_SIZE",
    "DEFECT_PLAIN_LIST_CAP",
    "DUPLICATE_MAX_RESULTS",
    "DUPLICATE_SIMILARITY_THRESHOLD",
    "DefectFilters",
    "Origin",
    "REOPENABLE_STATUSES",
    "SLA_DAYS_ALL",
    "SLA_DAYS_BY_SEVERITY",
    "SORT_FIELDS",
    "STATUS_ORDER",
    "_apply_sort",
    "_defects_query",
    "_get_project_or_404",
    "_require_project_access",
    "add_link",
    "apply_transition",
    "can_assign",
    "can_close",
    "can_verify",
    "case_ids_of_defect",
    "check_independent_verification",
    "compute_aging",
    "create_defect",
    "defect_status_counts",
    "delete_defect",
    "effective_repro_steps",
    "enforce_create_requirements",
    "find_possible_duplicates",
    "get_defect",
    "get_defect_history",
    "get_field_catalog",
    "insert_link",
    "link_test_case",
    "list_defect_test_cases",
    "list_defects",
    "list_defects_for_test_case",
    "list_defects_page",
    "next_statuses",
    "origin_from_run_case",
    "parse_sort",
    "project_of_new_defect",
    "remove_link",
    "render_steps_text",
    "reopen_defect",
    "requires_verify_before_close",
    "set_defect_environment",
    "split_values",
    "steps_from_text",
    "steps_to_json",
    "sweep_sla_breaches",
    "to_out",
    "to_out_many",
    "unlink_test_case",
    "update_build_release",
    "update_defect",
    "update_root_cause",
    "update_status",
]
