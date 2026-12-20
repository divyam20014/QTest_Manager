"""ADR-216: emailed password-reset and email-verification links.

A link carries ``<tenant_id>.<user_id>.<secret>``. Only the SHA-256 of the secret is stored on
the user row, with an expiry, so a database read does not yield usable links; using a link
clears it (single use). The request endpoints always answer the same way whether or not the
address exists, and the secret is compared in constant time.
"""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.email_outbox import queue_email
from app.core.errors import ConfigurationError, ValidationAppError
from app.core.logging import logger
from app.core.pii import mask_email
from app.core.security import hash_password, verify_password
from app.models.identity import Session as SessionModel
from app.models.identity import User
from app.services import identify_service, notification_service

_INVALID_LINK = "This link is invalid or has expired. Request a new one."


def _hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _new_link_token(user: User) -> tuple[str, str]:
    secret = secrets.token_urlsafe(32)
    return f"{user.tenant_id}.{user.id}.{secret}", _hash_secret(secret)


def _absolute(path: str) -> str:
    base = get_settings().app_base_url.strip().rstrip("/")
    return f"{base}{path}" if base else path


def _send(db: Session, recipient: str, subject: str, body: str, link: str) -> None:
    settings = get_settings()
    if settings.notification_email_delivery_mode != "real" and settings.environment.lower() in {
        "development",
        "test",
    }:
        # Simulated delivery sends nothing; show the link so a developer can follow it.
        logger.warning("dev_account_link to=%s link=%s", mask_email(recipient), link)
    notification_service.ensure_email_configured()
    queue_email(db, notification_service._deliver_email, recipient, subject, body)


def _parse(token: str) -> tuple[UUID, UUID, str] | None:
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        return UUID(parts[0]), UUID(parts[1]), parts[2]
    except ValueError:
        return None


def _user_for_link(db: Session, token: str, *, kind: str) -> User | None:
    """The user a valid, unexpired link of this kind belongs to, else None."""
    parsed = _parse(token)
    if parsed is None:
        return None
    tenant_id, user_id, secret = parsed
    set_tenant_context(db, str(tenant_id))
    user = db.execute(
        select(User).where(User.tenant_id == tenant_id, User.id == user_id)
    ).scalar_one_or_none()
    if user is None or not user.is_active or user.pseudonymized_at is not None:
        return None
    stored = getattr(user, f"{kind}_token_hash")
    expires = getattr(user, f"{kind}_expires_at")
    if stored is None or expires is None or expires < datetime.now(UTC):
        return None
    if not hmac.compare_digest(stored, _hash_secret(secret)):
        return None
    return user


# --- password reset ------------------------------------------------------------------


def request_password_reset(db: Session, identify_db: Session, email: str) -> None:
    """Emails a reset link for every active account with this address. Says nothing about
    whether there was one."""
    settings = get_settings()
    for tenant_id, _name in identify_service.resolve_tenants_for_email(identify_db, email):
        set_tenant_context(db, str(tenant_id))
        user = db.execute(
            select(User).where(
                User.tenant_id == tenant_id, User.email == email, User.is_active.is_(True)
            )
        ).scalar_one_or_none()
        if user is None or user.pseudonymized_at is not None:
            continue
        token, token_hash = _new_link_token(user)
        user.password_reset_token_hash = token_hash
        user.password_reset_expires_at = datetime.now(UTC) + timedelta(
            minutes=settings.password_reset_ttl_minutes
        )
        record_audit_event(
            db,
            tenant_id=tenant_id,
            user_id=user.id,
            action="auth.password_reset_requested",
            entity_type="user",
            entity_id=user.id,
        )
        link = _absolute(f"/reset-password/{token}")
        try:
            _send(
                db,
                user.email,
                "Reset your QTestHub password",
                "Someone asked to reset the password of this QTestHub account. Choose a new one "
                f"here:\n\n{link}\n\nThe link works once and expires in "
                f"{settings.password_reset_ttl_minutes} minutes. If you did not ask for this, "
                "ignore this email; your password has not changed.",
                link,
            )
        except ConfigurationError:
            # A mail misconfiguration must not make the answer differ for real addresses.
            logger.error("password reset email not sent: SMTP is not configured")
            db.rollback()
            continue
        db.commit()


def reset_password_with_link(db: Session, token: str, new_password: str) -> None:
    user = _user_for_link(db, token, kind="password_reset")
    if user is None:
        raise ValidationAppError(_INVALID_LINK)
    if verify_password(new_password, user.password_hash):
        raise ValidationAppError(
            "Choose a password different from the current one",
            fields={"new_password": "Must differ from the current password"},
        )
    user.password_hash = hash_password(new_password)
    user.password_reset_token_hash = None
    user.password_reset_expires_at = None
    user.must_change_password = False
    user.failed_login_count = 0
    user.locked_until = None
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(UTC)  # they received the link at this address
    now = datetime.now(UTC)
    for session_row in db.execute(
        select(SessionModel).where(
            SessionModel.user_id == user.id, SessionModel.revoked_at.is_(None)
        )
    ).scalars():
        session_row.revoked_at = now
    record_audit_event(
        db,
        tenant_id=user.tenant_id,
        user_id=user.id,
        action="auth.password_reset_completed",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()


# --- email verification --------------------------------------------------------------


def issue_email_verification(db: Session, user: User) -> str:
    """Stores a fresh verification link for the user and emails it. Returns the link token
    (the caller exposes it only in simulated delivery, like the MFA debug code)."""
    settings = get_settings()
    token, token_hash = _new_link_token(user)
    user.email_verification_token_hash = token_hash
    user.email_verification_expires_at = datetime.now(UTC) + timedelta(
        hours=settings.email_verification_ttl_hours
    )
    link = _absolute(f"/verify-email/{token}")
    _send(
        db,
        user.email,
        "Confirm your QTestHub email address",
        f"Confirm this address to finish creating your QTestHub account:\n\n{link}\n\n"
        f"The link expires in {settings.email_verification_ttl_hours} hours.",
        link,
    )
    return token


def verify_email_with_link(db: Session, token: str) -> None:
    user = _user_for_link(db, token, kind="email_verification")
    if user is None:
        raise ValidationAppError(_INVALID_LINK)
    user.email_verified_at = datetime.now(UTC)
    user.email_verification_token_hash = None
    user.email_verification_expires_at = None
    record_audit_event(
        db,
        tenant_id=user.tenant_id,
        user_id=user.id,
        action="auth.email_verified",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()


def resend_email_verification(db: Session, identify_db: Session, email: str) -> None:
    """Sends a new link to every unverified account with this address; silent otherwise."""
    for tenant_id, _name in identify_service.resolve_tenants_for_email(identify_db, email):
        set_tenant_context(db, str(tenant_id))
        user = db.execute(
            select(User).where(
                User.tenant_id == tenant_id,
                User.email == email,
                User.is_active.is_(True),
                User.email_verified_at.is_(None),
            )
        ).scalar_one_or_none()
        if user is None:
            continue
        try:
            issue_email_verification(db, user)
        except ConfigurationError:
            logger.error("verification email not sent: SMTP is not configured")
            db.rollback()
            continue
        db.commit()
