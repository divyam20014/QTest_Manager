import secrets
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from uuid import UUID

from pydantic import EmailStr, TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import set_tenant_context
from app.core.errors import AppError, ConfigurationError, UnauthorizedError, ValidationAppError
from app.core.pii import audit_email_fields
from app.core.security import hash_password, verify_password
from app.core.smtp import open_smtp
from app.models.identity import Role, User
from app.models.project import Project, ProjectMember
from app.models.user_invite import UserInvite
from app.schemas.user import (
    BulkInviteOut,
    BulkInviteRequest,
    BulkInviteRowResult,
    UserInviteOut,
    UserInviteRequest,
)
from app.services import plan_limits

settings = get_settings()


def _role_id_for_code(db: Session, code: str) -> UUID:
    role_id = db.execute(select(Role.id).where(Role.code == code)).scalar_one_or_none()
    if role_id is None:
        raise ValidationAppError(f"Unknown role: {code}")
    return role_id


def _deliver_invite_email(recipient_email: str, invite_link: str) -> None:
    """Mirrors notification_service._deliver_email's simulated/real split
    (ADR-032/051): "simulated" is a no-op here -- the caller instead
    returns the raw token in the API response. "real" sends it by email,
    failing loudly rather than silently if SMTP isn't configured."""
    if settings.notification_email_delivery_mode != "real":
        return
    if not settings.smtp_host:
        raise ConfigurationError(
            "Notification email delivery mode is 'real' but SMTP is not configured "
            "(smtp_host is empty)"
        )

    message = EmailMessage()
    message["Subject"] = "You've been invited to Q-Vera"
    message["From"] = settings.smtp_from_email
    message["To"] = recipient_email
    message.set_content(
        f"You've been invited to join a Q-Vera organization. Accept your invite here:\n\n"
        f"{invite_link}\n\nThis link expires in {settings.user_invite_ttl_hours} hours."
    )

    with open_smtp(settings) as client:
        client.send_message(message)


def create_invite(
    db: Session, tenant_id: UUID, actor_user_id: UUID, req: UserInviteRequest
) -> UserInviteOut:
    existing_user = db.execute(
        select(User.id).where(User.tenant_id == tenant_id, User.email == req.email)
    ).scalar_one_or_none()
    if existing_user is not None:
        raise ValidationAppError("A user with this email already exists in this tenant")

    existing_pending = (
        db.execute(
            select(UserInvite.id).where(
                UserInvite.tenant_id == tenant_id,
                UserInvite.email == req.email,
                UserInvite.accepted_at.is_(None),
                UserInvite.expires_at > datetime.now(UTC),  # an expired invite is not pending
            )
        )
        .scalars()
        .first()
    )
    if existing_pending is not None:
        raise ValidationAppError("An invite for this email is already pending")

    project_ids = list(dict.fromkeys(req.project_ids))
    if project_ids:
        found = set(
            db.execute(
                select(Project.id).where(
                    Project.tenant_id == tenant_id, Project.id.in_(project_ids)
                )
            ).scalars()
        )
        if found != set(project_ids):
            raise ValidationAppError("One of the projects for this invite was not found")
    role_id = _role_id_for_code(db, req.role)
    from app.services.user_service import ensure_actor_outranks

    ensure_actor_outranks(db, actor_user_id, role_id=role_id)
    secret = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    invite = UserInvite(
        tenant_id=tenant_id,
        email=req.email,
        name=req.name,
        role_id=role_id,
        invited_by=actor_user_id,
        project_ids=project_ids,
        token_hash=hash_password(secret),
        expires_at=now + timedelta(hours=settings.user_invite_ttl_hours),
    )
    db.add(invite)
    db.flush()

    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="user.invited",
        entity_type="user_invite",
        entity_id=invite.id,
        metadata={
            **audit_email_fields(req.email),
            "role": req.role,
            "project_ids": [str(p) for p in project_ids],
        },
    )
    db.commit()

    token = f"{invite.id}.{secret}"
    base = settings.app_base_url.strip().rstrip("/")  # absolute when APP_BASE_URL is set
    invite_link = f"{base}/accept-invite/{token}"
    _deliver_invite_email(req.email, invite_link)

    return UserInviteOut(
        id=invite.id,
        email=invite.email,
        expires_at=invite.expires_at,
        invite_token=token if settings.notification_email_delivery_mode != "real" else None,
    )


_EMAIL: TypeAdapter[str] = TypeAdapter(EmailStr)
_INVITE_ROLES = ("admin", "manager", "tester")
_ROLE_ALIASES = {"developer": "tester", "dev": "tester", "qa": "tester", "pm": "manager"}


def _normalise_role(raw: str) -> str:
    """Spreadsheets say "Developer" or "PM"; map the common names onto the three
    system roles. Anything else falls through and is rejected as an unknown role."""
    key = raw.strip().lower()
    return _ROLE_ALIASES.get(key, key)


def _project_names(db: Session, tenant_id: UUID) -> dict[str, list[UUID]]:
    """Lower-cased project name -> ids, for resolving a bulk upload's `projects` column."""
    names: dict[str, list[UUID]] = {}
    for pid, name in db.execute(
        select(Project.id, Project.name).where(Project.tenant_id == tenant_id)
    ):
        names.setdefault(name.strip().lower(), []).append(pid)
    return names


def _resolve_projects(raw: str, names: dict[str, list[UUID]]) -> list[UUID]:
    """Turn "Apex; Beta | apex" into project ids (no repeats, order kept). A name that
    matches no project, or more than one, is an error: guessing would put a person into the
    wrong project."""
    ids: list[UUID] = []
    for part in raw.replace("|", ";").split(";"):
        name = part.strip()
        if not name:
            continue
        matches = names.get(name.lower(), [])
        if not matches:
            raise ValidationAppError(f"Project '{name}' was not found")
        if len(matches) > 1:
            raise ValidationAppError(f"More than one project is named '{name}'")
        if matches[0] not in ids:
            ids.append(matches[0])
    return ids


def bulk_invite(
    db: Session, tenant_id: UUID, actor_user_id: UUID, req: BulkInviteRequest
) -> BulkInviteOut:
    """Invite many people at once. Rows are independent: each is validated and
    invited on its own, and a bad row is reported without stopping the rest."""
    results: list[BulkInviteRowResult] = []
    set_tenant_context(db, str(tenant_id))
    project_names = (
        _project_names(db, tenant_id) if any(r.projects.strip() for r in req.rows) else {}
    )
    seen: set[str] = set()
    for index, row in enumerate(req.rows, start=1):
        # The tenant GUC is transaction-local: each row's commit/rollback clears it.
        set_tenant_context(db, str(tenant_id))
        email = row.email.strip()
        try:
            checked = _EMAIL.validate_python(email)
        except PydanticValidationError:
            results.append(
                BulkInviteRowResult(row=index, email=email, status="error", message="Invalid email")
            )
            continue
        key = str(checked).lower()
        name = row.name.strip()
        if not name:
            results.append(
                BulkInviteRowResult(
                    row=index, email=email, status="error", message="Name is required"
                )
            )
            continue
        if key in seen:
            results.append(
                BulkInviteRowResult(
                    row=index, email=email, status="error", message="Duplicate email in this file"
                )
            )
            continue
        seen.add(key)
        role = _normalise_role(row.role)
        if role not in _INVITE_ROLES:
            results.append(
                BulkInviteRowResult(
                    row=index,
                    email=email,
                    status="error",
                    message=f"Unknown role '{row.role.strip()}' (use admin, manager or tester)",
                )
            )
            continue
        try:
            project_ids = _resolve_projects(row.projects, project_names)
            if req.dry_run:
                _check_invitable(db, tenant_id, key, role)
                results.append(BulkInviteRowResult(row=index, email=email, status="ready"))
                continue
            out = create_invite(
                db,
                tenant_id,
                actor_user_id,
                UserInviteRequest(
                    email=checked,
                    name=name,
                    role=role,  # type: ignore[arg-type]
                    project_ids=project_ids,
                ),
            )
        except (AppError, PydanticValidationError) as exc:
            db.rollback()
            message = exc.message if isinstance(exc, AppError) else "Unknown role"
            results.append(
                BulkInviteRowResult(row=index, email=email, status="error", message=message)
            )
            continue
        results.append(
            BulkInviteRowResult(
                row=index, email=email, status="invited", invite_token=out.invite_token
            )
        )
    failed = sum(1 for r in results if r.status == "error")
    return BulkInviteOut(
        dry_run=req.dry_run,
        invited=len(results) - failed,
        failed=failed,
        results=results,
    )


def _check_invitable(db: Session, tenant_id: UUID, email: str, role: str) -> None:
    _role_id_for_code(db, role)
    if db.execute(
        select(User.id).where(User.tenant_id == tenant_id, User.email == email)
    ).scalar_one_or_none():
        raise ValidationAppError("A user with this email already exists in this tenant")
    if db.execute(
        select(UserInvite.id).where(
            UserInvite.tenant_id == tenant_id,
            UserInvite.email == email,
            UserInvite.accepted_at.is_(None),
        )
    ).scalar_one_or_none():
        raise ValidationAppError("An invite for this email is already pending")


def _parse_token(token: str) -> tuple[UUID, str]:
    invite_id_raw, sep, secret = token.partition(".")
    if not sep:
        raise UnauthorizedError("Invalid or expired invite")
    try:
        invite_id = UUID(invite_id_raw)
    except ValueError as exc:
        raise UnauthorizedError("Invalid or expired invite") from exc
    return invite_id, secret


def accept_invite(db: Session, token: str, password: str) -> User:
    """Public, unauthenticated. `user_invites` is deliberately exempt from
    RLS (ADR-053, mirroring ADR-015's Session exemption) so this row --
    and therefore its tenant_id -- can be resolved before any tenant
    context exists."""
    invite_id, secret = _parse_token(token)

    invite = db.execute(select(UserInvite).where(UserInvite.id == invite_id)).scalar_one_or_none()
    if invite is None or not verify_password(secret, invite.token_hash):
        raise UnauthorizedError("Invalid or expired invite")
    if invite.accepted_at is not None:
        raise UnauthorizedError("This invite has already been used")
    if invite.expires_at < datetime.now(UTC):
        raise UnauthorizedError("This invite has expired")

    set_tenant_context(db, str(invite.tenant_id))
    plan_limits.enforce_seat_limit(db, invite.tenant_id)

    user = User(
        tenant_id=invite.tenant_id,
        email=invite.email,
        name=invite.name,
        role_id=invite.role_id,
        password_hash=hash_password(password),
    )
    db.add(user)
    db.flush()

    invite.accepted_at = datetime.now(UTC)

    # The projects named on the invite. One that has since been deleted is skipped.
    joined = [
        pid
        for pid in db.execute(
            select(Project.id).where(
                Project.tenant_id == invite.tenant_id, Project.id.in_(invite.project_ids or [])
            )
        ).scalars()
    ]
    for pid in joined:
        db.add(ProjectMember(project_id=pid, user_id=user.id))
        record_audit_event(
            db,
            tenant_id=invite.tenant_id,
            user_id=invite.invited_by,
            action="project.member_added",
            entity_type="project",
            entity_id=pid,
            metadata={"user_id": str(user.id), "reason": "invite"},
        )

    record_audit_event(
        db,
        tenant_id=invite.tenant_id,
        user_id=user.id,
        action="user.invite_accepted",
        entity_type="user",
        entity_id=user.id,
        metadata={**audit_email_fields(invite.email), "invite_id": str(invite.id)},
    )
    db.commit()
    return user


def list_pending_invites(db: Session, tenant_id: UUID) -> list[UserInvite]:
    set_tenant_context(db, str(tenant_id))
    return list(
        db.execute(
            select(UserInvite)
            .where(UserInvite.tenant_id == tenant_id, UserInvite.accepted_at.is_(None))
            .order_by(UserInvite.created_at.desc())
        ).scalars()
    )


__all__ = ["create_invite", "bulk_invite", "accept_invite", "list_pending_invites"]
