"""Test cases: reading and listing, versions and comparison, creating and editing, review and
approval, and quarantine.

The service is a package; this module keeps the old import surface, so callers still write
`test_case_service.some_function(...)`. The parts:

- `common`: Shared constants and the project, case and access lookups.
- `serialise`: Turning test cases into their API shapes, with last executions, linked defects,
  owners and origins.
- `listing`: Listing, filtering, sorting and paging test cases, one case, linked requirements,
  executions and the field catalogue.
- `versions`: A test case's history and versions, and comparing two versions.
- `write`: Creating, editing, bulk-updating, duplicating and deleting test cases.
- `review`: Submitting for review, approving, requesting changes and deprecating, with their
  notifications.
- `quarantine`: Quarantining and releasing flaky test cases.
"""

from app.services.test_case_service.common import (
    DEFAULT_PAGE_SIZE,
    EXECUTED_RUN_CASE_STATUSES,
    EXECUTION_HISTORY_MAX_PAGE_SIZE,
    EXECUTION_SORTS,
    MAX_LINKED_DEFECTS_PER_CASE,
    MAX_PAGE_SIZE,
    NULLABLE_SORTS,
    SORTABLE_FIELDS,
    _authorize_case_access,
    _blank,
    _get_current_version,
    _get_project_or_404,
    _get_test_case_or_404,
    _notify_assignee,
    _require_project_access,
    _steps_for_version,
)
from app.services.test_case_service.listing import (
    _filter_sort_page,
    _like_pattern,
    get_field_catalog,
    get_test_case,
    list_executions,
    list_linked_requirements,
    list_test_cases,
    list_test_cases_all_projects,
)
from app.services.test_case_service.quarantine import (
    _set_quarantine,
    quarantine_test_case,
    unquarantine_test_case,
)
from app.services.test_case_service.review import (
    _authorize_reviewer,
    _notify_author_of_decision,
    _notify_reviewer,
    approve_test_case,
    deprecate_test_case,
    request_changes_test_case,
    submit_for_review,
)
from app.services.test_case_service.serialise import (
    _last_execution,
    _last_executions,
    _latest_exec_select,
    _linked_defects_by_case,
    _module_paths,
    _owner_counts,
    _repo_origins,
    execution_status_label,
    to_out,
    to_out_many,
)
from app.services.test_case_service.versions import (
    _get_version_by_number,
    compare_versions,
    compare_versions_core,
    get_test_case_history,
    list_versions,
    versions_out,
)
from app.services.test_case_service.write import (
    _CONTENT_KEYS,
    _add_steps,
    _case_snapshot,
    _has_run_results,
    _steps_summary,
    _validate_module,
    _validate_option_fields,
    _write_version,
    bulk_update_metadata,
    create_test_case,
    delete_test_case,
    duplicate_test_case,
    missing_for_review,
    update_test_case,
)

__all__ = [
    "DEFAULT_PAGE_SIZE",
    "EXECUTED_RUN_CASE_STATUSES",
    "EXECUTION_HISTORY_MAX_PAGE_SIZE",
    "EXECUTION_SORTS",
    "MAX_LINKED_DEFECTS_PER_CASE",
    "MAX_PAGE_SIZE",
    "NULLABLE_SORTS",
    "SORTABLE_FIELDS",
    "_CONTENT_KEYS",
    "_add_steps",
    "_authorize_case_access",
    "_authorize_reviewer",
    "_blank",
    "_case_snapshot",
    "_filter_sort_page",
    "_get_current_version",
    "_get_project_or_404",
    "_get_test_case_or_404",
    "_get_version_by_number",
    "_has_run_results",
    "_last_execution",
    "_last_executions",
    "_latest_exec_select",
    "_like_pattern",
    "_linked_defects_by_case",
    "_module_paths",
    "_notify_assignee",
    "_notify_author_of_decision",
    "_notify_reviewer",
    "_owner_counts",
    "_repo_origins",
    "_require_project_access",
    "_set_quarantine",
    "_steps_for_version",
    "_steps_summary",
    "_validate_module",
    "_validate_option_fields",
    "_write_version",
    "approve_test_case",
    "bulk_update_metadata",
    "compare_versions",
    "compare_versions_core",
    "create_test_case",
    "delete_test_case",
    "deprecate_test_case",
    "duplicate_test_case",
    "execution_status_label",
    "get_field_catalog",
    "get_test_case",
    "get_test_case_history",
    "list_executions",
    "list_linked_requirements",
    "list_test_cases",
    "list_test_cases_all_projects",
    "list_versions",
    "missing_for_review",
    "quarantine_test_case",
    "request_changes_test_case",
    "submit_for_review",
    "to_out",
    "to_out_many",
    "unquarantine_test_case",
    "update_test_case",
    "versions_out",
]
