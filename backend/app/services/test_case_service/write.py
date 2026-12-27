"""Creating, editing, bulk-updating, duplicating and deleting test cases."""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.audit_diff import audit_diff
from app.core.concurrency import bump_row_version, check_row_version
from app.core.db import set_tenant_context
from app.core.errors import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationAppError,
)
from app.core.field_standards import (
    DEFAULT_AUTOMATION_STATUS,
)
from app.models.execution import TestRunCase
from app.models.test_case import TestCase, TestCaseVersion, TestCaseVersionStep
from app.models.test_module import TestModule
from app.schemas.test_case import (
    BulkItemResult,
    StepIn,
    StepOut,
    TestCaseBulkUpdateRequest,
    TestCaseBulkUpdateResult,
    TestCaseCreateRequest,
    TestCaseUpdateRequest,
)
from app.services import (
    display_id_service,
    field_option_service,
    requirement_links,
)
from app.services.test_case_service.common import (
    _authorize_case_access,
    _blank,
    _get_current_version,
    _get_project_or_404,
    _get_test_case_or_404,
    _notify_assignee,
    _require_project_access,
    _steps_for_version,
)


def _validate_module(db: Session, tenant_id: UUID, project_id: UUID, module_id: UUID) -> None:
    module = db.execute(
        select(TestModule).where(
            TestModule.tenant_id == tenant_id,
            TestModule.id == module_id,
            TestModule.project_id == project_id,
        )
    ).scalar_one_or_none()
    if module is None:
        raise NotFoundError("module_id must belong to this test case's project")


def missing_for_review(case: TestCase, version: TestCaseVersion, step_count: int) -> dict[str, str]:
    """ADR-116 (moved from create to submit in Stage 2 / 3.4): the mandatory fields of a
    test case. A draft may be saved without them; a review may not. One message per
    missing field so the response can name them all (`error.fields`). The Repository
    applies the same rule to its own cases (`repository_approval_service`)."""
    missing: dict[str, str] = {}
    if case.module_id is None:
        missing["module_id"] = "Module is required"
    if _blank(version.prerequisite):
        missing["preconditions"] = "Preconditions are required"
    if _blank(version.test_data):
        missing["test_data"] = "Test data is required"
    if _blank(version.expected_result):
        missing["expected_result"] = "Expected result is required"
    if step_count < 1:
        missing["steps"] = "At least one step is required"
    return missing


def _validate_option_fields(
    db: Session,
    tenant_id: UUID,
    *,
    test_type: str | None,
    severity: str | None,
    current_test_type: str | None = None,
    current_severity: str | None = None,
) -> None:
    """Test type and severity come from the tenant's configured options; a value a
    case already carries may be re-sent unchanged even if the option was removed."""
    if test_type is not None and test_type != current_test_type:
        field_option_service.validate_code(db, tenant_id, "test_type", test_type)
    if severity is not None and severity != current_severity:
        field_option_service.validate_code(db, tenant_id, "test_case_severity", severity)


def _write_version(
    db: Session,
    tenant_id: UUID,
    case: TestCase,
    title: str,
    description: str,
    steps: list[StepIn],
    actor_user_id: UUID,
    scenario_id: str | None = None,
    scenario_description: str | None = None,
    prerequisite: str | None = None,
    test_data: str | None = None,
    postconditions: str | None = None,
    expected_result: str | None = None,
) -> TestCaseVersion:
    next_number = (
        db.execute(
            select(TestCaseVersion.version_number)
            .where(TestCaseVersion.test_case_id == case.id)
            .order_by(TestCaseVersion.version_number.desc())
        )
        .scalars()
        .first()
        or 0
    ) + 1

    version = TestCaseVersion(
        tenant_id=tenant_id,
        test_case_id=case.id,
        version_number=next_number,
        title=title,
        description=description,
        scenario_id=scenario_id,
        scenario_description=scenario_description,
        prerequisite=prerequisite,
        test_data=test_data,
        postconditions=postconditions,
        expected_result=expected_result,
        created_by=actor_user_id,
    )
    db.add(version)
    db.flush()

    _add_steps(db, tenant_id, version.id, steps)
    case.current_version_id = version.id
    return version


def _add_steps(db: Session, tenant_id: UUID, version_id: UUID, steps: list[StepIn]) -> None:
    """Steps are numbered 1..n from their position in the list (a reorder is the
    same list in a new order); any `step_no` the caller sent is ignored."""
    for i, step in enumerate(steps, start=1):
        db.add(
            TestCaseVersionStep(
                tenant_id=tenant_id,
                test_case_version_id=version_id,
                step_number=i,
                action=step.action,
                expected=step.expected,
                test_data=step.test_data,
            )
        )
    db.flush()


def _steps_summary(steps: Sequence[StepIn | StepOut]) -> str:
    """Compact text of a step list for the audit diff (truncated by audit_diff)."""
    parts = []
    for i, s in enumerate(steps, start=1):
        data = f" [{s.test_data}]" if s.test_data else ""
        parts.append(f"{i}. {s.action} -> {s.expected}{data}")
    return f"{len(steps)} steps: " + " | ".join(parts)


def _case_snapshot(
    case: TestCase, version: TestCaseVersion | None, steps: Sequence[StepIn | StepOut] | None
) -> dict[str, Any]:
    """The tracked fields of a case as plain values, for the audit before/after."""
    snap: dict[str, Any] = {
        "title": case.title,
        "priority": case.priority,
        "assignee_id": case.assignee_id,
        "module_id": case.module_id,
        "test_type": case.test_type,
        "severity": case.severity,
        "automation_status": case.automation_status,
        "environment": case.environment,
        "requirement_ref": case.requirement_ref,
    }
    if version is not None:
        snap.update(
            description=version.description,
            preconditions=version.prerequisite,
            test_data=version.test_data,
            expected_result=version.expected_result,
            postconditions=version.postconditions,
            scenario_id=version.scenario_id,
            scenario_description=version.scenario_description,
        )
    if steps is not None:
        snap["steps"] = _steps_summary(steps)
    return snap


def create_test_case(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    project_id: UUID,
    req: TestCaseCreateRequest,
) -> TestCase:
    project = _get_project_or_404(db, tenant_id, project_id)
    _require_project_access(db, project, role_code, actor_user_id)
    priority = req.priority or field_option_service.default_code(
        db, tenant_id, "test_case_priority"
    )
    field_option_service.validate_code(db, tenant_id, "test_case_priority", priority)
    _validate_option_fields(db, tenant_id, test_type=req.test_type, severity=req.severity)
    if req.module_id is not None:
        _validate_module(db, tenant_id, project_id, req.module_id)

    display_seq, display_id = display_id_service.next_display_id(db, tenant_id, "test_case")
    case = TestCase(
        tenant_id=tenant_id,
        project_id=project_id,
        title=req.title,
        priority=priority,
        status="draft",
        assignee_id=req.assignee_id,
        module_id=req.module_id,
        created_by=actor_user_id,
        display_seq=display_seq,
        display_id=display_id,
        test_type=req.test_type,
        severity=req.severity,
        automation_status=req.automation_status or DEFAULT_AUTOMATION_STATUS,
        environment=req.environment,
        requirement_ref=req.requirement_ref,
    )
    db.add(case)
    db.flush()

    version = _write_version(
        db,
        tenant_id,
        case,
        req.title,
        req.description or "",
        req.steps,
        actor_user_id,
        req.scenario_id,
        req.scenario_description,
        req.preconditions,
        req.test_data,
        req.postconditions,
        req.expected_result,
    )

    if req.assignee_id is not None:
        _notify_assignee(db, tenant_id, actor_user_id, req.assignee_id, case)
    requirement_links.link_by_reference(
        db, tenant_id, actor_user_id, project_id, [(case.id, case.requirement_ref)]
    )

    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="testcase.created",
        entity_type="test_case",
        entity_id=case.id,
        metadata={
            "title": case.title,
            "project_id": str(project_id),
            "display_id": case.display_id,
            # from None to the initial values (long text is truncated).
            "changes": audit_diff({}, _case_snapshot(case, version, req.steps)),
        },
    )
    db.commit()
    return case


# Fields whose change counts as a content edit (versioned, ADR-003/ADR-020).
_CONTENT_KEYS = (
    "title",
    "description",
    "scenario_id",
    "scenario_description",
    "preconditions",
    "test_data",
    "expected_result",
    "postconditions",
    "steps",
)


def _has_run_results(db: Session, version_id: UUID) -> bool:
    """Whether any run, including a deleted one, points to this version."""
    return (
        db.execute(
            select(TestRunCase.id).where(TestRunCase.test_case_version_id == version_id).limit(1)
        ).first()
        is not None
    )


def update_test_case(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    test_case_id: UUID,
    req: TestCaseUpdateRequest,
) -> TestCase:
    case = _get_test_case_or_404(db, tenant_id, test_case_id, for_update=True)
    _authorize_case_access(db, tenant_id, role_code, actor_user_id, case)

    changes = req.model_dump(exclude_unset=True)
    check_row_version(case, changes.pop("expected_version", None), "test case")
    changes.pop("test_data_format", None)  # a hint about the request, not a field
    # The display id never changes. Echoing the current value back (a form that
    # re-sends the whole record) is harmless; any other value is refused.
    sent_display_id = changes.pop("display_id", None)
    if sent_display_id is not None and sent_display_id != case.display_id:
        raise ValidationAppError(
            "display_id is immutable and cannot be changed", fields={"display_id": "immutable"}
        )

    # ADR-070 rule A: priority / assignee / module (and, ADR-116, test type,
    # severity, automation status, environment, requirement ref) are metadata of
    # the case, not of the approved test content. Editing ONLY those never forks a
    # new version and never un-approves the case; any change to the content
    # (title, description, steps, scenario, preconditions, test data, expected
    # result, postconditions) still follows ADR-020 exactly as before. (Computed
    # below, once the new content values are resolved.)
    current_version = _get_current_version(db, case)
    current_steps_out = _steps_for_version(db, current_version.id)
    before = _case_snapshot(case, current_version, current_steps_out)

    # Legacy rows may have empty "mandatory" fields; an update is only refused when
    # it CLEARS a value the case has (never merely because a legacy value is empty).
    cleared: dict[str, str] = {}
    if "module_id" in changes and changes["module_id"] is None and case.module_id is not None:
        cleared["module_id"] = "Module cannot be cleared"
    for key, label, current in (
        ("preconditions", "Preconditions", current_version.prerequisite),
        ("test_data", "Test data", current_version.test_data),
        ("expected_result", "Expected result", current_version.expected_result),
    ):
        if key in changes and _blank(changes[key]) and not _blank(current):
            cleared[key] = f"{label} cannot be cleared"
    if "priority" in changes and not changes["priority"]:
        cleared["priority"] = "Priority cannot be empty"
    if cleared:
        raise ValidationAppError(
            "Required fields cannot be cleared: " + ", ".join(cleared), fields=cleared
        )

    new_title: str = req.title if req.title is not None else current_version.title
    new_description: str = (
        req.description if req.description is not None else current_version.description
    )
    new_scenario_id = req.scenario_id if "scenario_id" in changes else current_version.scenario_id
    new_scenario_description = (
        req.scenario_description
        if "scenario_description" in changes
        else current_version.scenario_description
    )
    new_prerequisite = (
        req.preconditions if "preconditions" in changes else current_version.prerequisite
    )
    new_test_data = req.test_data if "test_data" in changes else current_version.test_data
    new_postconditions = (
        req.postconditions if "postconditions" in changes else current_version.postconditions
    )
    new_expected_result = (
        req.expected_result if "expected_result" in changes else current_version.expected_result
    )
    new_steps: list[StepIn]
    if req.steps is not None:
        new_steps = req.steps
    else:
        new_steps = [
            StepIn(action=s.action, expected=s.expected, test_data=s.test_data)
            for s in current_steps_out
        ]

    # A content field only counts as changed if its value actually differs --
    # a form that re-submits the unchanged content alongside a new priority
    # or assignee is still a metadata-only edit.
    current_steps = [(st.action, st.expected, st.test_data) for st in current_steps_out]
    content_changed = (
        new_title != current_version.title
        or new_description != current_version.description
        or new_scenario_id != current_version.scenario_id
        or new_scenario_description != current_version.scenario_description
        or new_prerequisite != current_version.prerequisite
        or new_test_data != current_version.test_data
        or new_postconditions != current_version.postconditions
        or new_expected_result != current_version.expected_result
        or [(st.action, st.expected, st.test_data) for st in new_steps] != current_steps
    )
    was_approved = case.status == "approved" and content_changed
    # ADR-135: a version a run points to is history. It is never edited in place.
    if content_changed and case.status == "deprecated":
        raise ConflictError(
            "This test case is deprecated, so its steps and content can no longer change. "
            "Past results keep the text they were run against. Duplicate it to continue "
            "from a copy."
        )
    needs_new_version = content_changed and (
        was_approved or _has_run_results(db, current_version.id)
    )

    if "priority" in changes:
        field_option_service.validate_code(db, tenant_id, "test_case_priority", changes["priority"])
    _validate_option_fields(
        db,
        tenant_id,
        test_type=changes.get("test_type"),
        severity=changes.get("severity"),
        current_test_type=case.test_type,
        current_severity=case.severity,
    )
    if "module_id" in changes and changes["module_id"] is not None:
        _validate_module(db, tenant_id, case.own_project_id, changes["module_id"])

    if not content_changed:
        pass  # metadata-only edit: nothing to version (rule A, see above)
    elif needs_new_version:
        # ADR-020: any content edit to an approved case forks a new version and
        # reverts to draft, pending re-approval. The previous version row and its
        # steps are left untouched (immutable snapshots, ADR-003). The same
        # happens to any other version that has results (ADR-135).
        _write_version(
            db,
            tenant_id,
            case,
            new_title,
            new_description,
            new_steps,
            actor_user_id,
            new_scenario_id,
            new_scenario_description,
            new_prerequisite,
            new_test_data,
            new_postconditions,
            new_expected_result,
        )
        if was_approved:
            case.status = "draft"
    else:
        # ADR-020: draft/ready_for_review edits mutate the current version
        # in place -- no run points to it (checked above).
        current_version.title = new_title
        current_version.description = new_description
        current_version.scenario_id = new_scenario_id
        current_version.scenario_description = new_scenario_description
        current_version.prerequisite = new_prerequisite
        current_version.test_data = new_test_data
        current_version.postconditions = new_postconditions
        current_version.expected_result = new_expected_result
        if "steps" in changes:
            db.query(TestCaseVersionStep).filter(
                TestCaseVersionStep.test_case_version_id == current_version.id
            ).delete()
            db.flush()
            _add_steps(db, tenant_id, current_version.id, new_steps)

    if "title" in changes and changes["title"] is not None:
        case.title = changes["title"]
    if "priority" in changes:
        case.priority = changes["priority"]
    if "assignee_id" in changes:
        previous_assignee_id = case.assignee_id
        case.assignee_id = changes["assignee_id"]
        if case.assignee_id is not None and case.assignee_id != previous_assignee_id:
            _notify_assignee(db, tenant_id, actor_user_id, case.assignee_id, case)
    if "module_id" in changes and changes["module_id"] is not None:
        case.module_id = changes["module_id"]
    for key in ("test_type", "severity", "environment", "requirement_ref"):
        if key in changes:
            setattr(case, key, changes[key])
    if "automation_status" in changes:
        # Never NULL: clearing falls back to the default.
        case.automation_status = changes["automation_status"] or DEFAULT_AUTOMATION_STATUS

    if "requirement_ref" in changes:
        requirement_links.link_by_reference(
            db, tenant_id, actor_user_id, case.project_id, [(case.id, case.requirement_ref)]
        )

    after_version = _get_current_version(db, case)
    after = _case_snapshot(case, after_version, new_steps)
    # Steps are summarised in the snapshot, so `content_changed` covers them.
    if content_changed or after != before:
        bump_row_version(case)
    diff = audit_diff(before, after)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="testcase.updated",
        entity_type="test_case",
        entity_id=case.id,
        metadata={
            "reverted_to_draft": was_approved,
            "fields": sorted(changes),
            "changes": diff,
        },
    )
    db.commit()
    return case


def bulk_update_metadata(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    req: TestCaseBulkUpdateRequest,
    access: Callable[[UUID], tuple[str, set[str]]],
) -> TestCaseBulkUpdateResult:
    """ADR-070: apply a priority and/or assignee change to many test cases,
    one item at a time through `update_test_case` (so project access, the
    priority option check, assignee notification, audit entry and the
    no-version-fork rule are all inherited, not re-implemented). `access`
    gives the caller's tier and permissions on an item's project (ADR-143). A failure on one
    item (no permission, not in project, bad assignee) is reported for that
    item and does not stop the rest."""
    fields = req.model_fields_set & {"priority", "assignee_id"}
    if not fields:
        raise ValidationAppError("Choose a priority or an assignee to apply")
    if "priority" in fields and req.priority is None:
        raise ValidationAppError("Priority cannot be empty")

    update_kwargs: dict = {}
    if "priority" in fields:
        update_kwargs["priority"] = req.priority
    if "assignee_id" in fields:
        update_kwargs["assignee_id"] = req.assignee_id

    results: list[BulkItemResult] = []
    for test_case_id in dict.fromkeys(req.test_case_ids):
        # The RLS tenant GUC is transaction-local and resets on COMMIT
        # (ADR-007): each update_test_case below commits, so re-assert it
        # before every item.
        set_tenant_context(db, str(tenant_id))
        try:
            case = _get_test_case_or_404(db, tenant_id, test_case_id)
            item_role, permissions = access(case.own_project_id)
            if "testcase.edit" not in permissions:
                raise ForbiddenError("Missing permission: testcase.edit")
            update_test_case(
                db,
                tenant_id,
                item_role,
                actor_user_id,
                test_case_id,
                TestCaseUpdateRequest(**update_kwargs),
            )
            results.append(BulkItemResult(test_case_id=test_case_id, ok=True))
        except AppError as exc:
            db.rollback()
            set_tenant_context(db, str(tenant_id))
            results.append(BulkItemResult(test_case_id=test_case_id, ok=False, error=exc.message))

    updated = sum(1 for r in results if r.ok)
    return TestCaseBulkUpdateResult(updated=updated, failed=len(results) - updated, results=results)


def delete_test_case(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    test_case_id: UUID,
    *,
    can_delete: bool = True,
) -> None:
    """ADR-116: SOFT delete (`deleted_at` / `deleted_by`; the ORM hook then hides the
    case from lists, search, counts, reports, exports and uniqueness checks).

    Runs, run cases, defects, versions, comments and attachments are kept, so the
    execution history of a deleted case stays readable by id (Admin / Manager) and
    the display id is never reused. The old guard that refused deletion once a case
    had runs or defects is gone for that reason.

    `can_delete` is the caller's `testcase.delete` permission (project-role overrides
    applied by the route). Without it a Tester-tier caller may still delete their own
    draft, exactly as before."""
    case = _get_test_case_or_404(db, tenant_id, test_case_id)
    _authorize_case_access(db, tenant_id, role_code, actor_user_id, case)

    if not can_delete:
        if role_code == "tester":
            if not (case.status == "draft" and case.created_by == actor_user_id):
                raise ForbiddenError("Testers may only delete their own draft test cases")
        else:
            raise ForbiddenError("Missing permission: testcase.delete")

    case.deleted_at = datetime.now(UTC)
    case.deleted_by = actor_user_id

    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="testcase.deleted",
        entity_type="test_case",
        entity_id=test_case_id,
        metadata={
            "soft": True,
            "display_id": case.display_id,
            "title": case.title,
            "status": case.status,
        },
    )
    db.commit()


def duplicate_test_case(
    db: Session, tenant_id: UUID, role_code: str, actor_user_id: UUID, test_case_id: UUID
) -> TestCase:
    """ADR-116: copy the DEFINITION of a case into a new draft with a new display id
    and the title suffixed ' (Copy)'. Executions, defects, comments, attachments,
    requirement links and custom field values are not copied; the assignee and
    reviewer are not carried over."""
    source = _get_test_case_or_404(db, tenant_id, test_case_id)
    _authorize_case_access(db, tenant_id, role_code, actor_user_id, source)
    version = _get_current_version(db, source)
    steps = _steps_for_version(db, version.id)

    suffix = " (Copy)"
    title = source.title[: 255 - len(suffix)] + suffix
    display_seq, display_id = display_id_service.next_display_id(db, tenant_id, "test_case")
    case = TestCase(
        tenant_id=tenant_id,
        project_id=source.project_id,
        title=title,
        priority=source.priority,
        status="draft",
        module_id=source.module_id,
        created_by=actor_user_id,
        display_seq=display_seq,
        display_id=display_id,
        test_type=source.test_type,
        severity=source.severity,
        automation_status=source.automation_status or DEFAULT_AUTOMATION_STATUS,
        environment=source.environment,
        requirement_ref=source.requirement_ref,
    )
    db.add(case)
    db.flush()
    _write_version(
        db,
        tenant_id,
        case,
        title,
        version.description,
        [StepIn(action=s.action, expected=s.expected, test_data=s.test_data) for s in steps],
        actor_user_id,
        version.scenario_id,
        version.scenario_description,
        version.prerequisite,
        version.test_data,
        version.postconditions,
        version.expected_result,
    )
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="testcase.duplicated",
        entity_type="test_case",
        entity_id=case.id,
        metadata={
            "source_test_case_id": str(source.id),
            "source_display_id": source.display_id,
            "display_id": case.display_id,
            "title": title,
        },
    )
    db.commit()
    return case
