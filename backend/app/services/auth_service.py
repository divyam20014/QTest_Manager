from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.auth import _enforce_ip_allowlist
from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.errors import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.logging import logger
from app.core.mfa import generate_otp_code, send_mfa_code
from app.core.pii import mask_email
from app.core.security import hash_password, verify_password
from app.core.session_tokens import find_session, new_token
from app.models.identity import MfaChallenge, User
from app.models.identity import Session as SessionModel
from app.models.tenant import Tenant

settings = get_settings()

MFA_CODE_TTL_MINUTES = 5
MAX_MFA_ATTEMPTS = 3

_GENERIC_LOGIN_ERROR = "Invalid tenant, email, or password"

_TENANT_STATUS_MESSAGES = {
    "pending": "This organization's account is still pending approval.",
    "suspended": "This organization's account has been suspended. Contact your administrator.",
    "inactive": "This organization's account has been deactivated. Contact your administrator.",
}


def _require_approved_tenant(db: Session, tenant_id: UUID) -> None:
    """Checked only after credentials already matched (ADR-017's generic
    invalid-credentials error must come first, so a non-approved tenant's
    status is never learnable without a valid password)."""
    status = db.execute(select(Tenant.status).where(Tenant.id == tenant_id)).scalar_one_or_none()
    if status is not None and status != "approved":
        message = _TENANT_STATUS_MESSAGES.get(status, "This organization's account is not active.")
        raise ForbiddenError(message)


_DUMMY_HASH: str | None = None


def _dummy_hash() -> str:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password("not-a-real-password")
    return _DUMMY_HASH


def _register_failed_login(db: Session, user: User, now: datetime) -> None:
    """Counts a wrong password and, at the limit, locks the account temporarily.
    Committed immediately: the caller raises right after, which would otherwise
    roll the counter back."""
    user.failed_login_count = (user.failed_login_count or 0) + 1
    if user.failed_login_count >= settings.login_max_failed_attempts:
        user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
        user.failed_login_count = 0
        logger.warning(
            "security_event=account_locked tenant_id=%s user_id=%s minutes=%s",
            user.tenant_id,
            user.id,
            settings.login_lockout_minutes,
        )
        record_audit_event(
            db,
            tenant_id=user.tenant_id,
            user_id=user.id,
            action="auth.account_locked",
            entity_type="user",
            entity_id=user.id,
            metadata={"minutes": settings.login_lockout_minutes},
        )
    db.commit()


def discover_login_tenants(
    db: Session, candidates: list[tuple[UUID, str]], email: str, password: str
) -> list[tuple[UUID, str]]:
    """Sign-in without a named organization (ADR-216): which of the organizations that use
    this address accept this password? Nothing is revealed before the password is right: the
    caller gets an empty list for an unknown address, a locked account or a wrong password
    alike, after the same amount of hashing work. A wrong password counts against every
    candidate account's lockout, exactly as if it had been typed for each organization."""
    now = datetime.now(UTC)
    accepted: list[tuple[UUID, str]] = []
    failed: list[User] = []
    if not candidates:
        verify_password(password, _dummy_hash())
        return []
    for tenant_id, name in candidates:
        set_tenant_context(db, str(tenant_id))
        user = db.execute(
            select(User).where(
                User.tenant_id == tenant_id, User.email == email, User.is_active.is_(True)
            )
        ).scalar_one_or_none()
        if user is None:
            verify_password(password, _dummy_hash())
            continue
        locked = user.locked_until is not None and user.locked_until > now
        ok = verify_password(password, user.password_hash)
        if ok and not locked:
            accepted.append((tenant_id, name))
        elif not ok and not locked:
            failed.append(user)
    if not accepted:
        for user in failed:
            set_tenant_context(db, str(user.tenant_id))
            _register_failed_login(db, user, now)
    return accepted


def start_login(
    db: Session, tenant_id: UUID, email: str, password: str, request: Request | None = None
) -> tuple[SessionModel, str, str | None]:
    """Verifies credentials and opens an MFA-pending session (FR-AUTH-002/003).

    Returns (session_row, cookie_secret, plaintext_code). The plaintext code is only
    non-None in 'simulated' delivery mode (ADR-011); callers must not log or
    return it in 'real' mode.
    """
    set_tenant_context(db, str(tenant_id))

    user = db.execute(
        select(User).where(
            User.tenant_id == tenant_id, User.email == email, User.is_active.is_(True)
        )
    ).scalar_one_or_none()

    now = datetime.now(UTC)
    if user is not None and user.locked_until is not None and user.locked_until > now:
        # Locked accounts get the same generic error as a wrong password, so the
        # lock itself does not confirm that the account exists. The password is
        # still hashed so the response time matches the other failures.
        verify_password(password, user.password_hash)
        logger.warning(
            "security_event=login_blocked_locked tenant_id=%s email=%s",
            tenant_id,
            mask_email(email),
        )
        raise UnauthorizedError(_GENERIC_LOGIN_ERROR)

    # An unknown user still pays for one hash verification, so response time does
    # not reveal whether the email exists in this tenant.
    stored_hash = user.password_hash if user is not None else _dummy_hash()
    password_ok = verify_password(password, stored_hash)
    if user is None or not password_ok:
        logger.warning(
            "security_event=login_failed tenant_id=%s email=%s", tenant_id, mask_email(email)
        )
        if user is not None:
            _register_failed_login(db, user, now)
        raise UnauthorizedError(_GENERIC_LOGIN_ERROR)

    if user.failed_login_count or user.locked_until is not None:
        user.failed_login_count = 0
        user.locked_until = None

    if user.email_verified_at is None:
        # Only reachable with the right password, so it does not reveal that the account exists.
        raise AppError(
            "email_not_verified",
            "Confirm your email address first: open the link we sent you, or request a new one.",
            status_code=403,
        )

    _require_approved_tenant(db, tenant_id)
    # Tier 4 / ADR-054: PV-11.3 -- blocked before any session/MFA challenge
    # is even created, not only on subsequent authenticated requests.
    if request is not None:
        _enforce_ip_allowlist(db, tenant_id, request)

    now = datetime.now(UTC)
    secret, secret_hash = new_token()
    session_row = SessionModel(
        tenant_id=tenant_id,
        user_id=user.id,
        token_hash=secret_hash,
        expires_at=now + timedelta(minutes=MFA_CODE_TTL_MINUTES),
        mfa_verified=False,
        must_change_password=user.must_change_password,
    )
    db.add(session_row)
    db.flush()

    code = generate_otp_code()
    challenge = MfaChallenge(
        tenant_id=tenant_id,
        user_id=user.id,
        code_hash=hash_password(code),
        delivery_mode=settings.mfa_delivery_mode,
        expires_at=now + timedelta(minutes=MFA_CODE_TTL_MINUTES),
    )
    db.add(challenge)

    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=user.id,
        action="auth.login_attempted",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()

    send_mfa_code(user.email, code)

    # Only local environments may hand the code back; a missed MFA_DELIVERY_MODE in a
    # real deployment must not give the code to whoever is signing in.
    local = settings.environment.strip().lower() in {"development", "test"}
    returned_code = code if settings.mfa_delivery_mode == "simulated" and local else None
    return session_row, secret, returned_code


def verify_mfa(db: Session, cookie_secret: str, code: str) -> tuple[SessionModel, str | None]:
    """Completes sign-in. Returns (session_row, new_cookie_secret); the secret is None when the
    session was already verified and the caller keeps its cookie."""
    session_row = find_session(db, cookie_secret)
    if session_row is None or session_row.revoked_at is not None:
        raise UnauthorizedError("Session not found")
    if session_row.expires_at < datetime.now(UTC):
        raise UnauthorizedError("Session expired, please log in again")
    if session_row.mfa_verified:
        return session_row, None

    set_tenant_context(db, str(session_row.tenant_id))

    # GAP-17: row-locked so two concurrent verify requests for the same
    # challenge can't both read attempt_count before either commits its
    # increment, which could let a couple of extra guesses through the
    # stated 3-attempt cap.
    challenge = (
        db.execute(
            select(MfaChallenge)
            .where(MfaChallenge.user_id == session_row.user_id, MfaChallenge.verified_at.is_(None))
            .order_by(MfaChallenge.created_at.desc())
            .with_for_update()
        )
        .scalars()
        .first()
    )

    if challenge is None or challenge.expires_at < datetime.now(UTC):
        raise UnauthorizedError("Verification code expired")

    if challenge.attempt_count >= MAX_MFA_ATTEMPTS:
        session_row.revoked_at = datetime.now(UTC)
        db.commit()
        logger.warning("security_event=mfa_locked_out user_id=%s", session_row.user_id)
        raise UnauthorizedError("Too many attempts; please log in again")

    if not verify_password(code, challenge.code_hash):
        challenge.attempt_count += 1
        if challenge.attempt_count >= MAX_MFA_ATTEMPTS:
            session_row.revoked_at = datetime.now(UTC)
            logger.warning("security_event=mfa_locked_out user_id=%s", session_row.user_id)
        db.commit()
        raise UnauthorizedError("Incorrect verification code")

    challenge.verified_at = datetime.now(UTC)

    # Deployment-hardening pass: rotate the session identifier on MFA
    # completion rather than flipping `mfa_verified` on the same row. The
    # pre-MFA cookie value is sent over the wire (and briefly held in the
    # browser) before full authentication is established; minting a fresh
    # session row here means that earlier, lower-trust identifier can never
    # be replayed to reach an authenticated state -- standard
    # session-fixation mitigation (rotate the ID after a privilege change),
    # not just an in-place flag flip.
    now = datetime.now(UTC)
    new_secret, new_secret_hash = new_token()
    new_session = SessionModel(
        tenant_id=session_row.tenant_id,
        user_id=session_row.user_id,
        token_hash=new_secret_hash,
        expires_at=now + timedelta(hours=settings.session_absolute_ttl_hours),
        last_seen_at=now,
        mfa_verified=True,
        must_change_password=session_row.must_change_password,
    )
    db.add(new_session)
    session_row.revoked_at = now

    record_audit_event(
        db,
        tenant_id=new_session.tenant_id,
        user_id=new_session.user_id,
        action="auth.mfa_verified",
        entity_type="user",
        entity_id=new_session.user_id,
    )
    db.commit()
    return new_session, new_secret


def logout(db: Session, session_id: UUID) -> None:
    session_row = db.execute(
        select(SessionModel).where(SessionModel.id == session_id)
    ).scalar_one_or_none()
    if session_row is None:
        return
    session_row.revoked_at = datetime.now(UTC)
    record_audit_event(
        db,
        tenant_id=session_row.tenant_id,
        user_id=session_row.user_id,
        action="auth.logout",
        entity_type="user",
        entity_id=session_row.user_id,
    )
    db.commit()


def list_sessions(db: Session, tenant_id: UUID, user_id: UUID) -> list[SessionModel]:
    """Phase 4 / self-service session management: a user's own active
    sessions only -- never another user's (that would be an admin-facing
    feature, deliberately out of scope here)."""
    now = datetime.now(UTC)
    return list(
        db.execute(
            select(SessionModel)
            .where(
                SessionModel.tenant_id == tenant_id,
                SessionModel.user_id == user_id,
                SessionModel.revoked_at.is_(None),
                SessionModel.expires_at > now,
            )
            .order_by(SessionModel.last_seen_at.desc())
        )
        .scalars()
        .all()
    )


def revoke_session(
    db: Session, tenant_id: UUID, user_id: UUID, session_id: UUID, current_session_id: UUID
) -> None:
    """Revokes one of the caller's own sessions. Mirrors the
    platform-admin self-deactivation guard (platform_service.py): revoking
    the session you're using right now via this endpoint is blocked --
    use the existing Logout action for that instead, so this endpoint is
    unambiguously "sign that *other* device out", not a confusing second
    way to log yourself out."""
    if session_id == current_session_id:
        raise ConflictError("Use Logout to end your current session, not Revoke")

    session_row = db.execute(
        select(SessionModel).where(
            SessionModel.id == session_id,
            SessionModel.tenant_id == tenant_id,
            SessionModel.user_id == user_id,
        )
    ).scalar_one_or_none()
    if session_row is None:
        raise NotFoundError("Session not found")

    if session_row.revoked_at is not None:
        return  # already revoked -- idempotent, no duplicate audit entry

    session_row.revoked_at = datetime.now(UTC)
    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        action="auth.session_revoked",
        entity_type="session",
        entity_id=session_row.id,
    )
    db.commit()


def revoke_other_sessions(
    db: Session, tenant_id: UUID, user_id: UUID, current_session_id: UUID
) -> int:
    """ADR-186: "sign out everywhere else". Revokes every other live session of
    the caller (never another user's) and keeps the current one. One audit
    entry records how many were ended."""
    now = datetime.now(UTC)
    rows = (
        db.execute(
            select(SessionModel).where(
                SessionModel.tenant_id == tenant_id,
                SessionModel.user_id == user_id,
                SessionModel.id != current_session_id,
                SessionModel.revoked_at.is_(None),
                SessionModel.expires_at > now,
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.revoked_at = now
    if rows:
        record_audit_event(
            db,
            tenant_id=tenant_id,
            user_id=user_id,
            action="auth.sessions_revoked_others",
            entity_type="user",
            entity_id=user_id,
            metadata={"count": len(rows)},
        )
    db.commit()
    return len(rows)
