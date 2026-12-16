"""Queue and publish immutable document passages and grounded answers."""

from alembic import op

revision = "0003_document_answers"
down_revision = "0002_identity"

TABLES = ("chunks", "agent_runs", "jobs", "evidence")


def upgrade():
    op.execute("""CREATE TABLE chunks (
        id uuid PRIMARY KEY, owner_id uuid NOT NULL, document_id uuid NOT NULL, version integer NOT NULL,
        ordinal integer NOT NULL, locator jsonb NOT NULL, text_hash text NOT NULL, body text NOT NULL,
        UNIQUE(owner_id,id), UNIQUE(document_id,version,ordinal),
        FOREIGN KEY(owner_id,document_id) REFERENCES documents(owner_id,id) ON DELETE CASCADE)""")
    op.execute("""CREATE TABLE agent_runs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, conversation_id uuid NOT NULL,
        client_key text NOT NULL, request_hash text NOT NULL, question text NOT NULL, document_ids uuid[] NOT NULL,
        status text NOT NULL DEFAULT 'queued', result jsonb, model text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
        FOREIGN KEY(owner_id,conversation_id) REFERENCES conversations(owner_id,id) ON DELETE CASCADE,
        UNIQUE(owner_id,id), UNIQUE(owner_id,conversation_id,client_key))""")
    op.execute("""CREATE UNIQUE INDEX active_thread_run ON agent_runs(conversation_id)
        WHERE status IN ('queued','running')""")
    op.execute("""CREATE TABLE jobs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES users(id),
        kind text NOT NULL CHECK(kind IN ('ingest','answer','purge')), target uuid NOT NULL,
        state text NOT NULL DEFAULT 'queued', attempts integer NOT NULL DEFAULT 0,
        created_at timestamptz NOT NULL DEFAULT now(), lease uuid, lease_until timestamptz, error_code text,
        UNIQUE(owner_id,kind,target))""")
    op.execute(
        "CREATE INDEX jobs_pending ON jobs(state,created_at) WHERE state IN ('queued','running')"
    )
    op.execute("""CREATE TABLE evidence (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL, run_id uuid NOT NULL,
        chunk_id uuid NOT NULL, excerpt text NOT NULL, retrieved_at timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY(owner_id,run_id) REFERENCES agent_runs(owner_id,id) ON DELETE CASCADE,
        FOREIGN KEY(owner_id,chunk_id) REFERENCES chunks(owner_id,id) ON DELETE CASCADE)""")
    op.execute("ALTER TABLE messages ADD COLUMN run_id uuid")
    op.execute(
        "ALTER TABLE messages ADD FOREIGN KEY (owner_id,run_id) REFERENCES agent_runs(owner_id,id) ON DELETE CASCADE"
    )
    op.execute(
        "CREATE UNIQUE INDEX message_per_run_role ON messages(run_id,role) WHERE run_id IS NOT NULL"
    )
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        predicate = "owner_id = NULLIF(current_setting('nexus.owner',true),'')::uuid"
        op.execute(
            f"CREATE POLICY owned ON {table} TO nexus_app,nexus_worker USING ({predicate}) WITH CHECK ({predicate})"
        )
    for table in ("documents", "messages"):
        op.execute(f"ALTER POLICY owned ON {table} TO nexus_app,nexus_worker")
    op.execute("GRANT UPDATE(title) ON conversations TO nexus_app")
    op.execute("GRANT SELECT ON chunks, evidence TO nexus_app")
    op.execute("GRANT INSERT, SELECT ON jobs,agent_runs TO nexus_app")
    op.execute(
        "GRANT UPDATE(state,attempts,lease,lease_until,error_code) ON jobs TO nexus_app"
    )
    op.execute("GRANT UPDATE(state,deleted_at) ON documents TO nexus_app")
    op.execute("GRANT SELECT, UPDATE(state) ON documents TO nexus_worker")
    op.execute("GRANT SELECT, INSERT, DELETE ON chunks TO nexus_worker")
    op.execute("GRANT SELECT, INSERT ON evidence,messages TO nexus_worker")
    op.execute(
        "GRANT SELECT, UPDATE(status,result,finished_at) ON agent_runs TO nexus_worker"
    )
    op.execute(
        "GRANT SELECT, UPDATE(state,error_code,lease_until) ON jobs TO nexus_worker"
    )
    op.execute("""CREATE FUNCTION public.claim_nexus_job() RETURNS SETOF public.jobs
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
        UPDATE public.jobs SET state='running', attempts=attempts+1, lease=gen_random_uuid(),
            lease_until=now()+interval '120 seconds'
        WHERE id=(SELECT id FROM public.jobs WHERE state='queued' OR
            (state='running' AND lease_until < now()) ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1)
        RETURNING * $$""")
    op.execute("REVOKE ALL ON FUNCTION public.claim_nexus_job() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.claim_nexus_job() TO nexus_worker")
    op.execute(
        "INSERT INTO jobs(owner_id,kind,target) SELECT owner_id,'ingest',id FROM documents WHERE deleted_at IS NULL"
    )
    op.execute("ALTER TABLE documents ALTER COLUMN state SET DEFAULT 'pending'")
    op.execute("UPDATE documents SET state='pending' WHERE state='stored'")


def downgrade():
    op.execute("UPDATE documents SET state='stored' WHERE deleted_at IS NULL")
    op.execute("ALTER TABLE documents ALTER COLUMN state SET DEFAULT 'stored'")
    op.execute("DROP FUNCTION public.claim_nexus_job()")
    op.execute("ALTER TABLE messages DROP COLUMN run_id")
    for table in reversed(TABLES):
        op.drop_table(table)
    for table in ("documents", "messages"):
        op.execute(f"ALTER POLICY owned ON {table} TO nexus_app")
    op.execute("REVOKE UPDATE(title) ON conversations FROM nexus_app")
    op.execute("REVOKE UPDATE(state,deleted_at) ON documents FROM nexus_app")
    op.execute("REVOKE SELECT, UPDATE(state) ON documents FROM nexus_worker")
    op.execute("REVOKE SELECT, INSERT ON messages FROM nexus_worker")
