"""Run the thread graph with a tenant-scoped PostgreSQL saver."""

from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import text
from sqlalchemy.engine import make_url

from backend.config import settings


def resume(flow, db, job, run):
    owner = job["owner_id"]
    thread = str(run["conversation_id"])
    # Serialize worker transitions and conversation deletion with the same lock.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:thread,1))"),
        {"thread": thread},
    )
    if not db.scalar(
        text("SELECT id FROM conversations WHERE owner_id=:owner AND id=:id"),
        {"owner": owner, "id": run["conversation_id"]},
    ):
        return {}
    url = make_url(settings().worker_database_url.get_secret_value()).set(
        drivername="postgresql"
    )
    with PostgresSaver.from_conn_string(
        url.render_as_string(hide_password=False)
    ) as saver:
        saver.conn.execute("SELECT set_config('nexus.owner',%s,false)", (str(owner),))
        app = flow.compile(checkpointer=saver)
        cfg = {"configurable": {"thread_id": thread}, "recursion_limit": 24}
        state = app.get_state(cfg)
        rid = str(job["target"])
        if state.values.get("run_id") == rid:
            if not state.next:
                return state.values
            return app.invoke(None, cfg)
        return app.invoke({"run_id": rid}, cfg)
