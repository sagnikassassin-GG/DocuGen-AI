"""Create foundation health and persistence records."""

from alembic import op

revision = "0001_foundation"
down_revision = None


def upgrade():
    op.execute(
        "CREATE TABLE worker_heartbeat (name text PRIMARY KEY, seen_at timestamptz NOT NULL)"
    )
    op.execute(
        "CREATE TABLE installation (id uuid PRIMARY KEY DEFAULT gen_random_uuid())"
    )
    op.execute("INSERT INTO installation DEFAULT VALUES")
    op.execute("GRANT SELECT ON worker_heartbeat TO nexus_app")
    op.execute("GRANT SELECT, INSERT, UPDATE ON worker_heartbeat TO nexus_worker")


def downgrade():
    op.drop_table("worker_heartbeat")
    op.drop_table("installation")
