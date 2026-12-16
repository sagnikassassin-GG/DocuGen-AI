import os
from pathlib import Path

import httpx
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from backend.config import settings


def bootstrap_postgres():
    config = settings()
    env = dotenv_values(os.getenv("NEXUS_ENV_FILE", ".env"))
    app = make_url(config.database_url.get_secret_value())
    worker = make_url(config.worker_database_url.get_secret_value())
    admin = app.set(username="nexus_admin", password=env["POSTGRES_PASSWORD"])
    engine = create_engine(admin, connect_args={"connect_timeout": 5})
    try:
        with engine.begin() as conn:
            cursor = conn.connection.driver_connection.cursor()
            for role, url in (("nexus_app", app), ("nexus_worker", worker)):
                if url.username != role:
                    raise ValueError(f"Expected runtime role {role}")
                cursor.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,))
                if not cursor.fetchone():
                    cursor.execute(
                        sql.SQL(
                            "CREATE ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD {}"
                        ).format(sql.Identifier(role), sql.Literal(url.password))
                    )
            cursor.close()
        migrations = Config()
        migrations.set_main_option(
            "script_location", str(Path(__file__).parent / "migrations")
        )
        migrations.attributes["engine"] = engine
        with PostgresSaver.from_conn_string(
            admin.set(drivername="postgresql").render_as_string(hide_password=False)
        ) as saver:
            saver.setup()
        command.upgrade(migrations, "head")
    finally:
        engine.dispose()


def bootstrap_vectors():
    config = settings()
    dense = {"dense": {"size": 384, "distance": "Cosine"}}
    schemas = {
        "document_chunks": (
            {"vectors": dense, "sparse_vectors": {"bm25": {"modifier": "idf"}}},
            {"owner_id": "keyword", "document_id": "keyword", "version": "integer"},
        ),
        "semantic_memories": (
            {"vectors": dense},
            {"owner_id": "keyword", "memory_id": "keyword", "version": "integer"},
        ),
    }
    with httpx.Client(
        base_url=config.qdrant_url,
        timeout=30,
        trust_env=False,
        headers={"api-key": config.qdrant_api_key.get_secret_value()},
    ) as client:
        for name, (schema, indexes) in schemas.items():
            path = "/collections/" + name
            response = client.get(path)
            if response.status_code == 404:
                client.put(path, json=schema).raise_for_status()
                response = client.get(path)
            response.raise_for_status()
            params = response.json()["result"]["config"]["params"]
            vector = params["vectors"]["dense"]
            if vector["size"] != 384 or vector["distance"] != "Cosine":
                raise RuntimeError(f"Incompatible dense schema in {name}")
            if (
                "sparse_vectors" in schema
                and params["sparse_vectors"]["bm25"].get("modifier") != "idf"
            ):
                raise RuntimeError("Incompatible BM25 schema")
            for field, kind in indexes.items():
                client.put(
                    path + "/index",
                    params={"wait": "true"},
                    json={"field_name": field, "field_schema": kind},
                ).raise_for_status()


if __name__ == "__main__":
    bootstrap_postgres()
    bootstrap_vectors()
    settings().upload_dir.mkdir(parents=True, exist_ok=True)
    print("PostgreSQL migrations, checkpoint tables and vector collections ready.")
