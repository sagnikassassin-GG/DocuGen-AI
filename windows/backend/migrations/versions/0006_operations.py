"""Persist deletion records, evaluation reports and run list indexes."""

from alembic import op

revision = "0006_operations"
down_revision = "0005_memory"


def upgrade():
    op.execute("""CREATE TABLE deletion_ledger(owner_id uuid NOT NULL,kind text NOT NULL,target uuid NOT NULL,
        deleted_at timestamptz NOT NULL DEFAULT now(),PRIMARY KEY(owner_id,kind,target))""")
    op.execute("""CREATE FUNCTION record_nexus_deletion() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path=pg_catalog AS $$ BEGIN
        INSERT INTO public.deletion_ledger(owner_id,kind,target) VALUES(OLD.owner_id,TG_TABLE_NAME,OLD.id)
        ON CONFLICT DO NOTHING; RETURN OLD; END $$""")
    op.execute("REVOKE ALL ON FUNCTION record_nexus_deletion() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER remember_delete AFTER DELETE ON conversations FOR EACH ROW EXECUTE FUNCTION record_nexus_deletion()"
    )
    for t in ("memories", "documents"):
        op.execute(
            f"CREATE TRIGGER remember_delete AFTER UPDATE OF deleted_at ON {t} FOR EACH ROW WHEN (OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL) EXECUTE FUNCTION record_nexus_deletion()"
        )
        op.execute(
            f"INSERT INTO deletion_ledger SELECT owner_id,'{t}',id,deleted_at FROM {t} WHERE deleted_at IS NOT NULL"
        )
    op.execute("""CREATE TABLE evaluations(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),owner_id uuid NOT NULL REFERENCES users(id),
        created_at timestamptz NOT NULL DEFAULT now(),split text NOT NULL,configuration text NOT NULL,report jsonb NOT NULL)""")
    op.execute("ALTER TABLE evaluations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE evaluations FORCE ROW LEVEL SECURITY")
    pred = "owner_id=NULLIF(current_setting('nexus.owner',true),'')::uuid"
    op.execute(
        f"CREATE POLICY owned ON evaluations TO nexus_app USING ({pred}) WITH CHECK ({pred})"
    )
    op.execute("GRANT SELECT,INSERT ON evaluations TO nexus_app")
    op.execute(
        "CREATE INDEX runs_owner_created ON agent_runs(owner_id,created_at DESC,id)"
    )


def downgrade():
    op.execute("DROP INDEX runs_owner_created")
    op.drop_table("evaluations")
    for t in ("memories", "documents", "conversations"):
        op.execute(f"DROP TRIGGER remember_delete ON {t}")
    op.execute("DROP FUNCTION record_nexus_deletion()")
    op.drop_table("deletion_ledger")
