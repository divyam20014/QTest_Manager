from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import (
    SessionContext,
    clear_session_cookie,
    get_current_context,
    parse_session_cookie,
    set_session_cookie,
)
from app.core.config import get_settings
from app.core.db import get_db, get_identify_db, set_tenant_context
from app.core.errors import UnauthorizedError
from app.core.rate_limit import auth_limiter, scaled
from app.core.responses import envelope
from app.models.identity import User
from app.schemas.auth import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MeResponse,
    MfaVerifyRequest,
    ResetPasswordRequest,
    SessionOut,
    TenantMatchOut,
    VerifyEmailRequest,
)
from app.schemas.platform import TenantCreateRequest, TenantCreateResponse, TenantOut
from app.services import (
    account_recovery_service,
    auth_service,
    identify_service,
    platform_service,
    sample_data_service,
    tester_visibility,
    user_service,
)

router = APIRouter(prefix="/auth", tags=["auth"])


# Pass 2 / ADR-064: self-service tenant signup (item 1 of the
# onboarding/billing pass). Previously, tenant creation was
# platform-admin-only (ADR-008) -- this adds a genuine self-service path
# alongside it, not a replacement. A new, unauthenticated, state-changing
# public endpoint is a real attack surface: rate-limited tighter than
# login (it creates real resources, not just a login attempt), and the
# resulting admin still goes through the ordinary login+MFA flow -- MFA
# is a fundamental security control here, not onboarding friction to
# bypass for a smoother signup funnel.
@router.post("/signup")
@auth_limiter.limit("5/hour")
def signup(req: TenantCreateRequest, request: Request, db: Session = Depends(get_db)) -> dict:
    platform_service.enforce_signup_capacity(db)
    tenant, admin = platform_service.create_tenant_with_admin(db, req, platform_admin_id=None)
    sample_data_service.seed_sample_project(db, tenant.id, admin.id)
    settings = get_settings()
    verification_required = settings.signup_require_email_verification
    verification_token: str | None = None
    if verification_required:
        # ADR-216: the first admin cannot sign in until the emailed link is used.
        set_tenant_context(db, str(tenant.id))  # the context is per transaction
        admin.email_verified_at = None
        verification_token = account_recovery_service.issue_email_verification(db, admin)
    db.commit()
    return envelope(
        TenantCreateResponse(
            tenant=TenantOut.model_validate(tenant),
            admin_user_id=admin.id,
            verification_required=verification_required,
            verification_token=(
                verification_token
                if settings.notification_email_delivery_mode != "real"
                else None
            ),
        ).model_dump(mode="json")
    )


# ADR-216: emailed single-use links. The two "request" endpoints answer identically whether or
# not the address exists; the others reveal nothing beyond "invalid or expired".
@router.post("/forgot-password")
@auth_limiter.limit(scaled(5))
def forgot_password(
    req: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
    identify_db: Session = Depends(get_identify_db),
) -> dict:
    account_recovery_service.request_password_reset(db, identify_db, req.email)
    return envelope({"sent": True})


@router.post("/reset-password")
@auth_limiter.limit(scaled(10))
def reset_password(
    req: ResetPasswordRequest, request: Request, db: Session = Depends(get_db)
) -> dict:
    account_recovery_service.reset_password_with_link(db, req.token, req.new_password)
    return envelope({"reset": True})


@router.post("/verify-email")
@auth_limiter.limit(scaled(10))
def verify_email(req: VerifyEmailRequest, request: Request, db: Session = Depends(get_db)) -> dict:
    account_recovery_service.verify_email_with_link(db, req.token)
    return envelope({"verified": True})


@router.post("/resend-verification")
@auth_limiter.limit(scaled(5))
def resend_verification(
    req: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
    identify_db: Session = Depends(get_identify_db),
) -> dict:
    account_recovery_service.resend_email_verification(db, identify_db, req.email)
    return envelope({"sent": True})


@router.post("/login")
@auth_limiter.limit(scaled(10))
def login(
    req: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    identify_db: Session = Depends(get_identify_db),
) -> dict:
    tenant_id = req.tenant_id
    if tenant_id is None:
        # ADR-216 (replaces the old /auth/identify lookup, which named organizations to anyone
        # who typed an email): find the organizations that accept this password.
        candidates = identify_service.resolve_tenants_for_email(identify_db, req.email)[:5]
        accepted = auth_service.discover_login_tenants(db, candidates, req.email, req.password)
        if not accepted:
            raise UnauthorizedError("Invalid tenant, email, or password")
        if len(accepted) > 1:
            return envelope(
                {
                    "choose_tenant": [
                        TenantMatchOut(tenant_id=t, tenant_name=n).model_dump(mode="json")
                        for t, n in accepted
                    ]
                }
            )
        tenant_id = accepted[0][0]
    session_row, debug_code = auth_service.start_login(
        db, tenant_id, req.email, req.password, request
    )
    set_session_cookie(response, session_row.id)
    payload: dict = {"mfa_required": True}
    if debug_code is not None:
        payload["debug_code"] = debug_code
    return envelope(payload)


@router.post("/mfa/verify")
@auth_limiter.limit(scaled(10))
def verify_mfa(
    req: MfaVerifyRequest, request: Request, response: Response, db: Session = Depends(get_db)
) -> dict:
    session_id = parse_session_cookie(request)
    session_row = auth_service.verify_mfa(db, session_id, req.code)
    set_session_cookie(response, session_row.id)
    return envelope({"verified": True})


@router.post("/logout")
def logout(
    response: Response,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    auth_service.logout(db, ctx.session_id)
    clear_session_cookie(response)
    return envelope({"logged_out": True})


@router.post("/change-password")
@auth_limiter.limit(scaled(10))
def change_password(
    req: ChangePasswordRequest,
    request: Request,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    """Self-service password change; every other session of the user is signed out."""
    user_service.change_own_password(
        db, ctx.tenant_id, ctx.user_id, ctx.session_id, req.current_password, req.new_password
    )
    return envelope({"changed": True})


@router.get("/me")
def me(ctx: SessionContext = Depends(get_current_context), db: Session = Depends(get_db)) -> dict:
    user = db.execute(select(User).where(User.id == ctx.user_id)).scalar_one()
    return envelope(
        MeResponse(
            user_id=ctx.user_id,
            tenant_id=ctx.tenant_id,
            email=user.email,
            name=user.name,
            role=ctx.display_role,
            permissions=sorted(ctx.permissions),
            reports_hidden=tester_visibility.reports_hidden(db, ctx.tenant_id, ctx.role_code),
            tester_case_scope=tester_visibility.case_scope_active(db, ctx.tenant_id, ctx.role_code),
            must_change_password=user.must_change_password,
        ).model_dump()
    )


# Phase 4: self-service session management -- a user's own active sessions
# only (never another user's; that would be a separate admin-facing
# feature), so no permission check beyond "is logged in" is needed.
@router.get("/sessions")
def list_sessions(
    ctx: SessionContext = Depends(get_current_context), db: Session = Depends(get_db)
) -> dict:
    sessions = auth_service.list_sessions(db, ctx.tenant_id, ctx.user_id)
    return envelope(
        {
            "sessions": [
                SessionOut(
                    id=s.id,
                    created_at=s.created_at,
                    expires_at=s.expires_at,
                    last_seen_at=s.last_seen_at,
                    is_current=s.id == ctx.session_id,
                ).model_dump()
                for s in sessions
            ]
        }
    )


@router.delete("/sessions")
def revoke_other_sessions(
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    """Sign out everywhere else: ends all the caller's other sessions, keeps this one."""
    count = auth_service.revoke_other_sessions(db, ctx.tenant_id, ctx.user_id, ctx.session_id)
    return envelope({"revoked": count})


@router.delete("/sessions/{session_id}")
def revoke_session(
    session_id: UUID,
    ctx: SessionContext = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict:
    auth_service.revoke_session(db, ctx.tenant_id, ctx.user_id, session_id, ctx.session_id)
    return envelope({"revoked": True})
