"""Creating a defect (including from a failed run case)."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.audit_diff import audit_diff
from app.core.errors import NotFoundError, ValidationAppError
from app.core.field_standards import (
    CREATE_DEFECT_STATUSES,
)
from app.models.defect import Defect
from app.models.execution import ExecutionStep, TestRun, TestRunCase
from app.models.test_asset import Build, Release
from app.models.test_case import Attachment, TestCase, TestCaseVersion, TestCaseVersionStep
from app.schemas.defect import (
    DefectCreateRequest,
    ReproStepIn,
)
from app.services import (
    display_id_service,
    task_service,
)
from app.services.defect_service.access import _get_project_or_404, _require_project_access
from app.services.defect_service.links import insert_link
from app.services.defect_service.snapshot import _check_fix_build_release, _release_named, _snapshot
from app.services.defect_service.steps import _steps_from_request, render_steps_text, steps_to_json
from app.services.defect_service.validation import (
    _blank,
    _check_asset,
    _check_assignee,
    _check_environment_id,
    _check_module,
    _check_option,
    _enforce_environment_rules,
    _fields_error,
    _md,
    _plain,
)

# --- create -----------------------------------------------------------------------------


@dataclass
class Origin:
    """What a defect raised from an execution inherits from it."""

    project_id: UUID
    test_run_id: UUID
    run_id_name: str
    run_case: TestRunCase | None
    test_case_id: UUID | None
    test_case_display_id: str | None = None
    test_case_title: str | None = None
    version_number: int | None = None
    test_case_version_id: UUID | None = None
    version_step_id: UUID | None = None
    failing_exec_step_id: UUID | None = None
    failing_step_number: int | None = None
    title: str | None = None
    description: str | None = None
    preconditions: str | None = None
    steps: list[ReproStepIn] = field(default_factory=list)
    expected: str | None = None
    actual: str | None = None
    environment: str | None = None
    module_id: UUID | None = None
    executed_by: UUID | None = None
    executed_at: datetime | None = None
    evidence_step_ids: list[UUID] = field(default_factory=list)


def origin_from_run_case(
    db: Session, run_case: TestRunCase, *, step: ExecutionStep | None = None
) -> Origin:
    """The shared derivation of a defect raised from a (failed) run case; `step` pins the
    failing step when the caller named one, else the first failed step is used."""
    run = db.execute(select(TestRun).where(TestRun.id == run_case.test_run_id)).scalar_one()
    case_ = db.execute(
        select(TestCase)
        .where(TestCase.id == run_case.test_case_id)
        .execution_options(include_deleted=True)
    ).scalar_one()
    version = db.execute(
        select(TestCaseVersion).where(TestCaseVersion.id == run_case.test_case_version_id)
    ).scalar_one()
    version_steps = list(
        db.execute(
            select(TestCaseVersionStep)
            .where(TestCaseVersionStep.test_case_version_id == version.id)
            .order_by(TestCaseVersionStep.step_number)
        ).scalars()
    )
    exec_steps = {
        s.test_case_version_step_id: s
        for s in db.execute(
            select(ExecutionStep).where(ExecutionStep.test_run_case_id == run_case.id)
        ).scalars()
    }
    failing: TestCaseVersionStep | None = None
    failing_exec: ExecutionStep | None = None
    if step is not None:
        failing_exec = step
        failing = next((v for v in version_steps if v.id == step.test_case_version_step_id), None)
    else:
        for vs in version_steps:
            es = exec_steps.get(vs.id)
            if es is not None and es.verdict == "fail":
                failing, failing_exec = vs, es
                break

    steps: list[ReproStepIn] = []
    for vs in version_steps:
        steps.append(
            ReproStepIn(
                action=vs.action,
                test_data=vs.test_data,
                expected_result=vs.expected,
                failed=failing is not None and vs.id == failing.id,
            )
        )
        if failing is not None and vs.id == failing.id:
            break  # reproduction ends at the failing step

    label = f"{case_.display_id} – {case_.title}" if case_.display_id else case_.title
    desc = (
        f"Raised from the failed execution of {label} (version {version.version_number}) "
        f'in test run "{run.name}".'
    )
    if failing is not None:
        desc += f" Step {failing.step_number} failed: {failing.action}"
    return Origin(
        project_id=run.project_id,
        test_run_id=run.id,
        run_id_name=run.name,
        run_case=run_case,
        test_case_id=case_.id,
        test_case_display_id=case_.display_id,
        test_case_title=case_.title,
        version_number=version.version_number,
        test_case_version_id=run_case.test_case_version_id,
        version_step_id=failing.id if failing else None,
        failing_exec_step_id=failing_exec.id if failing_exec else None,
        failing_step_number=failing.step_number if failing else None,
        title=f"{label} failed"[:255],
        description=desc,
        preconditions=version.prerequisite,
        steps=steps,
        expected=(failing.expected if failing else None) or version.expected_result,
        actual=run_case.actual_result or (failing_exec.actual_result if failing_exec else None),
        environment=case_.environment,
        module_id=case_.module_id,
        executed_by=run_case.executed_by or (failing_exec.executed_by if failing_exec else None),
        executed_at=run_case.executed_at or run_case.completed_at,
        evidence_step_ids=[es.id for es in exec_steps.values()],
    )


def _resolve_origin(db: Session, tenant_id: UUID, req: DefectCreateRequest) -> Origin | None:
    """The execution a defect is raised from (a step, a run case, or just a run)."""
    if req.execution_step_id is not None:
        step = db.execute(
            select(ExecutionStep).where(
                ExecutionStep.tenant_id == tenant_id, ExecutionStep.id == req.execution_step_id
            )
        ).scalar_one_or_none()
        if step is None:
            raise NotFoundError("Execution step not found")
        run_case = db.execute(
            select(TestRunCase).where(TestRunCase.id == step.test_run_case_id)
        ).scalar_one()
        origin = origin_from_run_case(db, run_case, step=step)
        version_step = db.execute(
            select(TestCaseVersionStep).where(
                TestCaseVersionStep.id == step.test_case_version_step_id
            )
        ).scalar_one()
        # FR-EXEC-003's auto-suggested title and expected result (step-level creation).
        origin.title = f"Step {version_step.step_number} Failed: {version_step.action}"
        origin.expected = version_step.expected
        origin.version_step_id = step.test_case_version_step_id
        return origin
    if req.test_run_case_id is not None:
        found_case = db.execute(
            select(TestRunCase).where(
                TestRunCase.tenant_id == tenant_id, TestRunCase.id == req.test_run_case_id
            )
        ).scalar_one_or_none()
        if found_case is None:
            raise NotFoundError("Test run case not found")
        return origin_from_run_case(db, found_case)
    if req.test_run_id is not None:
        run_only = db.execute(
            select(TestRun).where(TestRun.tenant_id == tenant_id, TestRun.id == req.test_run_id)
        ).scalar_one_or_none()
        if run_only is None:
            raise NotFoundError("Test run not found")
        return Origin(
            project_id=run_only.project_id,
            test_run_id=run_only.id,
            run_id_name=run_only.name,
            run_case=None,
            test_case_id=None,
        )
    return None


def project_of_new_defect(db: Session, tenant_id: UUID, req: DefectCreateRequest) -> UUID:
    """The project a new defect would belong to."""
    origin = _resolve_origin(db, tenant_id, req)
    if origin is not None:
        return origin.project_id
    assert req.project_id is not None  # enforced by the schema validator
    return req.project_id


def enforce_create_requirements(req: DefectCreateRequest, merged: dict[str, Any]) -> None:
    """ADR-118: the API-level mandatory fields of a NEW defect: title, description, at
    least one step to reproduce, expected and actual result, environment, severity and
    priority (status defaults to New; reporter and date are automatic). Called after
    anything an execution supplies is filled in, so the response names every missing
    field (`error.fields`). Never applied to reads, legacy rows or internal creators."""
    missing: dict[str, str] = {}
    if _blank(merged.get("title")):
        missing["title"] = "Title is required"
    if _blank(merged.get("description")):
        missing["description"] = "Description is required"
    if not merged.get("steps"):
        missing["repro_steps"] = "At least one step to reproduce is required"
    if _blank(merged.get("expected_result")):
        missing["expected_result"] = "Expected result is required"
    if _blank(merged.get("actual_result")):
        missing["actual_result"] = "Actual result is required"
    if _blank(merged.get("environment")) and req.environment_id is None:
        missing["environment"] = "Environment is required"
    if _blank(req.severity):
        missing["severity"] = "Severity is required"
    if _blank(req.priority):
        missing["priority"] = "Priority is required"
    if missing:
        raise ValidationAppError("Required fields missing: " + ", ".join(missing), fields=missing)


def _new_case_links(
    db: Session,
    tenant_id: UUID,
    project_id: UUID,
    case_ids: list[UUID],
    errors: dict[str, str],
) -> list[TestCase]:
    """Test cases to link on creation: they must exist in this tenant and project
    (soft-deleted cases are invisible to the query)."""
    if not case_ids:
        return []
    wanted = list(dict.fromkeys(case_ids))
    cases = list(
        db.execute(
            select(TestCase).where(TestCase.tenant_id == tenant_id, TestCase.id.in_(wanted))
        ).scalars()
    )
    if {c.id for c in cases} != set(wanted):
        errors["test_case_ids"] = "One or more test cases were not found"
    elif any(c.project_id != project_id for c in cases):
        errors["test_case_ids"] = "Test cases must belong to the defect's project"
    return cases


def create_defect(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    req: DefectCreateRequest,
    *,
    enforce: bool = False,
) -> Defect:
    origin = _resolve_origin(db, tenant_id, req)
    if origin is not None:
        project_id = origin.project_id
    else:
        assert req.project_id is not None  # enforced by the schema validator
        project_id = req.project_id

    project = _get_project_or_404(db, tenant_id, project_id)
    _require_project_access(db, project, role_code, actor_user_id)

    # Whatever the request leaves out is taken from the execution it is raised from.
    def pick(value: Any, inherited: Any) -> Any:
        return value if value is not None else (inherited if origin is not None else None)

    title = req.title or (origin.title if origin else None)
    description = pick(req.description, origin.description if origin else None)
    preconditions = pick(req.preconditions, origin.preconditions if origin else None)
    steps = _steps_from_request(req.repro_steps, req.steps_to_reproduce)
    if steps is None and origin is not None:
        steps = origin.steps
    expected = pick(req.expected_result, origin.expected if origin else None)
    actual = pick(req.actual_result, origin.actual if origin else None)
    environment = req.environment
    if environment is None and req.environment_id is None and origin is not None:
        environment = origin.environment
    module_id = pick(req.module_id, origin.module_id if origin else None)
    merged = {
        "title": title,
        "description": description,
        "steps": steps or [],
        "expected_result": expected,
        "actual_result": actual,
        "environment": environment,
    }
    if enforce:
        enforce_create_requirements(req, merged)

    errors: dict[str, str] = {}
    if _blank(title):
        errors["title"] = "Title is required"
    if _blank(req.severity):
        errors["severity"] = "Severity is required"
    status = req.status or "New"
    if status not in CREATE_DEFECT_STATUSES:
        errors["status"] = (
            f"A new defect starts as {' or '.join(CREATE_DEFECT_STATUSES)}, not '{status}'"
        )
    elif status == "Assigned" and req.assigned_to is None:
        errors["status"] = "Status 'Assigned' needs an assignee (assigned_to)"
    severity = req.severity or ""
    priority = req.priority or "Medium"
    if severity:
        _check_option(db, tenant_id, "defect_severity", severity, "severity", errors)
    _check_option(db, tenant_id, "defect_priority", priority, "priority", errors)
    _check_assignee(db, project, req.assigned_to, errors)
    _check_module(db, tenant_id, project_id, module_id, errors)
    task_service.check_task_for_project(db, tenant_id, project_id, req.task_id, errors)
    _check_asset(
        db, tenant_id, Build, req.found_in_build_id, project_id, "found_in_build_id", errors
    )
    _check_asset(
        db, tenant_id, Release, req.fixed_in_release_id, project_id, "fixed_in_release_id", errors
    )
    _check_asset(
        db, tenant_id, Release, req.target_release_id, project_id, "target_release_id", errors
    )
    _check_asset(
        db, tenant_id, Build, req.fixed_in_build_id, project_id, "fixed_in_build_id", errors
    )
    _check_fix_build_release(db, req.fixed_in_build_id, req.fixed_in_release_id, errors)
    _check_environment_id(db, tenant_id, req.environment_id, errors)
    case_ids = list(req.test_case_ids)
    primary_case_id = req.test_case_id or (origin.test_case_id if origin else None)
    if req.test_case_id is not None:
        case_ids.append(req.test_case_id)
    linked_cases = _new_case_links(db, tenant_id, project_id, case_ids, errors)
    if errors:
        raise _fields_error(errors)

    _enforce_environment_rules(
        db, tenant_id, role_code, project_id, "defect.create", environment, req.environment_id
    )

    step_rows = steps_to_json(steps) if steps else None
    run_case = origin.run_case if origin else None
    display_seq, display_id = display_id_service.next_display_id(db, tenant_id, "defect")
    defect = Defect(
        tenant_id=tenant_id,
        display_seq=display_seq,
        display_id=display_id,
        project_id=project_id,
        test_case_id=primary_case_id,
        test_case_version_id=origin.test_case_version_id if origin else None,
        test_run_id=origin.test_run_id if origin else None,
        test_run_case_id=run_case.id if run_case else None,
        test_case_version_step_id=origin.version_step_id if origin else None,
        title=cast(str, title),
        severity=severity,
        priority=priority,
        status=status,
        description=_md(description),
        preconditions=_md(preconditions),
        repro_steps=step_rows,
        steps_to_reproduce=render_steps_text(step_rows) if step_rows else None,
        actual_result=_md(actual),
        expected_result=_md(expected),
        environment=_plain(environment),
        environment_id=req.environment_id,
        build_found=_plain(req.build_found),
        found_in_build_id=req.found_in_build_id,
        fix_version=_plain(req.fix_version),
        fixed_in_release_id=req.fixed_in_release_id,
        target_release_id=req.target_release_id
        or _release_named(db, tenant_id, project_id, req.fix_version),
        fixed_in_build_id=req.fixed_in_build_id,
        root_cause=req.root_cause,
        root_cause_notes=_md(req.root_cause_notes),
        labels=req.labels or [],
        module_id=module_id,
        task_id=req.task_id,
        assigned_to=req.assigned_to,
        reported_by=actor_user_id,
    )
    db.add(defect)
    db.flush()

    # Unified links: the primary FK covers `test_case_id`; every other case and the
    # run case it was raised from become defect_links rows.
    for linked in linked_cases:
        if linked.id != primary_case_id:
            insert_link(db, tenant_id, defect.id, "test_case", linked.id)
    if run_case is not None:
        insert_link(db, tenant_id, defect.id, "test_run_case", run_case.id)

    copied = 0
    if origin is not None and req.copy_evidence and origin.evidence_step_ids:
        copied = _copy_evidence(db, tenant_id, defect, origin.evidence_step_ids)

    snap = _snapshot(defect)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="defect.created",
        entity_type="defect",
        entity_id=defect.id,
        metadata={
            "title": defect.title,
            "severity": defect.severity,
            "display_id": defect.display_id,
            "test_run_case_id": str(run_case.id) if run_case else None,
            "changes": audit_diff({}, {k: v for k, v in snap.items() if v not in (None, [], "")}),
        },
    )
    if copied:
        record_audit_event(
            db,
            tenant_id=tenant_id,
            user_id=actor_user_id,
            action="defect.attachment_added",
            entity_type="defect",
            entity_id=defect.id,
            metadata={"copied_from_execution": copied},
        )
    db.commit()
    return defect


def _copy_evidence(db: Session, tenant_id: UUID, defect: Defect, step_ids: list[UUID]) -> int:
    """Attachment REFERENCES of the execution (same stored file, new rows owned by the
    defect). Deleting one row never removes a file another row still uses."""
    rows = list(
        db.execute(
            select(Attachment).where(
                Attachment.tenant_id == tenant_id,
                Attachment.owner_type == "execution_step",
                Attachment.owner_id.in_(step_ids),
            )
        ).scalars()
    )
    for row in rows:
        db.add(
            Attachment(
                tenant_id=tenant_id,
                owner_type="defect",
                owner_id=defect.id,
                file_name=row.file_name,
                mime_type=row.mime_type,
                storage_path=row.storage_path,
                size_bytes=row.size_bytes,
                checksum_sha256=row.checksum_sha256,
                uploaded_by=row.uploaded_by,
            )
        )
    return len(rows)
