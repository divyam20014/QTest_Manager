"""Allocating repository test cases: previewing and creating allocations, giving work to testers,
reading, updating and cancelling them, groups, reminders and the testers' workload.

The service is a package; this module keeps the old import surface, so callers still write
`allocation_service.some_function(...)`. The parts:

- `common`: Shared constants, the actor and result shapes, and project access and tester checks.
- `sources`: Finding the repository cases an allocation draws from and copying them into the
  project.
- `planning`: Choosing testers: distribution, current load, workload warnings, notifications and
  duplicates.
- `create`: Previewing and creating an allocation.
- `read`: Reading allocations and groups: progress, summaries, one allocation, lists and groups.
- `lifecycle`: Updating and cancelling allocations, releasing work, reminders, and reacting to a
  run finishing or reopening.
- `assignment`: Assigning and reassigning test cases, the assignment history, eligible testers
  and workload.
"""

from app.services.allocation_service.assignment import (
    _apply,
    _current_assignment,
    _eligible,
    _targets,
    _without_duplicates,
    assign,
    eligible_testers,
    history,
    reassign,
    workload,
)
from app.services.allocation_service.common import (
    _ALL,
    _CHUNK,
    DEFAULT_PAGE_SIZE,
    DONE,
    OPEN,
    Actor,
    _can_execute,
    _Created,
    _get,
    _project,
    _Source,
    _Stats,
    _validate_testers,
    _visible_project_ids,
    _writable,
)
from app.services.allocation_service.create import (
    MAX_FAN_OUT,
    _create,
    _make_allocation,
    allocate,
    preview,
)
from app.services.allocation_service.lifecycle import (
    _cancel_one,
    cancel_allocation,
    cancel_group,
    release_work,
    run_finished,
    run_reopened,
    sweep_reminders,
    update_allocation,
)
from app.services.allocation_service.planning import (
    WARN_OVER,
    _distribute,
    _duplicate_message,
    _notify_assignments,
    _open_counts,
    _open_duplicates,
    _plan_testers,
    _tester_loads,
    _workload_warnings,
)
from app.services.allocation_service.read import (
    _group,
    _members,
    _progress,
    _summaries,
    get_allocation,
    get_group,
    list_allocations,
)
from app.services.allocation_service.sources import (
    _copy_into_project,
    _estimate_copies,
    _load_repo_cases,
    _project_module,
    _repo_path,
    _resolve_sources,
    _scope_case_ids,
)
from app.services.project_service import is_assigned  # noqa: F401  (used as `alloc.is_assigned`)

__all__ = [
    "is_assigned",
    "Actor",
    "DEFAULT_PAGE_SIZE",
    "DONE",
    "MAX_FAN_OUT",
    "OPEN",
    "WARN_OVER",
    "_ALL",
    "_CHUNK",
    "_Created",
    "_Source",
    "_Stats",
    "_apply",
    "_can_execute",
    "_cancel_one",
    "_copy_into_project",
    "_create",
    "_current_assignment",
    "_distribute",
    "_duplicate_message",
    "_eligible",
    "_estimate_copies",
    "_get",
    "_group",
    "_load_repo_cases",
    "_make_allocation",
    "_members",
    "_notify_assignments",
    "_open_counts",
    "_open_duplicates",
    "_plan_testers",
    "_progress",
    "_project",
    "_project_module",
    "_repo_path",
    "_resolve_sources",
    "_scope_case_ids",
    "_summaries",
    "_targets",
    "_tester_loads",
    "_validate_testers",
    "_visible_project_ids",
    "_without_duplicates",
    "_workload_warnings",
    "_writable",
    "allocate",
    "assign",
    "cancel_allocation",
    "cancel_group",
    "eligible_testers",
    "get_allocation",
    "get_group",
    "history",
    "list_allocations",
    "preview",
    "reassign",
    "release_work",
    "run_finished",
    "run_reopened",
    "sweep_reminders",
    "update_allocation",
    "workload",
]
