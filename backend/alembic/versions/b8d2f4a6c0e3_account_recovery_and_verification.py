"""password reset links, email verification and forced password change

users: ``must_change_password`` (set by an admin reset, cleared by the next change),
``email_verified_at`` (existing users are treated as verified), and the hashed single-use
tokens behind the emailed password-reset and verification links.
sessions: ``must_change_password`` is copied from the user at sign-in, so the check on every
request reads a row it already loaded.

Revision ID: b8d2f4a6c0e3
Revises: a7c3e5f1b9d2
Create Date: 2026-12-19 16:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "b8d2f4a6c0e3"
down_revision = "a7c3e5f1b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "must_change_password", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    # The default is "now": existing rows count as verified (set by this catalog-only change,
    # which works under row-level security where an UPDATE would match nothing), and so does
    # every user created by an admin, an invite or SCIM. Only self-service signup inserts NULL.
    op.add_column(
        "users",
        sa.Column("email_verified_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.add_column("users", sa.Column("password_reset_token_hash", sa.String()))
    op.add_column("users", sa.Column("password_reset_expires_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("email_verification_token_hash", sa.String()))
    op.add_column("users", sa.Column("email_verification_expires_at", sa.DateTime(timezone=True)))
    op.add_column(
        "sessions",
        sa.Column(
            "must_change_password", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )


def downgrade() -> None:
    op.drop_column("sessions", "must_change_password")
    for column in (
        "email_verification_expires_at",
        "email_verification_token_hash",
        "password_reset_expires_at",
        "password_reset_token_hash",
        "email_verified_at",
        "must_change_password",
    ):
        op.drop_column("users", column)
