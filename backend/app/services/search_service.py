from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.defect import Defect
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.task import Task
from app.models.test_case import TestCase
from app.schemas.search import SearchResponse, SearchResultEntry
from app.services import tester_visibility
from app.services.reporting_service import _accessible_project_ids

MAX_RESULTS_PER_TYPE = 10


def search(
    db: Session, tenant_id: UUID, role_code: str, user_id: UUID, query: str
) -> SearchResponse:
    """Simple ILIKE search across test cases, defects, and requirements by
    title, scoped to projects the caller can see (ADR-019/027's existing
    Tester-restricted-to-assigned-projects rule) -- no dedicated search
    engine, just a straightforward query per entity type."""
    accessible = _accessible_project_ids(db, tenant_id, role_code, user_id)
    # ADR-186: the person's text is matched literally (a `%` or `_` is not a wildcard), against the
    # title and against the record's own id (BUG_000012), so an id typed from a message finds it.
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"

    def _project_filter(project_id_col):
        if accessible is not None:
            return project_id_col.in_(accessible)
        return project_id_col.is_not(None)

    results: list[SearchResultEntry] = []

    tc_query = (
        select(TestCase.id, TestCase.title, TestCase.project_id, Project.name)
        .join(Project, Project.id == TestCase.project_id)
        .where(
            TestCase.tenant_id == tenant_id,
            or_(
                TestCase.title.ilike(pattern, escape="\\"),
                TestCase.display_id.ilike(pattern, escape="\\"),
            ),
            _project_filter(TestCase.project_id),
        )
        .limit(MAX_RESULTS_PER_TYPE)
    )
    tc_query = tester_visibility.scope_case_query(
        db, tenant_id, role_code, user_id, tc_query
    )  # ADR-093
    tc_rows = db.execute(tc_query).all()
    results += [
        SearchResultEntry(type="test_case", id=tid, title=title, project_id=pid, project_name=pname)
        for tid, title, pid, pname in tc_rows
    ]

    defect_rows = db.execute(
        select(Defect.id, Defect.title, Defect.project_id, Project.name)
        .join(Project, Project.id == Defect.project_id)
        .where(
            Defect.tenant_id == tenant_id,
            or_(
                Defect.title.ilike(pattern, escape="\\"),
                Defect.display_id.ilike(pattern, escape="\\"),
            ),
            _project_filter(Defect.project_id),
        )
        .limit(MAX_RESULTS_PER_TYPE)
    ).all()
    results += [
        SearchResultEntry(type="defect", id=did, title=title, project_id=pid, project_name=pname)
        for did, title, pid, pname in defect_rows
    ]

    req_rows = db.execute(
        select(Requirement.id, Requirement.title, Requirement.project_id, Project.name)
        .join(Project, Project.id == Requirement.project_id)
        .where(
            Requirement.tenant_id == tenant_id,
            or_(
                Requirement.title.ilike(pattern, escape="\\"),
                Requirement.display_id.ilike(pattern, escape="\\"),
            ),
            _project_filter(Requirement.project_id),
        )
        .limit(MAX_RESULTS_PER_TYPE)
    ).all()
    results += [
        SearchResultEntry(
            type="requirement", id=rid, title=title, project_id=pid, project_name=pname
        )
        for rid, title, pid, pname in req_rows
    ]

    # ADR-127: tasks match by title or by their TASK_ id; the result carries both.
    task_rows = db.execute(
        select(Task.id, Task.display_id, Task.title, Task.project_id, Project.name)
        .join(Project, Project.id == Task.project_id)
        .where(
            Task.tenant_id == tenant_id,
            or_(
                Task.title.ilike(pattern, escape="\\"), Task.display_id.ilike(pattern, escape="\\")
            ),
            _project_filter(Task.project_id),
        )
        .order_by(Task.display_seq)
        .limit(MAX_RESULTS_PER_TYPE)
    ).all()
    results += [
        SearchResultEntry(
            type="task",
            id=tid,
            title=f"{display_id} \u00b7 {title}" if display_id else title,
            project_id=pid,
            project_name=pname,
        )
        for tid, display_id, title, pid, pname in task_rows
    ]

    return SearchResponse(query=query, results=results)
