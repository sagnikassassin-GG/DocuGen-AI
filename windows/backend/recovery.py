"""Offline operator backup and restore using PostgreSQL binary COPY and verified originals."""

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import psycopg
from dotenv import dotenv_values
from sqlalchemy.engine import make_url

from backend.config import settings
from backend.passages import model_manifest

TABLES = (
    "users",
    "user_settings",
    "conversations",
    "documents",
    "memories",
    "chunks",
    "agent_runs",
    "messages",
    "jobs",
    "evidence",
    "tool_calls",
    "run_events",
    "source_cache",
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    "evaluations",
    "deletion_ledger",
)


def connect():
    cfg = settings()
    env = dotenv_values(os.environ["NEXUS_ENV_FILE"])
    url = make_url(cfg.database_url.get_secret_value())
    return psycopg.connect(
        host=url.host,
        port=url.port,
        dbname=url.database,
        user="nexus_admin",
        password=env["POSTGRES_PASSWORD"],
        connect_timeout=5,
    )


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def protection(db):
    return {
        "installation": str(
            db.execute("SELECT id FROM installation LIMIT 1").fetchone()[0]
        ),
        "deleted": [
            [str(o), k, str(i)]
            for o, k, i in db.execute(
                "SELECT owner_id,kind,target FROM deletion_ledger"
            )
        ],
        "privacy": [
            [str(o), m, w, c, p]
            for o, m, w, c, p in db.execute(
                "SELECT owner_id,memory_enabled,web_enabled,private_cloud_consent,provider FROM user_settings"
            )
        ],
        "memories": [
            [str(i), v]
            for i, v in db.execute(
                "SELECT id,version FROM memories WHERE deleted_at IS NULL"
            )
        ],
        "captured": datetime.now(UTC).isoformat(),
    }


def originals(db):
    for owner, key, sha in db.execute(
        "SELECT owner_id,storage_key,sha256 FROM documents WHERE deleted_at IS NULL"
    ):
        yield Path(str(UUID(str(owner)))) / str(UUID(str(key))), sha


def backup(folder):
    if folder.exists():
        raise ValueError("Choose a new backup directory")
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as temp, connect() as db:
        stage = Path(temp) / "archive"
        stage.mkdir()
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        manifest = {
            "format": 1,
            "revision": db.execute(
                "SELECT version_num FROM alembic_version"
            ).fetchone()[0],
            "models": model_manifest(),
            "policy": protection(db),
            "tables": {},
        }
        for table in TABLES:
            path = stage / (table + ".copy")
            with (
                path.open("xb") as output,
                db.cursor().copy(f"COPY {table} TO STDOUT (FORMAT BINARY)") as stream,
            ):
                for block in stream:
                    output.write(block)
            manifest["tables"][table] = digest(path)
        for rel, sha in originals(db):
            target = stage / "uploads" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(settings().upload_dir / rel, target)
            if digest(target) != sha:
                raise ValueError("An original changed during backup")
        (stage / "manifest.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )
        stage.rename(folder)


def apply_policy(db, policy):
    for owner, kind, target in policy["deleted"]:
        if kind not in ("conversations", "documents", "memories"):
            raise ValueError("Unknown deletion record")
        db.execute(
            "INSERT INTO deletion_ledger(owner_id,kind,target) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
            (owner, kind, target),
        )
        if kind == "conversations":
            for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
                db.execute(
                    f"DELETE FROM {table} WHERE thread_id=%s AND EXISTS(SELECT 1 FROM conversations WHERE owner_id=%s AND id=%s)",
                    (target, owner, target),
                )
            db.execute(
                "DELETE FROM conversations WHERE owner_id=%s AND id=%s", (owner, target)
            )
        elif kind == "documents":
            db.execute(
                "UPDATE documents SET deleted_at=coalesce(deleted_at,now()),state='deleted' WHERE owner_id=%s AND id=%s",
                (owner, target),
            )
            db.execute(
                "DELETE FROM chunks WHERE owner_id=%s AND document_id=%s",
                (owner, target),
            )
            db.execute(
                """UPDATE tool_calls SET receipt='{"error":"source_deleted"}' WHERE owner_id=%s AND receipt->>'doc'=%s""",
                (owner, target),
            )
        else:
            db.execute(
                "UPDATE memories SET deleted_at=coalesce(deleted_at,now()),label='',value='' WHERE owner_id=%s AND id=%s",
                (owner, target),
            )
    for mid, version in policy["memories"]:
        db.execute(
            "UPDATE memories SET deleted_at=now(),label='',value='' WHERE id=%s AND version<%s AND deleted_at IS NULL",
            (mid, version),
        )
    for owner, memory, web, cloud, provider in policy["privacy"]:
        db.execute(
            """UPDATE user_settings SET memory_enabled=memory_enabled AND %s, web_enabled=web_enabled AND %s,
                  private_cloud_consent=private_cloud_consent AND %s, provider=CASE WHEN provider=%s THEN provider ELSE 'builtin' END WHERE owner_id=%s""",
            (memory, web, cloud, provider, owner),
        )


def queue_indexes(db):
    db.execute(
        "UPDATE jobs SET state='queued',lease=NULL,lease_until=NULL WHERE state='running'"
    )
    for table, kind, predicate in (
        ("documents", "ingest", "state IN ('ready','pending')"),
        ("memories", "memory_index", "true"),
    ):
        db.execute(
            f"""INSERT INTO jobs(owner_id,kind,target) SELECT owner_id,%s,id FROM {table}
            WHERE deleted_at IS NULL AND {predicate} ON CONFLICT(owner_id,kind,target) DO UPDATE
            SET state='queued',attempts=0,lease=NULL,lease_until=NULL,error_code=NULL""",
            (kind,),
        )
    db.execute(
        "UPDATE documents SET state='pending' WHERE state='ready' AND deleted_at IS NULL"
    )
    db.execute("UPDATE memories SET indexed_version=0 WHERE deleted_at IS NULL")
    db.execute("""WITH cancelled AS (UPDATE agent_runs SET status='cancelled',finished_at=now(),event_seq=event_seq+1
        WHERE status IN ('queued','running') RETURNING id,owner_id,event_seq)
        INSERT INTO run_events(owner_id,run_id,seq,type,payload) SELECT owner_id,id,event_seq,'run.cancelled','{"reason":"profile_restored"}' FROM cancelled""")


def restore(folder, ledger):
    config = settings()
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    policy = json.loads(ledger.read_text(encoding="utf-8"))
    if (
        manifest["format"] != 1
        or set(manifest["tables"]) != set(TABLES)
        or manifest["models"] != model_manifest()
        or policy["installation"] != manifest["policy"]["installation"]
        or policy["captured"] < manifest["policy"]["captured"]
    ):
        raise ValueError("Backup, model lock and deletion ledger must match")
    uploads = config.upload_dir.resolve()
    if (
        not uploads.is_relative_to(
            Path(".profiles", os.environ["NEXUS_PROFILE"]).resolve()
        )
        or os.environ["NEXUS_PROFILE"] == "local"
    ):
        raise ValueError("Restore into a new named profile")
    if uploads.exists() and any(uploads.iterdir()):
        raise ValueError("Destination uploads must be empty")
    with tempfile.TemporaryDirectory(dir=uploads.parent) as temp, connect() as db:
        db.execute("LOCK TABLE users IN ACCESS EXCLUSIVE MODE")
        if (
            db.execute("SELECT EXISTS(SELECT FROM users)").fetchone()[0]
            or db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            != manifest["revision"]
        ):
            raise ValueError(
                "Restore requires an empty profile with matching migrations"
            )
        if (
            str(db.execute("SELECT id FROM installation LIMIT 1").fetchone()[0])
            == policy["installation"]
        ):
            raise ValueError("Choose a separate destination")
        for table in TABLES:
            path = folder / (table + ".copy")
            if digest(path) != manifest["tables"][table]:
                raise ValueError("Corrupt database backup: " + table)
            with (
                path.open("rb") as f,
                db.cursor().copy(f"COPY {table} FROM STDIN (FORMAT BINARY)") as stream,
            ):
                while data := f.read(1048576):
                    stream.write(data)
        apply_policy(db, policy)
        stage = Path(temp) / "uploads"
        stage.mkdir()
        for rel, sha in originals(db):
            dest = stage / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / "uploads" / rel, dest)
            if digest(dest) != sha:
                raise ValueError("Upload failed integrity check")
        queue_indexes(db)
        if uploads.exists():
            uploads.rmdir()
        stage.rename(uploads)
        try:
            db.commit()
        except Exception:
            uploads.rename(stage)
            raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["backup", "restore", "ledger"])
    parser.add_argument("path", type=Path)
    parser.add_argument("--ledger", type=Path)
    args = parser.parse_args()
    if args.action == "backup":
        backup(args.path)
    elif args.action == "ledger":
        with connect() as db, args.path.open("x", encoding="utf-8") as out:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            json.dump(protection(db), out)
    elif args.ledger:
        restore(args.path, args.ledger)
    else:
        parser.error("restore requires --ledger")
    print(f"Completed {args.action}: {args.path}")


if __name__ == "__main__":
    main()
