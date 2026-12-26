"""Tenant session credentials (C10).

The cookie carries a random secret. The database keeps only its SHA-256, so a copy of the
`sessions` table (backup, replica, injection) does not let anyone sign in. A fast hash is right
here, unlike for passwords: the secret is 256 random bits, there is nothing to guess.
"""

import hashlib
import secrets
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.identity import Session as SessionModel


def new_token() -> tuple[str, str]:
    """(secret for the cookie, hash to store)."""
    secret = secrets.token_urlsafe(32)
    return secret, hash_token(secret)


def hash_token(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def find_session(db: Session, secret: str) -> SessionModel | None:
    """The session a cookie value belongs to, or None.

    Rows issued before hashing existed have no hash and a UUID cookie equal to their id; they are
    accepted until they expire (migration a4c6e8b0d2f5). A row that has a hash is never reachable
    by its id, so the ids shown in the session list are not credentials.
    """
    condition = SessionModel.token_hash == hash_token(secret)
    try:
        legacy_id = UUID(secret)
    except ValueError:
        legacy_id = None
    if legacy_id is not None:
        condition = or_(
            condition, (SessionModel.id == legacy_id) & SessionModel.token_hash.is_(None)
        )
    return db.execute(select(SessionModel).where(condition)).scalar_one_or_none()
