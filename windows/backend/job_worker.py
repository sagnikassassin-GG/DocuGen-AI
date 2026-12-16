"""Durable work claims with a per-claim fencing token and atomic SQL publication."""

import hashlib
import json
import logging
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend import memory, vectors
from backend.config import settings
from backend.db import engine
from backend.identity import scope
from backend.passages import DocumentIssue
from backend.research_runtime import answer
from backend.run_events import emit

log = logging.getLogger(__name__)


@contextmanager
def owned(owner):
    with engine(worker=True).begin() as conn:
        scope(conn, owner)
        yield conn


def heartbeat(job=None):
    with engine(worker=True).begin() as conn:
        conn.execute(
            text("""INSERT INTO worker_heartbeat(name,seen_at) VALUES ('main',now())
              ON CONFLICT(name) DO UPDATE SET seen_at=excluded.seen_at""")
        )
        if job:
            scope(conn, job["owner_id"])
            conn.execute(
                text("""UPDATE jobs SET lease_until=now()+interval '120 seconds'
                WHERE id=:id AND lease=:lease AND state='running'"""),
                job,
            )


def fence(conn, job):
    if not conn.scalar(
        text("""SELECT 1 FROM jobs WHERE id=:id AND lease=:lease
            AND state='running' AND lease_until>now() FOR UPDATE"""),
        job,
    ):
        raise RuntimeError("claim_expired")


def ingest(conn, job):
    doc = (
        conn.execute(
            text("""SELECT id,owner_id,storage_key,filename,sha256,version FROM documents
        WHERE id=:target AND owner_id=:owner_id AND deleted_at IS NULL"""),
            job,
        )
        .mappings()
        .one_or_none()
    )
    if not doc:
        return
    parent = settings().upload_dir / str(doc["owner_id"])
    source = parent / str(doc["storage_key"])
    with source.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != doc["sha256"]:
            raise DocumentIssue("original_changed")
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        target = Path(tmp) / "chunks.json"
        parsed = subprocess.run(
            [
                sys.executable,
                "-m",
                "backend.passages",
                str(source),
                Path(doc["filename"]).suffix.lower(),
                str(doc["owner_id"]),
                str(doc["id"]),
                str(doc["version"]),
                str(target),
            ],
            check=False,
            capture_output=True,
            timeout=45,
        )
        if parsed.returncode:
            known = {
                "encrypted_pdf",
                "page_limit",
                "invalid_csv_header",
                "invalid_csv_rows",
                "extracted_text_limit",
                "chunk_limit",
                "ocr_needed",
                "empty_document",
            }
            reason = parsed.stdout.decode(errors="replace").strip()
            raise DocumentIssue(reason if reason in known else "parse_failed")
        chunks = json.loads(target.read_text(encoding="utf-8"))
    vectors.publish(chunks, doc["owner_id"], doc["id"], doc["version"])
    fence(conn, job)
    if not conn.scalar(
        text("""SELECT 1 FROM documents WHERE id=:target AND owner_id=:owner_id
                               AND deleted_at IS NULL FOR UPDATE"""),
        job,
    ):
        return
    conn.execute(
        text("""INSERT INTO chunks(id,owner_id,document_id,version,ordinal,locator,text_hash,body)
        VALUES (:id,:owner,:doc,:version,:ordinal,CAST(:locator AS jsonb),:text_hash,:body)
        ON CONFLICT(id) DO NOTHING"""),
        [
            {
                **c,
                "owner": doc["owner_id"],
                "doc": doc["id"],
                "version": doc["version"],
                "locator": json.dumps(c["locator"]),
            }
            for c in chunks
        ],
    )
    count = conn.scalar(
        text("""SELECT count(*) FROM chunks WHERE owner_id=:owner_id AND document_id=:target
                   AND version=:version"""),
        {**job, "version": doc["version"]},
    )
    if count != len(chunks):
        raise RuntimeError("sql_count_mismatch")
    conn.execute(
        text(
            "UPDATE documents SET state='ready' WHERE owner_id=:owner_id AND id=:target"
        ),
        job,
    )


def purge(conn, job):
    key = conn.scalar(
        text("""SELECT storage_key FROM documents WHERE owner_id=:owner_id AND id=:target
                         AND deleted_at IS NOT NULL"""),
        job,
    )
    if key:
        conn.execute(
            text("""UPDATE tool_calls SET receipt=jsonb_build_object('error','source_deleted')
            WHERE owner_id=:owner_id AND receipt->>'doc'=CAST(:target AS text)"""),
            job,
        )
        vectors.purge(job["owner_id"], job["target"])
        (settings().upload_dir / str(job["owner_id"]) / str(key)).unlink(
            missing_ok=True
        )
        conn.execute(
            text("DELETE FROM chunks WHERE owner_id=:owner_id AND document_id=:target"),
            job,
        )


def process_one():
    with engine(worker=True).begin() as conn:
        job = (
            conn.execute(text("SELECT * FROM public.claim_nexus_job()"))
            .mappings()
            .one_or_none()
        )
    if not job:
        return False
    done = threading.Event()

    def renew():
        while not done.wait(4):
            try:
                heartbeat(job)
            except SQLAlchemyError:
                log.warning("Heartbeat unavailable for active job")

    ticker = threading.Thread(target=renew, daemon=True)
    ticker.start()
    try:
        with owned(job["owner_id"]) as conn:
            # Serialize vector writes and purge for the same immutable document.
            conn.execute(
                text(
                    "SELECT pg_advisory_xact_lock(hashtextextended(CAST(:target AS text),0))"
                ),
                job,
            )
            if job["attempts"] > 3:
                raise DocumentIssue("attempt_limit")
            {
                "ingest": ingest,
                "answer": answer,
                "purge": purge,
                "memory_index": memory.index,
            }[job["kind"]](conn, job)
            fence(conn, job)
            conn.execute(
                text(
                    "UPDATE jobs SET state='done',error_code=NULL,lease_until=NULL WHERE id=:id"
                ),
                job,
            )
    except Exception as exc:  # noqa: BLE001 -- isolate each leased job and persist its terminal status
        code = str(exc) if isinstance(exc, DocumentIssue) else "processing_failed"
        log.warning(
            "Job %s %s ended with %s (%s)",
            job["id"],
            job["kind"],
            code,
            type(exc).__name__,
        )
        with owned(job["owner_id"]) as conn:
            if conn.scalar(
                text(
                    "SELECT id FROM jobs WHERE id=:id AND lease=:lease AND state='running' FOR UPDATE"
                ),
                job,
            ):
                terminal = isinstance(exc, DocumentIssue) or job["attempts"] >= 3
                params = {
                    **job,
                    "state": "failed" if terminal else "queued",
                    "code": code,
                }
                conn.execute(
                    text(
                        "UPDATE jobs SET state=:state,error_code=:code,lease_until=NULL WHERE id=:id"
                    ),
                    params,
                )
                if terminal and job["kind"] == "ingest":
                    conn.execute(
                        text("""UPDATE documents SET state=:code WHERE owner_id=:owner_id AND id=:target
                                           AND deleted_at IS NULL"""),
                        params,
                    )
                if terminal and job["kind"] == "answer":
                    failure = conn.execute(
                        text("""UPDATE agent_runs SET status='failed',finished_at=now(),
                        result=jsonb_build_object('error',CAST(:code AS text)) WHERE id=:target AND owner_id=:owner_id AND finished_at IS NULL"""),
                        params,
                    )
                    if failure.rowcount:
                        emit(
                            conn,
                            job["owner_id"],
                            job["target"],
                            "run.failed",
                            {"code": code},
                        )
    finally:
        done.set()
        ticker.join(timeout=5)
    return True
