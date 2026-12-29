"""AI Defect Intelligence, approvals, Copilot status reports and the AI dashboard (ADR-233).

Analyses and reports run in the background like every agent capability: the start routes
answer `202 Accepted` with an execution to follow. Approvals are checked in the service
against the approval's own project: proposing needs `record.contribute` there, applying or
rejecting needs `defect.edit` (or the legacy `defect.create`).
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.core.auth import SessionContext, require_permission
from app.core.db import get_db
from app.core.rate_limit import limiter
from app.core.responses import envelope
from app.schemas.ai_approvals import (
    ApprovalDecisionRequest,
    ApprovalProposeRequest,
    ReportScheduleIn,
    ReportScheduleUpdate,
    StatusReportRequest,
)
from app.schemas.ai_platform import ExecutionOut
from app.services.ai import approvals, dashboard, executions, report_schedules

router = APIRouter(tags=["ai-copilot"])

_RUN = "ai.agent.run"
_SCHEDULES = "report.schedule_manage"


def _accepted(response: Response, execution: ExecutionOut) -> dict:
    response.status_code = 200 if execution.reused else 202
    return envelope(execution.model_dump(mode="json"))


# --- defect intelligence ------------------------------------------------------------------


@router.post("/ai/defects/{defect_id}/analyze", status_code=202)
@limiter.limit("30/minute")
def analyze_defect(
    defect_id: UUID,
    request: Request,
    response: Response,
    ctx: SessionContext = Depends(require_permission(_RUN)),
    db: Session = Depends(get_db),
) -> dict:
    """Completeness, possible duplicates, related records, regression set and a suggested
    severity, priority and cause. Nothing on the defect changes."""
    return _accepted(response, executions.start_execution(db, ctx, "analyze_defect", defect_id, {}))


# --- approvals ----------------------------------------------------------------------------


@router.get("/ai/approvals")
def list_approvals(
    status: Literal["pending", "all"] = Query(default="pending"),
    target_id: UUID | None = Query(default=None),
    ctx: SessionContext = Depends(require_permission(_RUN)),
    db: Session = Depends(get_db),
) -> dict:
    items = approvals.list_approvals(db, ctx, status=status, target_id=target_id)
    return envelope([i.model_dump(mode="json") for i in items])


@router.post("/ai/approvals", status_code=201)
def propose_approval(
    body: ApprovalProposeRequest,
    ctx: SessionContext = Depends(require_permission(_RUN)),
    db: Session = Depends(get_db),
) -> dict:
    """Proposes some or all of an analysis run's suggested changes. With `apply_now`, an
    editor applies them in the same call."""
    out = approvals.propose(db, ctx, body.execution_id, list(body.fields), apply_now=body.apply_now)
    return envelope(out.model_dump(mode="json"))


@router.post("/ai/approvals/{approval_id}/approve")
def approve_approval(
    approval_id: UUID,
    body: ApprovalDecisionRequest,
    ctx: SessionContext = Depends(require_permission(_RUN)),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(approvals.approve(db, ctx, approval_id, body.note).model_dump(mode="json"))


@router.post("/ai/approvals/{approval_id}/reject")
def reject_approval(
    approval_id: UUID,
    body: ApprovalDecisionRequest,
    ctx: SessionContext = Depends(require_permission(_RUN)),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(approvals.reject(db, ctx, approval_id, body.note).model_dump(mode="json"))


@router.post("/ai/approvals/{approval_id}/withdraw")
def withdraw_approval(
    approval_id: UUID,
    ctx: SessionContext = Depends(require_permission(_RUN)),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(approvals.withdraw(db, ctx, approval_id).model_dump(mode="json"))


# --- status reports -----------------------------------------------------------------------


@router.post("/ai/status-reports", status_code=202)
@limiter.limit("30/minute")
def start_status_report(
    body: StatusReportRequest,
    request: Request,
    response: Response,
    ctx: SessionContext = Depends(require_permission(_RUN)),
    db: Session = Depends(get_db),
) -> dict:
    data = {"release_id": str(body.release_id)} if body.release_id else {}
    execution = executions.start_execution(db, ctx, "qa_status_report", body.project_id, data)
    return _accepted(response, execution)


@router.get("/ai/report-schedules")
def list_report_schedules(
    ctx: SessionContext = Depends(require_permission(_SCHEDULES)),
    db: Session = Depends(get_db),
) -> dict:
    items = report_schedules.list_schedules(db, ctx)
    return envelope([i.model_dump(mode="json") for i in items])


@router.post("/ai/report-schedules", status_code=201)
def create_report_schedule(
    body: ReportScheduleIn,
    ctx: SessionContext = Depends(require_permission(_SCHEDULES)),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(report_schedules.create_schedule(db, ctx, body).model_dump(mode="json"))


@router.patch("/ai/report-schedules/{report_schedule_id}")
def update_report_schedule(
    report_schedule_id: UUID,
    body: ReportScheduleUpdate,
    ctx: SessionContext = Depends(require_permission(_SCHEDULES)),
    db: Session = Depends(get_db),
) -> dict:
    out = report_schedules.update_schedule(db, ctx, report_schedule_id, body)
    return envelope(out.model_dump(mode="json"))


@router.delete("/ai/report-schedules/{report_schedule_id}", status_code=204)
def delete_report_schedule(
    report_schedule_id: UUID,
    ctx: SessionContext = Depends(require_permission(_SCHEDULES)),
    db: Session = Depends(get_db),
) -> Response:
    report_schedules.delete_schedule(db, ctx, report_schedule_id)
    return Response(status_code=204)


# --- dashboard ----------------------------------------------------------------------------


@router.get("/ai/dashboard")
def get_ai_dashboard(
    ctx: SessionContext = Depends(require_permission(_RUN)),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(dashboard.get_dashboard(db, ctx).model_dump(mode="json"))
