"""A project's testing figures for the Copilot (ADR-233), from the existing report services.

Called as the initiating user (through the `read_status_figures` tool), so a report shows
exactly what that person's dashboards and readiness page show.
"""

from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.project import Project
from app.services import reporting_service


class Actor(Protocol):
    @property
    def tenant_id(self) -> UUID: ...
    @property
    def user_id(self) -> UUID: ...
    @property
    def role_code(self) -> str: ...


def _pct(value: float) -> str:
    return f"{round(float(value), 1):g}%"


def compute(
    db: Session, actor: Actor, project_id: UUID, release_id: UUID | None
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """The scope and the figures, each with the report it came from."""
    who = (db, actor.tenant_id, actor.role_code, actor.user_id)
    readiness = reporting_service.get_release_readiness(*who, project_id, release_id)
    summary = reporting_service.get_dashboard_summary(*who, project_id=project_id)
    aging = reporting_service.get_defect_aging_summary(*who, project_id=project_id)
    reopen = reporting_service.get_reopen_summary(*who, project_id=project_id, top_n=0)
    project_name = db.execute(select(Project.name).where(Project.id == project_id)).scalar_one()

    rows: list[dict[str, str]] = []

    def add(key: str, label: str, value: str, source: str) -> None:
        rows.append({"key": key, "label": label, "value": value, "source": source})

    ready = "Release readiness" if readiness.scope == "release" else "Project readiness"
    add("test_cases", "Test cases", str(readiness.total_test_cases), ready)
    add(
        "approved_cases", "Approved test cases", str(summary.test_cases.approved_count), "Dashboard"
    )
    add(
        "execution_completion",
        "Execution complete",
        _pct(readiness.execution_completion_percentage),
        ready,
    )
    add("pass_rate", "Pass rate", _pct(readiness.pass_percentage), ready)
    add(
        "requirement_coverage",
        "Requirement coverage",
        _pct(readiness.requirement_coverage_percentage),
        ready,
    )
    add("active_runs", "Active test runs", str(summary.test_runs.active), "Dashboard")
    add("quarantined", "Quarantined test cases", str(readiness.quarantined_count), ready)
    add("open_defects", "Open defects", str(aging.total_open), "Defect ageing")
    for severity, count in sorted(readiness.open_defects_by_severity.items()):
        if count:
            add(f"open_{severity.lower()}", f"Open {severity} defects", str(count), ready)
    add("past_sla", "Open defects past their SLA", str(aging.total_breached), "Defect ageing")
    add("reopened", "Reopened defects", str(reopen.reopened_defects), "Reopen rate")
    add("reopen_rate", "Reopen rate", _pct(reopen.reopen_rate * 100), "Reopen rate")

    scope = {
        "project_id": str(project_id),
        "project_name": project_name,
        "release_id": str(release_id) if release_id else None,
        "release_name": readiness.release_name,
    }
    return scope, rows
