"""Approved memories, privacy settings and owner-scoped graph checkpoints."""

from alembic import op

revision = "0005_memory"
down_revision = "0004_research"
CHECKPOINTS = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")


def upgrade():
    op.execute("""CREATE TABLE user_settings(owner_id uuid PRIMARY KEY REFERENCES users(id),
        web_enabled boolean NOT NULL DEFAULT true, memory_enabled boolean NOT NULL DEFAULT true, provider text NOT NULL DEFAULT 'builtin',
        private_cloud_consent boolean NOT NULL DEFAULT false)""")
    op.execute("""CREATE TABLE memories(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),owner_id uuid NOT NULL REFERENCES users(id),
        kind text NOT NULL CHECK(kind IN ('semantic','episodic','procedural')), label text NOT NULL, value text NOT NULL,
        version integer NOT NULL DEFAULT 1,indexed_version integer NOT NULL DEFAULT 0, conversation_id uuid,
        approved_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), deleted_at timestamptz,
        FOREIGN KEY(owner_id,conversation_id) REFERENCES conversations(owner_id,id) ON DELETE SET NULL(conversation_id))""")
    op.execute("INSERT INTO user_settings(owner_id) SELECT id FROM users")
    op.execute(
        "CREATE UNIQUE INDEX active_memory_label ON memories(owner_id,lower(label)) WHERE deleted_at IS NULL"
    )
    own = "owner_id=NULLIF(current_setting('nexus.owner',true),'')::uuid"
    for t in ("memories", "user_settings"):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owned ON {t} TO nexus_worker,nexus_app USING ({own}) WITH CHECK ({own})"
        )
        op.execute(f"GRANT SELECT,INSERT,UPDATE ON {t} TO nexus_app")
        op.execute(f"GRANT SELECT ON {t} TO nexus_worker")
    op.execute("GRANT UPDATE(indexed_version) ON memories TO nexus_worker")
    op.execute("GRANT UPDATE(memory_enabled) ON user_settings TO nexus_worker")
    op.execute(
        "ALTER TABLE jobs DROP CONSTRAINT jobs_kind_check, ADD CHECK(kind IN ('ingest','answer','purge','memory_index'))"
    )
    op.execute("ALTER POLICY owned ON conversations TO nexus_app,nexus_worker")
    op.execute("GRANT SELECT ON conversations TO nexus_worker")
    for t in CHECKPOINTS:
        pred = "EXISTS(SELECT 1 FROM conversations c WHERE c.id::text=thread_id AND c.owner_id=NULLIF(current_setting('nexus.owner',true),'')::uuid)"
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY checkpoint_owner ON {t} TO nexus_app,nexus_worker USING ({pred}) WITH CHECK ({pred})"
        )
        op.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON {t} TO nexus_worker")
        op.execute(f"GRANT SELECT(thread_id),DELETE ON {t} TO nexus_app")


def downgrade():
    for t in CHECKPOINTS:
        op.execute(f"REVOKE ALL ON {t} FROM nexus_app,nexus_worker")
        op.execute(f"DROP POLICY checkpoint_owner ON {t}")
        op.execute(f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY")
    op.execute("REVOKE SELECT ON conversations FROM nexus_worker")
    op.execute("ALTER POLICY owned ON conversations TO nexus_app")
    op.execute("DELETE FROM jobs WHERE kind='memory_index'")
    op.execute(
        "ALTER TABLE jobs DROP CONSTRAINT jobs_kind_check, ADD CHECK(kind IN ('ingest','answer','purge'))"
    )
    op.drop_table("memories")
    op.drop_table("user_settings")
