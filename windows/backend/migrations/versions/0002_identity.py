"""Account identity and row-level ownership for the first private resources."""

from alembic import op

revision = "0002_identity"
down_revision = "0001_foundation"

TABLES = (
    "users",
    "sessions",
    "refresh_tokens",
    "conversations",
    "messages",
    "documents",
)


def upgrade():
    op.execute("""CREATE TABLE users (
        id uuid PRIMARY KEY, normalized_email text UNIQUE NOT NULL,
        password_hash text NOT NULL, role text NOT NULL DEFAULT 'user'
        CHECK (role IN ('user','operator')), created_at timestamptz NOT NULL DEFAULT now()
    )""")
    op.execute("""CREATE TABLE sessions (
        id uuid PRIMARY KEY, owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        expires_at timestamptz NOT NULL, revoked_at timestamptz, UNIQUE(owner_id,id)
    )""")
    op.execute("""CREATE TABLE refresh_tokens (
        digest text PRIMARY KEY, owner_id uuid NOT NULL, session_id uuid NOT NULL,
        used_at timestamptz,
        FOREIGN KEY(owner_id,session_id) REFERENCES sessions(owner_id,id) ON DELETE CASCADE
    )""")
    op.execute("""CREATE TABLE conversations (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES users(id),
        title text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id)
    )""")
    op.execute("""CREATE TABLE messages (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL,
        conversation_id uuid NOT NULL, role text NOT NULL CHECK (role IN ('user','assistant')),
        content text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(owner_id,id), FOREIGN KEY(owner_id,conversation_id)
            REFERENCES conversations(owner_id,id) ON DELETE CASCADE
    )""")
    op.execute("""CREATE TABLE documents (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL REFERENCES users(id),
        filename text NOT NULL, mime text NOT NULL, bytes bigint NOT NULL CHECK(bytes >= 0),
        sha256 text NOT NULL, storage_key uuid UNIQUE NOT NULL, version integer NOT NULL DEFAULT 1,
        state text NOT NULL DEFAULT 'stored', deleted_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner_id,id)
    )""")
    for table in TABLES:
        key = "id" if table == "users" else "owner_id"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        owner = f"{key} = NULLIF(current_setting('nexus.owner',true),'')::uuid"
        op.execute(
            f"CREATE POLICY owned ON {table} TO nexus_app USING ({owner}) WITH CHECK ({owner})"
        )
    # Only the migration role owns this fixed, exact-email lookup. Pin all object names.
    op.execute("""CREATE FUNCTION public.login_record(address text)
        RETURNS TABLE(id uuid, password_hash text)
        LANGUAGE sql SECURITY DEFINER STABLE SET search_path = pg_catalog
        AS 'SELECT u.id,u.password_hash FROM public.users u WHERE u.normalized_email = address'""")
    op.execute("REVOKE ALL ON FUNCTION public.login_record(text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.login_record(text) TO nexus_app")
    op.execute(
        "GRANT SELECT(id,normalized_email), INSERT(id,normalized_email,password_hash) ON users TO nexus_app"
    )
    op.execute(
        "GRANT SELECT, INSERT ON sessions, refresh_tokens, conversations, messages, documents TO nexus_app"
    )
    op.execute("GRANT UPDATE(revoked_at) ON sessions TO nexus_app")
    op.execute("GRANT UPDATE(used_at) ON refresh_tokens TO nexus_app")
    op.execute("GRANT DELETE ON conversations TO nexus_app")
    op.execute("CREATE INDEX refresh_family ON refresh_tokens(owner_id, session_id)")
    op.execute(
        "CREATE INDEX messages_page ON messages(owner_id,conversation_id,created_at,id)"
    )


def downgrade():
    op.execute("DROP FUNCTION public.login_record(text)")
    for table in reversed(TABLES):
        op.drop_table(table)
