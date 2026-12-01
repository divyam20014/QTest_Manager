"""ADR-120: the column definitions of the standard import / export files.

One table per module (Test Case, Defect). The header of a column is the label of the
field in the 22-field catalogue (`GET /test-cases/columns`, `GET /defects/columns`), so
the template, the export and the catalogue can never drift apart. Pure data, no I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from app.core.field_standards import DEFECT_FIELDS, TEST_CASE_FIELDS, FieldSpec


@dataclass(frozen=True)
class ImportColumn:
    key: str
    header: str
    mandatory: bool = False
    # Exported for information, ignored when the file is imported (derived values).
    readonly: bool = False
    # Extra header spellings accepted on import (legacy files, other tools).
    aliases: tuple[str, ...] = ()
    # Name of the list of allowed values shown in the template (None = free text).
    enum: str | None = None
    note: str = ""
    example: str = ""
    # Not one of the 22 fields (kept for the legacy file layout).
    extra: bool = False


def normalise_header(value: str) -> str:
    """'Requirement / User Story ID' == 'requirement_user-story id' (case, spaces, '_',
    '-', '/' and any punctuation are ignored)."""
    return re.sub(r"[^a-z0-9]", "", value.lower())


READONLY_NOTE: Final[str] = "Derived by the application; ignored on import."

# --- Test Case -------------------------------------------------------------------------

TC_MANDATORY: Final[frozenset[str]] = frozenset(
    {"module", "title", "priority", "preconditions", "test_data", "steps", "expected_result"}
)
TC_READONLY: Final[frozenset[str]] = frozenset(
    {
        "actual_result",
        "execution_status",
        "linked_defects",
        "created_by",
        "executed_by",
        "last_executed_at",
        "attachments",
    }
)
_TC_ALIASES: Final[dict[str, tuple[str, ...]]] = {
    "display_id": ("ID", "TC ID", "Test Case Id"),
    "requirement_ref": ("Requirement ID", "User Story ID", "Requirement"),
    "module": ("Module / Sub-module / Feature", "Module Path"),
    "title": ("Test Case Title", "Name"),
    "preconditions": ("Prerequisite", "Prerequisites", "Precondition"),
    "steps": ("Steps",),
    "linked_defects": ("Defect ID", "Bug ID", "Defects"),
    "last_executed_at": ("Execution Date", "Last Executed"),
    "attachments": ("Attachments",),
}
_TC_ENUM: Final[dict[str, str]] = {
    "test_type": "Test Type",
    "priority": "Priority",
    "severity": "Severity",
    "automation_status": "Automation Status",
}
_TC_NOTE: Final[dict[str, str]] = {
    "display_id": "Optional. Kept when it looks like TC_000123 and is not used by another "
    "test case in the file; otherwise the next id is assigned.",
    "requirement_ref": "Optional free text (a requirement or user story id).",
    "module": "Path 'Module/Submodule/Feature'. Missing modules are created.",
    "title": "5 to 255 characters.",
    "description": "Optional. Markdown.",
    "preconditions": "Markdown.",
    "test_data": "Free text or JSON.",
    "steps": "One step per line: 'N. action | test data | expected result'.",
    "expected_result": "The overall expected result.",
    "postconditions": "Optional. Markdown.",
    "environment": "Optional free text.",
}
_TC_EXAMPLE: Final[dict[str, str]] = {
    "display_id": "",
    "requirement_ref": "US-101",
    "module": "Claims/Total Loss",
    "title": "Example: verify total loss settlement",
    "description": "Confirms the settlement is computed correctly.",
    "test_type": "Functional",
    "priority": "High",
    "severity": "Major",
    "automation_status": "Manual",
    "environment": "QA",
    "preconditions": "The policy is active.",
    "test_data": "Policy: AUTO-100234",
    "steps": "1. Open the claim | Policy: AUTO-100234 | The claim opens\n"
    "2. Choose Total Loss | | The settlement is shown",
    "expected_result": "Settlement equals ACV minus the deductible.",
    "postconditions": "",
}
TC_EXAMPLE_TITLE: Final[str] = _TC_EXAMPLE["title"]


def _from_spec(
    spec: FieldSpec,
    mandatory: frozenset[str],
    readonly: frozenset[str],
    aliases: dict[str, tuple[str, ...]],
    enum: dict[str, str],
    notes: dict[str, str],
    examples: dict[str, str],
) -> ImportColumn:
    is_readonly = spec.key in readonly
    return ImportColumn(
        key=spec.key,
        header=spec.label,
        mandatory=spec.key in mandatory,
        readonly=is_readonly,
        aliases=aliases.get(spec.key, ()),
        enum=enum.get(spec.key),
        note=READONLY_NOTE if is_readonly else notes.get(spec.key, ""),
        example=examples.get(spec.key, ""),
    )


TEST_CASE_COLUMNS: Final[tuple[ImportColumn, ...]] = tuple(
    _from_spec(f, TC_MANDATORY, TC_READONLY, _TC_ALIASES, _TC_ENUM, _TC_NOTE, _TC_EXAMPLE)
    for f in TEST_CASE_FIELDS
) + (
    ImportColumn(
        "assignee",
        "Assignee Email",
        aliases=("Assignee",),
        extra=True,
        note="Optional. The email of an active user.",
    ),
    ImportColumn(
        "status",
        "Review Status",
        aliases=("Status",),
        enum="Review Status",
        extra=True,
        note="Optional. Draft (default), Ready for Review, Approved or Deprecated.",
        example="Draft",
    ),
    ImportColumn("scenario_id", "Scenario Id", extra=True, note="Optional free text."),
    ImportColumn(
        "scenario_description", "Scenario Description", extra=True, note="Optional free text."
    ),
    ImportColumn(
        "project",
        "Project Name",
        readonly=True,
        extra=True,
        note="The project is chosen in the import dialog; ignored on import.",
    ),
    ImportColumn(
        "task",
        "Task",
        extra=True,
        aliases=("Task ID", "Task IDs", "Tasks"),
        note="Optional. Task ids of this project (e.g. TASK_000001) to link, separated by ';'. "
        "Needs the task.manage permission.",
    ),
)
# Accepted on import only (legacy files): appended to the Module path.
TC_IMPORT_ONLY: Final[tuple[ImportColumn, ...]] = (
    ImportColumn("sub_module", "Sub Module", extra=True),
)

# --- Defect ----------------------------------------------------------------------------

DEFECT_MANDATORY: Final[frozenset[str]] = frozenset(
    {
        "title",
        "description",
        "repro_steps",
        "expected_result",
        "actual_result",
        "environment",
        "severity",
        "priority",
    }
)
DEFECT_READONLY: Final[frozenset[str]] = frozenset({"attachments", "reporter", "date_reported"})
_DEFECT_ALIASES: Final[dict[str, tuple[str, ...]]] = {
    "display_id": ("Defect ID", "ID"),
    "module": ("Component", "Module"),
    "repro_steps": ("Steps", "Repro Steps"),
    "build_found": ("Build", "Build Found", "Version Found"),
    "fix_version": ("Fix Version", "Target Milestone"),
    "linked_issues": ("Linked Test Case IDs", "Linked Test Cases", "Test Case ID"),
    "labels": ("Labels", "Tags"),
    "assignee": ("Assignee Email",),
    "reporter": ("Reported By",),
}
_DEFECT_ENUM: Final[dict[str, str]] = {
    "severity": "Severity",
    "priority": "Priority",
    "status": "Status",
    "resolution": "Resolution",
    "root_cause": "Root Cause",
}
_DEFECT_NOTE: Final[dict[str, str]] = {
    "display_id": "Optional. Kept when it looks like BUG_000123 and is not used by another "
    "defect in the file; otherwise the next id is assigned.",
    "title": "5 to 255 characters.",
    "description": "Markdown.",
    "module": "Optional path 'Module/Submodule/Feature'. Missing modules are created.",
    "repro_steps": "One step per line: 'N. action | test data | expected result'.",
    "environment": "Free text, e.g. Staging.",
    "status": "Optional, New by default. Any status; Resolution must fit it.",
    "resolution": "Needed for Fixed, Rejected and Closed (see the Allowed values sheet).",
    "assignee": "Optional. The email of an active project member.",
    "linked_issues": "Optional. Test case ids of this project, separated by ';'.",
    "labels": "Optional. Separated by ';'.",
    "reporter": "The importing user; ignored on import.",
    "date_reported": "Set to the import time; ignored on import.",
}
_DEFECT_EXAMPLE: Final[dict[str, str]] = {
    "title": "Example: settlement amount is wrong",
    "description": "The settlement does not match the policy terms.",
    "module": "Claims/Total Loss",
    "repro_steps": "1. Open claim AUTO-100234 | | The claim opens\n"
    "2. Mark the vehicle as total loss | | The settlement is shown",
    "expected_result": "Settlement equals ACV minus the deductible.",
    "actual_result": "Settlement equals ACV.",
    "environment": "Staging",
    "build_found": "2.4.1",
    "severity": "Major",
    "priority": "High",
    "status": "New",
    "labels": "claims; calculation",
}
DEFECT_EXAMPLE_TITLE: Final[str] = _DEFECT_EXAMPLE["title"]

DEFECT_COLUMNS: Final[tuple[ImportColumn, ...]] = tuple(
    _from_spec(
        f,
        DEFECT_MANDATORY,
        DEFECT_READONLY,
        _DEFECT_ALIASES,
        _DEFECT_ENUM,
        _DEFECT_NOTE,
        _DEFECT_EXAMPLE,
    )
    for f in DEFECT_FIELDS
) + (
    ImportColumn("root_cause_notes", "Root Cause Notes", extra=True, note="Optional. Markdown."),
    ImportColumn(
        "task",
        "Task",
        extra=True,
        aliases=("Task ID",),
        note="Optional. The id of one task of this project, e.g. TASK_000001.",
    ),
)

# --- Requirement (ADR-151) --------------------------------------------------------------

REQUIREMENT_EXAMPLE_TITLE: Final[str] = "Example: a settlement is explained to the customer"

REQUIREMENT_COLUMNS: Final[tuple[ImportColumn, ...]] = (
    ImportColumn(
        "display_id",
        "Requirement ID",
        aliases=("ID",),
        note="Optional. Kept when it looks like REQ_000123 and is not already used; otherwise "
        "the next id is assigned. Importing never changes an existing requirement.",
    ),
    ImportColumn(
        "title",
        "Title",
        mandatory=True,
        note="At least 5 characters.",
        example=REQUIREMENT_EXAMPLE_TITLE,
    ),
    ImportColumn(
        "description",
        "Description",
        note="Optional. Markdown.",
        example="The customer can see how the amount was worked out.",
    ),
    ImportColumn(
        "requirement_type",
        "Type",
        aliases=("Requirement Type",),
        enum="Type",
        note="Optional.",
        example="Functional",
    ),
    ImportColumn("priority", "Priority", enum="Priority", note="Optional.", example="Medium"),
    ImportColumn(
        "status", "Status", enum="Status", note="Optional. Draft by default.", example="Draft"
    ),
    ImportColumn(
        "owner",
        "Owner Email",
        aliases=("Owner",),
        note="Optional. The email of an active project member.",
    ),
    ImportColumn(
        "criteria",
        "Acceptance Criteria",
        aliases=("Criteria",),
        note="Optional. One per line in the cell (Alt+Enter in Excel).",
        example="Shows each deduction\nCan be downloaded",
    ),
    ImportColumn(
        "task",
        "Task",
        aliases=("Task ID",),
        note="Optional. The id of one task of this project, e.g. TASK_000001. Without it the "
        "requirement goes to 'Unassigned requirements'.",
    ),
)

# --- Repository test case (ADR-166) ----------------------------------------------------
# The same 22-field template as a project test case, so a file exported from a project (or
# from the repository) imports here. Differences: eight columns must be in the file (ADR-172:
# Test Case ID, Domain, Product, Module, Scenario Description, Description, Test Steps and
# Expected Result; every other column is optional, in any order), there is no project,
# assignee or task, and the position is Domain / Product / Sub-product plus the Module and
# Sub Module columns.

_REPO_ONLY_DROPPED: Final[frozenset[str]] = frozenset({"project", "task", "assignee"})
_REPO_MANDATORY: Final[frozenset[str]] = frozenset(
    {
        "display_id",
        "domain",
        "product",
        "module",
        "scenario_description",
        "description",
        "steps",
        "expected_result",
    }
)
# Extra header spellings (other tools, hand-made sheets) accepted for repository files only.
_REPO_ALIASES: Final[dict[str, tuple[str, ...]]] = {
    "display_id": ("TC No", "TC Number", "Test Case No", "Test Case Number", "Test ID"),
    "requirement_ref": ("Req ID", "Requirement No", "Story ID", "Jira ID", "BRD Reference"),
    "module": ("Feature", "Functionality", "Functional Area", "Area", "Component", "Screen"),
    "title": (
        "Test Case Name",
        "Test Name",
        "Test Case Summary",
        "Summary",
        "Test Scenario Name",
        "Test Case Objective",
        "Objective",
    ),
    "description": ("Test Case Description", "Details", "Purpose", "Scenario Details"),
    "test_type": ("Type", "Testing Type", "Test Category", "Category"),
    "priority": ("Test Priority", "Prio", "Importance", "Criticality"),
    "severity": ("Sev", "Impact"),
    "automation_status": ("Automation", "Automated", "Automation State", "Execution Type"),
    "environment": ("Env", "Test Environment", "Platform", "Browser"),
    "preconditions": ("Pre-requisite", "Pre Condition", "Pre-conditions", "Pre Requisites"),
    "test_data": ("Input Data", "Input", "Data"),
    "steps": (
        "Test Steps",
        "Steps to Execute",
        "Steps to Reproduce",
        "Test Procedure",
        "Procedure",
        "Execution Steps",
        "Action",
        "Actions",
    ),
    "expected_result": (
        "Expected",
        "Expected Results",
        "Expected Outcome",
        "Expected Behaviour",
        "Expected Behavior",
        "Expected Output",
    ),
    "postconditions": ("Post Condition", "Post-conditions", "Post Requisites"),
    "scenario_description": ("Test Scenario", "Scenario"),
    "domain": ("Business Domain", "Vertical", "Industry"),
    "product": ("Product Name", "Application", "Application Name", "Application Under Test"),
    "sub_product": ("Sub Product", "Subproduct", "Sub-Product"),
}
_REPO_NOTES: Final[dict[str, str]] = {
    "description": "Required. What the test case checks. Markdown.",
    "scenario_description": "Required. The scenario the test case belongs to.",
    "steps": "Required. One step per line: 'N. action | test data | expected result'. A test "
    "case may also span several rows, one step per row, repeating (or merging) its id.",
    "expected_result": "Required. The overall expected result.",
    "domain": "Required. Created when it does not exist yet.",
    "product": "Required. Created when it does not exist yet.",
    "display_id": "Required column. The id of an existing repository test case updates it "
    "when 'Update existing' is chosen; a new case keeps the id when it looks like TC_000123 and "
    "is free, otherwise the next id is assigned. May be empty for a new case.",
    "module": "Required. A module of the product, or 'Module/Submodule'. Missing nodes are "
    "created.",
    "title": "5 to 255 characters.",
    "status": "Imported cases start as Draft; approval follows the review workflow. "
    "Exported for information; ignored on import.",
}
_REPO_POSITION: Final[tuple[ImportColumn, ...]] = (
    ImportColumn(
        "domain",
        "Domain",
        extra=True,
        note="Optional. Created when it does not exist yet.",
        example="Insurance",
    ),
    ImportColumn(
        "product",
        "Product",
        extra=True,
        note="Optional; needs a Domain. Created when it does not exist yet.",
        example="Motor",
    ),
    ImportColumn(
        "sub_product",
        "Sub-product",
        aliases=("Sub Product",),
        extra=True,
        note="Optional; needs a Product.",
    ),
)


def _repository_columns() -> tuple[ImportColumn, ...]:
    from dataclasses import replace

    out: list[ImportColumn] = []
    for col in TEST_CASE_COLUMNS:
        if col.key in _REPO_ONLY_DROPPED:
            continue
        col = replace(
            col,
            mandatory=col.key in _REPO_MANDATORY,
            readonly=col.readonly or col.key == "status",
            note=_REPO_NOTES.get(col.key, col.note),
            example="Claims" if col.key == "module" else col.example,
            aliases=col.aliases + _REPO_ALIASES.get(col.key, ()),
        )
        out.append(col)
        if col.key == "display_id":
            out.extend(
                replace(
                    p,
                    aliases=p.aliases + _REPO_ALIASES.get(p.key, ()),
                    mandatory=p.key in _REPO_MANDATORY,
                    note=_REPO_NOTES.get(p.key, p.note),
                )
                for p in _REPO_POSITION
            )
    return tuple(out)


REPOSITORY_CASE_COLUMNS: Final[tuple[ImportColumn, ...]] = _repository_columns()

COLUMNS_BY_KIND: Final[dict[str, tuple[ImportColumn, ...]]] = {
    "test_case": TEST_CASE_COLUMNS,
    "repository_case": REPOSITORY_CASE_COLUMNS,
    "defect": DEFECT_COLUMNS,
    "requirement": REQUIREMENT_COLUMNS,
}


def build_header_index(kind: str) -> dict[str, str]:
    """normalised header -> column key, for every label, key and alias of the module."""
    index: dict[str, str] = {}
    columns = list(COLUMNS_BY_KIND[kind])
    if kind in ("test_case", "repository_case"):
        columns += list(TC_IMPORT_ONLY)
    for col in columns:
        for name in (col.header, col.key, *col.aliases):
            index.setdefault(normalise_header(name), col.key)
    return index


_DECORATION = re.compile(r"\([^)]*\)|\[[^\]]*\]|\*")
FUZZY_CUTOFF: Final[float] = 86.0
FUZZY_MIN_LENGTH: Final[int] = 5


def clean_header(value: str) -> str:
    """'Priority *' and 'Title (mandatory)' are the header 'Priority' / 'Title'."""
    return _DECORATION.sub(" ", value).strip() or value.strip()


def match_header(label: str, index: dict[str, str]) -> tuple[str | None, str | None]:
    """The field a header of a file stands for, and how it was recognised: ``exact`` (a label,
    key or alias, ignoring case and punctuation, and a trailing '*' or '(...)'), ``similar``
    (a close spelling such as 'Expcted Result') or ``None``. A similar match needs a clear
    winner, so two fields never compete for the same header."""
    for candidate in (label, clean_header(label)):
        found = index.get(normalise_header(candidate))
        if found is not None:
            return found, "exact"
    norm = normalise_header(clean_header(label))
    if len(norm) < FUZZY_MIN_LENGTH:
        return None, None
    from rapidfuzz import fuzz

    best: dict[str, float] = {}
    for name, key in index.items():
        if len(name) < FUZZY_MIN_LENGTH:
            continue
        score = fuzz.ratio(norm, name)
        if score >= FUZZY_CUTOFF and score > best.get(key, 0.0):
            best[key] = score
    if not best:
        return None, None
    ranked = sorted(best.items(), key=lambda item: item[1], reverse=True)
    if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < 4:
        return None, None
    return ranked[0][0], "similar"
