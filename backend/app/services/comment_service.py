from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.auth import _load_role_and_permissions
from app.core.db import set_tenant_context
from app.core.errors import ForbiddenError, NotFoundError, UnauthorizedError, ValidationAppError
from app.core.pagination import DEFAULT_LIST_CAP
from app.models.comment import Comment, CommentMention
from app.models.identity import User
from app.schemas.comment import CommentCreateRequest, CommentOut, MentionedUserOut
from app.services import notification_service
from app.services.owner_access import authorize_owner_access


def _to_out_many(db: Session, tenant_id: UUID, comments: list[Comment]) -> list[CommentOut]:
    """Serialises comments with the author names and mentions loaded in two queries in
    total, however many comments there are."""
    set_tenant_context(db, str(tenant_id))
    if not comments:
        return []
    author_names = {
        uid: name
        for uid, name in db.execute(
            select(User.id, User.name).where(User.id.in_({c.author_id for c in comments}))
        )
    }
    mentions: dict[UUID, list[MentionedUserOut]] = {}
    for comment_id, uid, name in db.execute(
        select(CommentMention.comment_id, User.id, User.name)
        .join(User, CommentMention.user_id == User.id)
        .where(CommentMention.comment_id.in_([c.id for c in comments]))
    ).all():
        mentions.setdefault(comment_id, []).append(MentionedUserOut(id=uid, name=name))
    return [
        CommentOut(
            id=c.id,
            owner_type=c.owner_type,
            owner_id=c.owner_id,
            body=c.body,
            author_id=c.author_id,
            author_name=author_names.get(c.author_id),
            mentioned_users=mentions.get(c.id, []),
            created_at=c.created_at,
        )
        for c in comments
    ]


def _to_out(db: Session, tenant_id: UUID, comment: Comment) -> CommentOut:
    return _to_out_many(db, tenant_id, [comment])[0]


def list_comments(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    user_id: UUID,
    owner_type: str,
    owner_id: UUID,
    limit: int = DEFAULT_LIST_CAP,
) -> list[CommentOut]:
    """The newest `limit` comments, oldest first."""
    authorize_owner_access(db, tenant_id, role_code, user_id, owner_type, owner_id)
    set_tenant_context(db, str(tenant_id))
    rows = list(
        db.execute(
            select(Comment)
            .where(
                Comment.tenant_id == tenant_id,
                Comment.owner_type == owner_type,
                Comment.owner_id == owner_id,
            )
            .order_by(Comment.created_at.desc())
            .limit(limit)
        ).scalars()
    )
    rows.reverse()
    return _to_out_many(db, tenant_id, rows)


def _can_open_record(
    db: Session, tenant_id: UUID, user: User, owner_type: str, owner_id: UUID
) -> bool:
    """Whether `user` may open the record a comment is on, by the same rule as reading it."""
    try:
        # The same role tier the person's own session would carry (custom roles included).
        role_code, _, _ = _load_role_and_permissions(db, tenant_id, user.id)
        authorize_owner_access(db, tenant_id, role_code, user.id, owner_type, owner_id)
    except (ForbiddenError, NotFoundError, UnauthorizedError):
        return False
    return True


def create_comment(
    db: Session,
    tenant_id: UUID,
    role_code: str,
    actor_user_id: UUID,
    owner_type: str,
    owner_id: UUID,
    req: CommentCreateRequest,
) -> CommentOut:
    authorize_owner_access(db, tenant_id, role_code, actor_user_id, owner_type, owner_id)

    mentioned_users: list[User] = []
    if req.mentioned_user_ids:
        mentioned_users = list(
            db.execute(
                select(User).where(User.tenant_id == tenant_id, User.id.in_(req.mentioned_user_ids))
            )
            .scalars()
            .all()
        )
        found_ids = {u.id for u in mentioned_users}
        missing = set(req.mentioned_user_ids) - found_ids
        if missing:
            names = ", ".join(str(m) for m in missing)
            raise ValidationAppError(f"Unknown mentioned user(s): {names}")

    author_name = db.execute(select(User.name).where(User.id == actor_user_id)).scalar_one_or_none()

    comment = Comment(
        tenant_id=tenant_id,
        owner_type=owner_type,
        owner_id=owner_id,
        body=req.body,
        author_id=actor_user_id,
    )
    db.add(comment)
    db.flush()

    for mentioned_id in req.mentioned_user_ids:
        db.add(CommentMention(tenant_id=tenant_id, comment_id=comment.id, user_id=mentioned_id))
    db.flush()

    for mentioned_user in mentioned_users:
        # The notification carries the comment text, so it goes only to people who may
        # open the record. The mention is still saved on the comment.
        if not _can_open_record(db, tenant_id, mentioned_user, owner_type, owner_id):
            continue
        notification_service.notify(
            db,
            tenant_id,
            actor_user_id,
            mentioned_user.id,
            mentioned_user.email,
            "mention",
            f"{author_name or 'Someone'} mentioned you in a comment",
            req.body,
            owner_type,
            owner_id,
        )

    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="comment.created",
        entity_type=owner_type,
        entity_id=owner_id,
        metadata={"comment_id": str(comment.id), "mentioned_count": len(req.mentioned_user_ids)},
    )
    db.commit()
    return _to_out(db, tenant_id, comment)


def _get_comment_or_404(db: Session, tenant_id: UUID, comment_id: UUID) -> Comment:
    comment = db.execute(
        select(Comment).where(Comment.tenant_id == tenant_id, Comment.id == comment_id)
    ).scalar_one_or_none()
    if comment is None:
        raise NotFoundError("Comment not found")
    return comment


def delete_comment(
    db: Session, tenant_id: UUID, role_code: str, actor_user_id: UUID, comment_id: UUID
) -> None:
    comment = _get_comment_or_404(db, tenant_id, comment_id)
    authorize_owner_access(
        db, tenant_id, role_code, actor_user_id, comment.owner_type, comment.owner_id
    )

    if comment.author_id != actor_user_id and role_code not in ("admin", "manager"):
        raise ForbiddenError("You may only delete your own comments")

    db.query(CommentMention).filter(CommentMention.comment_id == comment.id).delete()
    db.delete(comment)

    record_audit_event(
        db,
        tenant_id=tenant_id,
        user_id=actor_user_id,
        action="comment.deleted",
        entity_type=comment.owner_type,
        entity_id=comment.owner_id,
        metadata={"comment_id": str(comment.id)},
    )
    db.commit()
