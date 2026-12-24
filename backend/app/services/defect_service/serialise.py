"""Turning defects into their API shapes."""

from typing import cast
from uuid import UUID

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from app.core.db import set_tenant_context
from app.models.defect import Defect, DefectLink
from app.models.execution import ExecutionStep, TestRun, TestRunCase
from app.models.identity import User
from app.models.project import Project
from app.models.task import Task
from app.models.test_asset import Build, Environment, Release
from app.models.test_case import Attachment, TestCase, TestCaseVersion, TestCaseVersionStep
from app.models.test_module import TestModule
from app.schemas.defect import (
    DefectLinkOut,
    DefectOut,
    DefectStatus,
    ExecutionEvidenceOut,
    LinkableType,
    LinkedTestCaseOut,
    LinkType,
    Priority,
    RootCause,
    Severity,
    Verdict,
)
from app.services import (
    custom_field_service,
    lookups,
    status_label_service,
)
from app.services.defect_service.links import _linked_cases_compact
from app.services.defect_service.sla import compute_aging
from app.services.defect_service.steps import effective_repro_steps

# --- serialisation ----------------------------------------------------------------------


def _execution_evidences(db: Session, defects: list[Defect]) -> dict[UUID, ExecutionEvidenceOut]:
    """Resolves, for a page of defects at once, the originating execution_steps
    row of every step-linked defect that can still be found
    (defect.test_run_id + test_case_id + test_case_version_step_id together pin
    it uniquely, since ExecutionStep has no direct FK back to Defect)."""
    # (defect id, run id, case id, version-step id) for every step-linked defect.
    linked: list[tuple[UUID, UUID, UUID, UUID]] = [
        (d.id, d.test_run_id, d.test_case_id, d.test_case_version_step_id)
        for d in defects
        if d.test_run_id is not None
        and d.test_case_id is not None
        and d.test_case_version_step_id is not None
    ]
    if not linked:
        return {}
    run_case_ids: dict[tuple[UUID, UUID], UUID] = {}
    pairs = list({(run_id, case_id) for _did, run_id, case_id, _step in linked})
    for trc in db.execute(
        select(TestRunCase.id, TestRunCase.test_run_id, TestRunCase.test_case_id).where(
            tuple_(TestRunCase.test_run_id, TestRunCase.test_case_id).in_(pairs)
        )
    ):
        run_case_ids.setdefault((trc.test_run_id, trc.test_case_id), trc.id)
    step_pairs = list(
        {
            (run_case_ids[(run_id, case_id)], step_id)
            for _did, run_id, case_id, step_id in linked
            if (run_id, case_id) in run_case_ids
        }
    )
    if not step_pairs:
        return {}
    steps = {
        (st.test_run_case_id, st.test_case_version_step_id): st
        for st in db.execute(
            select(ExecutionStep).where(
                tuple_(ExecutionStep.test_run_case_id, ExecutionStep.test_case_version_step_id).in_(
                    step_pairs
                )
            )
        ).scalars()
    }
    names = lookups.value_map(db, User.id, User.name, (st.executed_by for st in steps.values()))
    out: dict[UUID, ExecutionEvidenceOut] = {}
    for defect_id, run_id, case_id, step_id in linked:
        run_case_id = run_case_ids.get((run_id, case_id))
        step = steps.get((run_case_id, step_id)) if run_case_id else None
        if step is None:
            continue
        out[defect_id] = ExecutionEvidenceOut(
            execution_step_id=step.id,
            test_run_case_id=step.test_run_case_id,
            verdict=cast(Verdict, step.verdict) if step.verdict is not None else None,
            opened_at=step.opened_at,
            closed_at=step.closed_at,
            duration_ms=step.duration_ms,
            executed_by=step.executed_by,
            executed_by_name=names.get(step.executed_by),
        )
    return out


def to_out(db: Session, defect: Defect) -> DefectOut:
    return to_out_many(db, [defect])[0]


def to_out_many(db: Session, defects: list[Defect]) -> list[DefectOut]:
    """Serialize a page of defects with a constant number of queries (ADR-113)
    instead of ~15 per defect. All `defects` belong to one tenant."""
    if not defects:
        return []
    tenant_id = defects[0].tenant_id
    # See ARCHITECTURE_DECISIONS.md ADR-007 addendum.
    set_tenant_context(db, str(tenant_id))

    project_names = lookups.value_map(db, Project.id, Project.name, (d.project_id for d in defects))
    case_titles = lookups.value_map(
        db, TestCase.id, TestCase.title, (d.test_case_id for d in defects), include_deleted=True
    )
    version_numbers = lookups.value_map(
        db,
        TestCaseVersion.id,
        TestCaseVersion.version_number,
        (d.test_case_version_id for d in defects),
    )
    run_names = lookups.value_map(db, TestRun.id, TestRun.name, (d.test_run_id for d in defects))
    step_numbers = lookups.value_map(
        db,
        TestCaseVersionStep.id,
        TestCaseVersionStep.step_number,
        (d.test_case_version_step_id for d in defects),
    )
    evidences = _execution_evidences(db, defects)
    user_names = lookups.value_map(
        db,
        User.id,
        User.name,
        [d.reported_by for d in defects] + [d.assigned_to for d in defects],
    )
    environment_names = lookups.value_map(
        db, Environment.id, Environment.name, (d.environment_id for d in defects)
    )
    build_names = lookups.value_map(
        db,
        Build.id,
        Build.name,
        (i for d in defects for i in (d.found_in_build_id, d.fixed_in_build_id)),
    )
    release_names = lookups.value_map(
        db,
        Release.id,
        Release.name,
        (i for d in defects for i in (d.fixed_in_release_id, d.target_release_id)),
    )
    module_names = lookups.value_map(
        db, TestModule.id, TestModule.name, (d.module_id for d in defects)
    )
    task_refs = {
        t_id: (display_id, title)
        for t_id, display_id, title in db.execute(
            select(Task.id, Task.display_id, Task.title).where(
                Task.id.in_({d.task_id for d in defects if d.task_id is not None})
            )
        )
    }
    defect_ids = [d.id for d in defects]
    links_by_defect: dict[UUID, list[DefectLink]] = {did: [] for did in defect_ids}
    for link_ in db.execute(
        select(DefectLink).where(DefectLink.defect_id.in_(defect_ids))
    ).scalars():
        links_by_defect[link_.defect_id].append(link_)
    status_labels = status_label_service.get_labels_map(db, tenant_id, "defect")
    custom_fields = custom_field_service.get_values_for_owners(db, tenant_id, "defect", defect_ids)
    attachment_counts = {
        owner_id: n
        for owner_id, n in db.execute(
            select(Attachment.owner_id, func.count())
            .where(Attachment.owner_type == "defect", Attachment.owner_id.in_(defect_ids))
            .group_by(Attachment.owner_id)
        )
    }
    linked_cases = _linked_cases_compact(db, defects)

    return [
        _defect_out(
            defect,
            project_name=project_names[defect.project_id],
            test_case_title=case_titles.get(defect.test_case_id),
            test_case_version_number=version_numbers.get(defect.test_case_version_id),
            test_run_name=run_names.get(defect.test_run_id),
            step_number=step_numbers.get(defect.test_case_version_step_id),
            reported_by_name=user_names.get(defect.reported_by),
            environment_name=environment_names.get(defect.environment_id),
            found_in_build_name=build_names.get(defect.found_in_build_id),
            fixed_in_release_name=release_names.get(defect.fixed_in_release_id),
            target_release_name=release_names.get(defect.target_release_id),
            fixed_in_build_name=build_names.get(defect.fixed_in_build_id),
            module_name=module_names.get(defect.module_id),
            assigned_to_name=user_names.get(defect.assigned_to),
            task_ref=task_refs.get(defect.task_id),
            evidence=evidences.get(defect.id),
            links=links_by_defect[defect.id],
            status_labels=status_labels,
            custom_fields=custom_fields[defect.id],
            attachment_count=attachment_counts.get(defect.id, 0),
            linked_cases=linked_cases.get(defect.id, []),
        )
        for defect in defects
    ]


def _defect_out(
    defect: Defect,
    *,
    project_name: str,
    test_case_title: str | None,
    test_case_version_number: int | None,
    test_run_name: str | None,
    step_number: int | None,
    reported_by_name: str | None,
    environment_name: str | None,
    found_in_build_name: str | None,
    fixed_in_release_name: str | None,
    target_release_name: str | None,
    fixed_in_build_name: str | None,
    module_name: str | None,
    assigned_to_name: str | None,
    task_ref: tuple[str | None, str] | None,
    evidence: ExecutionEvidenceOut | None,
    links: list[DefectLink],
    status_labels: dict[str, str],
    custom_fields: dict[str, object],
    attachment_count: int,
    linked_cases: list[LinkedTestCaseOut],
) -> DefectOut:
    test_run_case_id = defect.test_run_case_id or (
        evidence.test_run_case_id if evidence is not None else None
    )
    age_days, sla_breached = compute_aging(defect)
    return DefectOut(
        id=defect.id,
        project_id=defect.project_id,
        row_version=defect.row_version,
        project_name=project_name,
        test_case_id=defect.test_case_id,
        test_case_title=test_case_title,
        test_case_version_id=defect.test_case_version_id,
        test_case_version_number=test_case_version_number,
        test_run_id=defect.test_run_id,
        test_run_name=test_run_name,
        test_run_case_id=test_run_case_id,
        test_case_version_step_id=defect.test_case_version_step_id,
        step_number=step_number,
        title=defect.title,
        severity=cast(Severity, defect.severity),
        priority=cast(Priority, defect.priority),
        status=cast(DefectStatus, defect.status),
        status_label=status_labels.get(defect.status, defect.status),
        description=defect.description,
        steps_to_reproduce=defect.steps_to_reproduce,
        actual_result=defect.actual_result,
        expected_result=defect.expected_result,
        environment=defect.environment,
        environment_id=defect.environment_id,
        environment_name=environment_name,
        task_id=defect.task_id,
        task_display_id=task_ref[0] if task_ref else None,
        task_title=task_ref[1] if task_ref else None,
        found_in_build_id=defect.found_in_build_id,
        found_in_build_name=found_in_build_name,
        fixed_in_release_id=defect.fixed_in_release_id,
        target_release_id=defect.target_release_id,
        target_release_name=target_release_name,
        fixed_in_build_id=defect.fixed_in_build_id,
        fixed_in_build_name=fixed_in_build_name,
        fixed_in_release_name=fixed_in_release_name,
        root_cause=cast(RootCause, defect.root_cause) if defect.root_cause else None,
        module_id=defect.module_id,
        module_name=module_name,
        assigned_to=defect.assigned_to,
        assigned_to_name=assigned_to_name,
        reported_by=defect.reported_by,
        reported_by_name=reported_by_name,
        created_at=defect.created_at,
        closed_at=defect.closed_at,
        age_days=age_days,
        sla_breached=sla_breached,
        reopened_count=defect.reopened_count,
        last_reopened_at=defect.last_reopened_at,
        links=[
            DefectLinkOut(
                id=link_.id,
                linkable_type=cast(LinkableType, link_.linkable_type),
                linkable_id=link_.linkable_id,
                link_type=cast(LinkType, link_.link_type),
                created_at=link_.created_at,
            )
            for link_ in links
        ],
        execution_evidence=evidence,
        custom_fields=custom_fields,
        display_id=defect.display_id,
        preconditions=defect.preconditions,
        resolution=defect.resolution,
        labels=list(defect.labels or []),
        repro_steps=effective_repro_steps(defect),
        build_found=defect.build_found,
        fix_version=defect.fix_version,
        root_cause_notes=defect.root_cause_notes,
        reporter=defect.reported_by,
        assignee=defect.assigned_to,
        date_reported=defect.created_at,
        attachment_count=attachment_count,
        linked_test_cases=linked_cases,
        linked_test_case_count=len(linked_cases),
    )
