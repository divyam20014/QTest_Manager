"""testers accept, decline and claim allocated work; allocation templates (ADR-176)

* `test_allocation_assignments.accepted_at`: when the tester accepted the assignment; the end
  reason `declined` (the tester gave it back).
* `test_allocations.allow_claim` / `claim_cap`: testers may claim the allocation's unassigned
  test cases, at most `claim_cap` open ones each (null = no cap).
* `allocation_templates`: a saved allocation setup (suites, cases, how to give them out) to run
  again with a new name and dates.

The downgrade removes the template table and the new columns; declined assignments become
unassigned.

Revision ID: e6a8c0d2f4b7
Revises: d5f7b9c1e3a6
Create Date: 2026-12-06 09:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "e6a8c0d2f4b7"
down_revision = "d5f7b9c1e3a6"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"
CURRENT = "NULLIF(current_setting('app.current_tenant', true), '')::uuid"
TABLE = "allocation_templates"
END_OLD = "end_reason is null or end_reason in ('reassigned','cancelled','unassigned')"
END_NEW = "end_reason is null or end_reason in ('reassigned','cancelled','unassigned','declined')"


def upgrade() -> None:
    op.add_column(
        "test_allocation_assignments",
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.drop_constraint(
        "ck_allocation_assignments_end", "test_allocation_assignments", type_="check"
    )
    op.create_check_constraint(
        "ck_allocation_assignments_end", "test_allocation_assignments", END_NEW
    )

    op.add_column(
        "test_allocations",
        sa.Column("allow_claim", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("test_allocations", sa.Column("claim_cap", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_test_allocations_claim_cap",
        "test_allocations",
        "claim_cap IS NULL OR claim_cap >= 1",
    )

    op.create_table(
        TABLE,
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("body", postgresql.JSONB(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("char_length(btrim(name)) >= 3", name="ck_allocation_templates_name"),
    )
    op.create_index("ix_allocation_templates_tenant_id", TABLE, ["tenant_id"])
    op.execute(
        f"CREATE UNIQUE INDEX uq_allocation_templates_name ON {TABLE} (tenant_id, lower(name))"
    )
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} "
        f"USING (tenant_id = {CURRENT}) WITH CHECK (tenant_id = {CURRENT})"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLE} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {TABLE}")
    op.drop_table(TABLE)
    op.drop_constraint("ck_test_allocations_claim_cap", "test_allocations", type_="check")
    op.drop_column("test_allocations", "claim_cap")
    op.drop_column("test_allocations", "allow_claim")
    op.execute("SELECT set_config('app.allow_archived_write', 'on', true)")
    op.execute(
        "UPDATE test_allocation_assignments SET end_reason = 'unassigned' "
        "WHERE end_reason = 'declined'"
    )
    op.drop_constraint(
        "ck_allocation_assignments_end", "test_allocation_assignments", type_="check"
    )
    op.create_check_constraint(
        "ck_allocation_assignments_end", "test_allocation_assignments", END_OLD
    )
    op.drop_column("test_allocation_assignments", "accepted_at")
