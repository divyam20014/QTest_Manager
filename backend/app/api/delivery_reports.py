"""ADR-159: metric definitions and the sprint, release and fix-and-retest reports."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.reporting import require_reports_not_hidden
from app.core.auth import SessionContext, get_current_context
from app.core.db import get_db
from app.core.metrics import METRICS
from app.core.responses import envelope
from app.schemas.dashboards import DASHBOARD_PRESETS
from app.services import delivery_report_service as reports

router = APIRouter(tags=["reports"])


@router.get("/metrics")
def metric_definitions(ctx: SessionContext = Depends(get_current_context)) -> dict:
    return envelope(
        [
            {"key": m.key, "name": m.name, "formula": m.formula, "shown_in": m.shown_in}
            for m in METRICS
        ]
    )


@router.get("/dashboard-presets")
def dashboard_presets(ctx: SessionContext = Depends(get_current_context)) -> dict:
    return envelope(DASHBOARD_PRESETS)


@router.get(
    "/projects/{project_id}/reports/sprints", dependencies=[Depends(require_reports_not_hidden)]
)
def sprint_velocity(
    project_id: UUID,
    count: int = Query(default=6, ge=1, le=12),
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(
        reports.sprint_velocity(db, ctx.tenant_id, ctx.role_code, ctx.user_id, project_id, count)
    )


@router.get("/sprints/{sprint_id}/report", dependencies=[Depends(require_reports_not_hidden)])
def sprint_report(
    sprint_id: UUID,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(reports.sprint_report(db, ctx.tenant_id, ctx.role_code, ctx.user_id, sprint_id))


@router.get(
    "/projects/{project_id}/reports/release-focus",
    dependencies=[Depends(require_reports_not_hidden)],
)
def release_focus(
    project_id: UUID,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(
        reports.release_focus(
            db,
            ctx.tenant_id,
            ctx.role_code,
            ctx.user_id,
            project_id,
            can_sign_off="release.signoff" in ctx.permissions,
        )
    )


@router.get(
    "/projects/{project_id}/reports/fix-loop", dependencies=[Depends(require_reports_not_hidden)]
)
def fix_loop(
    project_id: UUID,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    return envelope(reports.fix_loop(db, ctx.tenant_id, ctx.role_code, ctx.user_id, project_id))
