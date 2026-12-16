"""Owner-scoped document jobs, questions and source previews."""

import hashlib
import json
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException
from pydantic import Field, field_validator, model_validator
from sqlalchemy import text

from backend import memory, providers
from backend.research_inputs import ResearchInputs
from backend.run_events import emit
from backend.workspace import User, absent

router = APIRouter(prefix="/api/v1", tags=["Document answers"])


class Question(ResearchInputs):
    text: str = Field(min_length=1, max_length=1500)
    document_ids: list[UUID] = Field(default_factory=list, max_length=12)

    @field_validator("text")
    @classmethod
    def clean(cls, value):
        if not value.strip():
            raise ValueError("Enter a question")
        return value.strip()

    @field_validator("document_ids")
    @classmethod
    def unique(cls, values):
        return sorted(set(values))

    @model_validator(mode="after")
    def validate_sources(self):
        if self.csv and self.csv.document_id not in self.document_ids:
            raise ValueError("Select the CSV document used by the calculation")
        if not (
            self.document_ids
            or self.weather
            or self.public_query
            or self.recall_memory
            or self.search_library
        ):
            raise ValueError("Select a source for the question")
        return self


@router.post("/conversations/{conversation_id}/runs", status_code=202)
def ask(
    conversation_id: UUID,
    body: Question,
    user: User,
    idempotency_key: str = Header(min_length=1, max_length=128),
):
    memory.ensure(user.conn, user.owner)
    policy = memory.prefs(user.conn, user.owner)
    options = body.model_dump(
        mode="json", exclude={"text", "document_ids"}, exclude_defaults=True
    )
    canonical = json.dumps(
        {
            "text": body.text,
            "document_ids": [str(i) for i in body.document_ids],
            **options,
        },
        separators=(",", ":"),
        ensure_ascii=False,
    )
    params = {
        "options": json.dumps(options | {"submission_policy": dict(policy)}),
        "limit": 12 if body.mode == "research" else 6,
        "owner": user.owner,
        "thread": conversation_id,
        "key": idempotency_key,
        "ids": body.document_ids,
        "question": body.text,
        "model": providers.identifier(policy["provider"])
        if body.search_library
        or any(not body.csv or i != body.csv.document_id for i in body.document_ids)
        else "typed-tools",
        "hash": hashlib.sha256(canonical.encode()).hexdigest(),
    }
    if not user.conn.scalar(
        text(
            "SELECT id FROM conversations WHERE owner_id=:owner AND id=:thread FOR UPDATE"
        ),
        params,
    ):
        raise absent()
    previous = user.conn.execute(
        text("""SELECT id,status,request_hash FROM agent_runs
        WHERE owner_id=:owner AND conversation_id=:thread AND client_key=:key"""),
        params,
    ).one_or_none()
    if previous:
        if previous.request_hash != params["hash"]:
            raise HTTPException(409, "This key was already used for another question")
        return {"run_id": previous.id, "status": previous.status}
    states = (
        user.conn.execute(
            text("""SELECT state FROM documents WHERE owner_id=:owner AND id=ANY(:ids)
                                    AND deleted_at IS NULL FOR SHARE"""),
            params,
        )
        .scalars()
        .all()
    )
    if len(states) != len(body.document_ids):
        raise absent()
    if any(s != "ready" for s in states):
        raise HTTPException(409, "Wait for the selected documents to finish indexing")
    if user.conn.scalar(
        text("""SELECT 1 FROM agent_runs WHERE conversation_id=:thread AND owner_id=:owner
        AND status IN ('queued','running')"""),
        params,
    ):
        raise HTTPException(409, "A question is already running in this conversation")
    if body.search_library:
        if body.document_ids:
            raise HTTPException(422, "Select the library or individual files")
        params["ids"] = list(
            user.conn.execute(
                text("""SELECT id FROM documents WHERE owner_id=:owner AND state='ready'
                AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 12"""),
                params,
            ).scalars()
        )
    rid = user.conn.scalar(
        text("""INSERT INTO agent_runs(owner_id,conversation_id,client_key,request_hash,
        question,document_ids,model,options,call_limit) VALUES (:owner,:thread,:key,:hash,:question,:ids,:model,CAST(:options AS jsonb),:limit) RETURNING id"""),
        params,
    )
    params["run"] = rid
    user.conn.execute(
        text("""INSERT INTO messages(owner_id,conversation_id,run_id,role,content)
        VALUES (:owner,:thread,:run,'user',:question)"""),
        params,
    )
    user.conn.execute(
        text("INSERT INTO jobs(owner_id,kind,target) VALUES (:owner,'answer',:run)"),
        params,
    )
    emit(user.conn, user.owner, rid, "run.queued")
    return {"run_id": rid, "status": "queued"}


@router.get("/runs/{run_id}")
def run(run_id: UUID, user: User):
    row = (
        user.conn.execute(
            text(
                """SELECT id,status,result,model,calls,call_limit,deadline,event_seq FROM agent_runs WHERE id=:id AND owner_id=:owner"""
            ),
            {"id": run_id, "owner": user.owner},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise absent()
    return dict(row)


@router.get("/evidence/{evidence_id}")
def evidence(evidence_id: UUID, user: User):
    row = (
        user.conn.execute(
            text("""SELECT e.id,e.excerpt,e.retrieved_at,e.run_id,e.source,c.locator,c.body AS passage,
        c.version,c.text_hash,d.id AS document_id,d.filename AS title,d.sha256 AS source_hash
        FROM evidence e LEFT JOIN chunks c ON (c.owner_id,c.id)=(e.owner_id,e.chunk_id)
        LEFT JOIN documents d ON (d.owner_id,d.id,d.version)=(c.owner_id,c.document_id,c.version)
        WHERE e.id=:id AND e.owner_id=:owner AND
        ((e.chunk_id IS NULL AND e.source IS NOT NULL) OR
         (d.id IS NOT NULL AND d.state='ready' AND d.deleted_at IS NULL))"""),
            {"id": evidence_id, "owner": user.owner},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise absent()
    item = dict(row)
    source = item.pop("source") or {"kind": "document"}
    if source.get("kind") == "memory":
        current = memory.resolve(user.conn, user.owner, source)
        if not current:
            raise absent()
        return (
            item
            | source
            | {
                "title": current["label"],
                "excerpt": current["value"],
                "passage": current["value"],
                "locator": {"version": current["version"]},
                "approved_at": current["approved_at"],
            }
        )
    return item | source


@router.post("/documents/{document_id}/reindex", status_code=202)
def reindex(document_id: UUID, user: User):
    params = {"id": document_id, "owner": user.owner}
    state = user.conn.scalar(
        text("""SELECT state FROM documents WHERE id=:id AND owner_id=:owner
                              AND deleted_at IS NULL FOR UPDATE"""),
        params,
    )
    if state is None:
        raise absent()
    if state != "pending":
        user.conn.execute(
            text(
                "UPDATE documents SET state='pending' WHERE id=:id AND owner_id=:owner"
            ),
            params,
        )
        user.conn.execute(
            text("""INSERT INTO jobs(owner_id,kind,target) VALUES (:owner,'ingest',:id)
            ON CONFLICT(owner_id,kind,target) DO UPDATE SET state='queued',attempts=0,
            lease=NULL,lease_until=NULL,error_code=NULL"""),
            params,
        )
    return {"document_id": document_id, "state": "pending"}


@router.delete("/documents/{document_id}", status_code=204)
def remove_document(document_id: UUID, user: User):
    params = {"id": document_id, "owner": user.owner}
    if not user.conn.execute(
        text("""UPDATE documents SET deleted_at=now(),state='deleted'
        WHERE id=:id AND owner_id=:owner AND deleted_at IS NULL"""),
        params,
    ).rowcount:
        raise absent()
    user.conn.execute(
        text("INSERT INTO jobs(owner_id,kind,target) VALUES (:owner,'purge',:id)"),
        params,
    )
