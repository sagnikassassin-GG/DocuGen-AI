"""Persist bounded research runs, their events, tool receipts and source snapshots."""

from alembic import op

revision = "0004_research"
down_revision = "0003_document_answers"


def upgrade():
    op.execute("""ALTER TABLE agent_runs ADD COLUMN options jsonb NOT NULL DEFAULT '{}',
        ADD COLUMN call_limit smallint NOT NULL DEFAULT 6, ADD COLUMN calls smallint NOT NULL DEFAULT 0,
        ADD COLUMN started_at timestamptz, ADD COLUMN deadline timestamptz,
        ADD COLUMN event_seq bigint NOT NULL DEFAULT 0""")
    op.execute(
        "ALTER TABLE evidence ALTER COLUMN chunk_id DROP NOT NULL, ADD COLUMN source jsonb"
    )
    op.execute("""CREATE TABLE run_events(owner_id uuid NOT NULL,run_id uuid NOT NULL,seq bigint NOT NULL,
        type text NOT NULL,payload jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(run_id,seq),FOREIGN KEY(owner_id,run_id) REFERENCES agent_runs(owner_id,id) ON DELETE CASCADE)""")
    op.execute("""CREATE TABLE tool_calls(owner_id uuid NOT NULL,run_id uuid NOT NULL,step text NOT NULL,
        tool text NOT NULL,started_at timestamptz NOT NULL DEFAULT clock_timestamp(),duration_ms integer,
        outcome text NOT NULL DEFAULT 'unknown',receipt jsonb,
        PRIMARY KEY(run_id,step),FOREIGN KEY(owner_id,run_id) REFERENCES agent_runs(owner_id,id) ON DELETE CASCADE)""")
    op.execute("""CREATE TABLE source_cache(owner_id uuid NOT NULL REFERENCES users(id),key text NOT NULL,
        source jsonb NOT NULL,expires_at timestamptz NOT NULL,PRIMARY KEY(owner_id,key))""")
    for table in ("run_events", "tool_calls", "source_cache"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        pred = "owner_id=NULLIF(current_setting('nexus.owner',true),'')::uuid"
        op.execute(
            f"CREATE POLICY owned ON {table} TO nexus_app,nexus_worker USING ({pred}) WITH CHECK ({pred})"
        )
    op.execute("GRANT SELECT, INSERT ON run_events TO nexus_worker,nexus_app")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON tool_calls,source_cache TO nexus_worker"
    )
    op.execute("GRANT UPDATE(event_seq,status,finished_at) ON agent_runs TO nexus_app")
    op.execute(
        "GRANT UPDATE(event_seq,calls,started_at,deadline) ON agent_runs TO nexus_worker"
    )


def downgrade():
    for table in ("run_events", "tool_calls", "source_cache"):
        op.drop_table(table)
    op.execute("DELETE FROM evidence WHERE chunk_id IS NULL")
    op.execute(
        "ALTER TABLE evidence DROP COLUMN source, ALTER COLUMN chunk_id SET NOT NULL"
    )
    op.execute("""ALTER TABLE agent_runs DROP COLUMN options,DROP COLUMN call_limit,DROP COLUMN calls,
        DROP COLUMN started_at,DROP COLUMN deadline,DROP COLUMN event_seq""")
