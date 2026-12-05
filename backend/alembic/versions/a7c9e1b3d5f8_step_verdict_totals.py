"""ADR-177: step verdict totals, kept by triggers, for the dashboard summary

The Overview dashboard counted every recorded step verdict of the tenant on each cache
miss (a scan of all execution steps: 536 ms mean at 200k steps, linear in history). The
counts now come from `step_verdict_totals`, one small row per (tenant, project, verdict,
shard), kept exact by triggers on `execution_steps` (insert, verdict change, delete) and on
`test_runs` (soft delete and restore of a run take its steps out of / back into the
totals). The 30-day baseline (state 30 days ago) still needs history, so the service
caches it for 15 minutes per worker.

Rows are spread over 8 shards so concurrent verdict writes in one project rarely update the
same row; readers sum the shards.

Revision ID: a7c9e1b3d5f8
Revises: e6a8c0d2f4b7
Create Date: 2026-12-05 12:00:00.000000
"""

from alembic import op

revision = "a7c9e1b3d5f8"
down_revision = "e6a8c0d2f4b7"
branch_labels = None
depends_on = None

APP_ROLE = "qtesthub_app"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE step_verdict_totals (
            tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
            project_id uuid NOT NULL,
            verdict text NOT NULL,
            shard smallint NOT NULL,
            n bigint NOT NULL DEFAULT 0,
            PRIMARY KEY (tenant_id, project_id, verdict, shard)
        )
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION step_totals_bump(
            p_tenant uuid, p_run_case uuid, p_verdict text, p_delta integer
        ) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
        DECLARE
            v_project uuid;
            v_deleted timestamptz;
        BEGIN
            IF p_verdict IS NULL THEN
                RETURN;
            END IF;
            SELECT r.project_id, r.deleted_at INTO v_project, v_deleted
            FROM test_run_cases rc JOIN test_runs r ON r.id = rc.test_run_id
            WHERE rc.id = p_run_case;
            -- Steps of a soft-deleted run are not counted (they come back on restore).
            IF v_project IS NULL OR v_deleted IS NOT NULL THEN
                RETURN;
            END IF;
            INSERT INTO step_verdict_totals (tenant_id, project_id, verdict, shard, n)
            VALUES (p_tenant, v_project, p_verdict, floor(random() * 8)::smallint, p_delta)
            ON CONFLICT (tenant_id, project_id, verdict, shard)
            DO UPDATE SET n = step_verdict_totals.n + EXCLUDED.n;
        END $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION execution_steps_totals_trg() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                PERFORM step_totals_bump(NEW.tenant_id, NEW.test_run_case_id, NEW.verdict, 1);
            ELSIF TG_OP = 'DELETE' THEN
                PERFORM step_totals_bump(OLD.tenant_id, OLD.test_run_case_id, OLD.verdict, -1);
            ELSIF NEW.verdict IS DISTINCT FROM OLD.verdict
                  OR NEW.test_run_case_id IS DISTINCT FROM OLD.test_run_case_id THEN
                PERFORM step_totals_bump(OLD.tenant_id, OLD.test_run_case_id, OLD.verdict, -1);
                PERFORM step_totals_bump(NEW.tenant_id, NEW.test_run_case_id, NEW.verdict, 1);
            END IF;
            RETURN NULL;
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER execution_steps_totals
        AFTER INSERT OR DELETE OR UPDATE OF verdict, test_run_case_id ON execution_steps
        FOR EACH ROW EXECUTE FUNCTION execution_steps_totals_trg()
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION test_runs_totals_trg() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
        DECLARE
            v_delta integer;
        BEGIN
            IF (OLD.deleted_at IS NULL) = (NEW.deleted_at IS NULL) THEN
                RETURN NULL;
            END IF;
            v_delta := CASE WHEN NEW.deleted_at IS NULL THEN 1 ELSE -1 END;
            INSERT INTO step_verdict_totals (tenant_id, project_id, verdict, shard, n)
            SELECT NEW.tenant_id, NEW.project_id, s.verdict, 0, count(*) * v_delta
            FROM execution_steps s JOIN test_run_cases rc ON rc.id = s.test_run_case_id
            WHERE rc.test_run_id = NEW.id AND s.verdict IS NOT NULL
            GROUP BY s.verdict
            ON CONFLICT (tenant_id, project_id, verdict, shard)
            DO UPDATE SET n = step_verdict_totals.n + EXCLUDED.n;
            RETURN NULL;
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER test_runs_totals
        AFTER UPDATE OF deleted_at ON test_runs
        FOR EACH ROW EXECUTE FUNCTION test_runs_totals_trg()
        """
    )
    # Backfill from the existing steps (same rule as the dashboard query: recorded
    # verdicts of runs that are not deleted).
    op.execute(
        """
        INSERT INTO step_verdict_totals (tenant_id, project_id, verdict, shard, n)
        SELECT s.tenant_id, r.project_id, s.verdict, 0, count(*)
        FROM execution_steps s
        JOIN test_run_cases rc ON rc.id = s.test_run_case_id
        JOIN test_runs r ON r.id = rc.test_run_id
        WHERE s.verdict IS NOT NULL AND r.deleted_at IS NULL
        GROUP BY s.tenant_id, r.project_id, s.verdict
        """
    )
    op.execute("ALTER TABLE step_verdict_totals ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE step_verdict_totals FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON step_verdict_totals
        USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
        WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
        """
    )
    # Read-only for the app role: only the triggers (SECURITY DEFINER) write it.
    op.execute(f"GRANT SELECT ON step_verdict_totals TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS test_runs_totals ON test_runs")
    op.execute("DROP TRIGGER IF EXISTS execution_steps_totals ON execution_steps")
    op.execute("DROP FUNCTION IF EXISTS test_runs_totals_trg()")
    op.execute("DROP FUNCTION IF EXISTS execution_steps_totals_trg()")
    op.execute("DROP FUNCTION IF EXISTS step_totals_bump(uuid, uuid, text, integer)")
    op.execute("DROP TABLE IF EXISTS step_verdict_totals")
