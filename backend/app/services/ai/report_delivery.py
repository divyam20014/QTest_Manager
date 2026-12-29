"""Delivery of scheduled Copilot status reports (ADR-233).

When a scheduled report finishes, each recipient who can still see the project gets an
in-app notification linking to it. In real email mode the notification is emailed too, with
the summary and figures as plain text. Kept apart from `report_schedules` because the
execution runner calls it (through `capabilities.FINISH_HOOKS`) and `report_schedules`
starts executions: one module doing both would be an import cycle.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import _load_role_and_permissions
from app.core.config import get_settings
from app.core.errors import UnauthorizedError
from app.models.ai_platform import AIExecution, AIReportSchedule
from app.models.identity import User
from app.services import notification_service
from app.services.reporting_service import accessible_project_ids


def _email_body(result: dict[str, Any]) -> str:
    lines = []
    report = result.get("report")
    if report:
        lines += [report["summary"], ""]
        if report["risks"]:
            lines += ["Risks:", *[f"- {r}" for r in report["risks"]], ""]
        if report["actions"]:
            lines += ["Next actions:", *[f"- {a}" for a in report["actions"]], ""]
    lines += ["Figures:", *[f"- {f['label']}: {f['value']}" for f in result.get("figures", [])]]
    lines += ["", "The figures come from Q-Vera's reports; the text was written by AI."]
    return "\n".join(lines)


def deliver(db: Session, execution: AIExecution) -> int:
    """Tells the schedule's recipients that its report is ready. Runs in the caller's
    transaction (the runner commits). Returns the number of people told."""
    raw = (execution.input or {}).get("schedule_id")
    if not raw or execution.result is None:
        return 0
    schedule = db.execute(
        select(AIReportSchedule).where(
            AIReportSchedule.id == UUID(str(raw)),
            AIReportSchedule.tenant_id == execution.tenant_id,
        )
    ).scalar_one_or_none()
    if schedule is None:
        return 0
    email_mode = get_settings().notification_email_delivery_mode == "real"
    users = db.execute(
        select(User).where(
            User.id.in_(schedule.recipient_ids),
            User.tenant_id == execution.tenant_id,
            User.is_active.is_(True),
        )
    ).scalars()
    title = f"Status report: {schedule.name}"
    body = _email_body(execution.result)
    told = 0
    for user in users:
        try:
            role_code, _, _ = _load_role_and_permissions(db, execution.tenant_id, user.id)
        except UnauthorizedError:
            continue
        visible = accessible_project_ids(db, execution.tenant_id, role_code, user.id)
        if visible is not None and schedule.project_id not in visible:
            continue
        notification_service.notify(
            db,
            execution.tenant_id,
            None,
            user.id,
            user.email if email_mode else None,
            "ai_report_ready",
            title,
            body[:4000],
            "ai_execution",
            execution.id,
            project_id=schedule.project_id,
        )
        told += 1
    return told
