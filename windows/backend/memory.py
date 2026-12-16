"""Explicitly approved, owner-scoped memories. SQL controls publication and recall."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from backend import vectors
from backend.workspace import User, absent

router = APIRouter(prefix="/api/v1", tags=["Memory"])
FIELDS = (
    "id,kind,label,value,version,approved_at,updated_at,conversation_id,indexed_version"
)
PATH = "/collections/semantic_memories/points"


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    approved: Literal[True]
    value: str = Field(min_length=1, max_length=1500)


class Create(Approval):
    label: str = Field(min_length=1, max_length=120)
    kind: Literal["semantic", "episodic", "procedural"]
    conversation_id: UUID | None = None


class Edit(Approval):
    version: int = Field(ge=1)


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    web_enabled: bool | None = None
    memory_enabled: bool | None = None
    provider: Literal["builtin", "ollama", "openai"] | None = None
    private_cloud_consent: bool | None = None


def ensure(conn, owner):
    conn.execute(
        text("INSERT INTO user_settings(owner_id) VALUES(:o) ON CONFLICT DO NOTHING"),
        {"o": owner},
    )


def prefs(conn, owner, lock=False):
    return (
        conn.execute(
            text(
                "SELECT memory_enabled,web_enabled,provider,private_cloud_consent FROM user_settings WHERE owner_id=:o"
                + (" FOR SHARE" if lock else "")
            ),
            {"o": owner},
        )
        .mappings()
        .one()
    )


@router.get("/settings")
def settings_get(user: User):
    ensure(user.conn, user.owner)
    return dict(prefs(user.conn, user.owner))


@router.patch("/settings")
def settings_update(body: Preferences, user: User):
    ensure(user.conn, user.owner)
    values = body.model_dump(exclude_none=True)
    if values:
        fields = ", ".join(f"{k}=:{k}" for k in values)
        user.conn.execute(
            text(f"UPDATE user_settings SET {fields} WHERE owner_id=:o"),
            values | {"o": user.owner},
        )
    return dict(prefs(user.conn, user.owner))


def schedule(conn, owner, mid):
    conn.execute(
        text("""INSERT INTO jobs(owner_id,kind,target) VALUES(:o,'memory_index',:id)
    ON CONFLICT(owner_id,kind,target) DO UPDATE SET state='queued',lease=NULL,lease_until=NULL,attempts=0,error_code=NULL"""),
        {"o": owner, "id": mid},
    )


@router.post("/memories", status_code=201)
def create(body: Create, user: User):
    ensure(user.conn, user.owner)
    p = body.model_dump() | {"o": user.owner}
    if body.conversation_id and not user.conn.scalar(
        text(
            "SELECT id FROM conversations WHERE owner_id=:o AND id=:conversation_id FOR SHARE"
        ),
        p,
    ):
        raise absent()
    if body.kind == "episodic" and not body.conversation_id:
        raise HTTPException(422, "Choose the source conversation")
    row = (
        user.conn.execute(
            text(f"""INSERT INTO memories(owner_id,kind,label,value,conversation_id)
        VALUES(:o,:kind,:label,:value,:conversation_id) ON CONFLICT DO NOTHING RETURNING {FIELDS}"""),
            p,
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(409, "A memory already uses this label")
    schedule(user.conn, user.owner, row["id"])
    return dict(row)


@router.get("/memories")
def list_memories(user: User):
    return [
        dict(r)
        for r in user.conn.execute(
            text(
                f"SELECT {FIELDS} FROM memories WHERE owner_id=:o AND deleted_at IS NULL ORDER BY updated_at DESC"
            ),
            {"o": user.owner},
        ).mappings()
    ]


def modify(user, mid, version, value=None):
    p = {"id": mid, "o": user.owner, "v": version, "value": value}
    current = user.conn.scalar(
        text(
            "SELECT version FROM memories WHERE id=:id AND owner_id=:o AND deleted_at IS NULL FOR UPDATE"
        ),
        p,
    )
    if current is None:
        raise absent()
    if current != version:
        raise HTTPException(409, "Memory changed. Refresh before editing.")
    changes = (
        "value=:value" if value is not None else "value='',label='',deleted_at=now()"
    )
    row = (
        user.conn.execute(
            text(
                f"UPDATE memories SET {changes},version=version+1,updated_at=now() WHERE id=:id AND owner_id=:o RETURNING {FIELDS}"
            ),
            p,
        )
        .mappings()
        .one()
    )
    schedule(user.conn, user.owner, mid)
    return dict(row)


@router.patch("/memories/{mid}")
def edit(mid: UUID, body: Edit, user: User):
    return modify(user, mid, body.version, body.value)


@router.delete("/memories/{mid}", status_code=204)
def forget(mid: UUID, user: User, version: int = Query(ge=1)):
    modify(user, mid, version)


def index(conn, job):
    row = (
        conn.execute(
            text(
                "SELECT * FROM memories WHERE owner_id=:owner_id AND id=:target FOR UPDATE"
            ),
            job,
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        return
    mid = str(row["id"])
    if row["deleted_at"]:
        vectors.request("POST", PATH + "/delete?wait=true", {"points": [mid]})
    else:
        dense, _ = vectors.encoders()
        vec = next(dense.passage_embed([row["label"] + " " + row["value"]]))
        vectors.request(
            "PUT",
            PATH + "?wait=true",
            {
                "points": [
                    {
                        "id": mid,
                        "vector": {"dense": vec.tolist()},
                        "payload": {
                            "owner_id": str(row["owner_id"]),
                            "memory_id": mid,
                            "version": row["version"],
                        },
                    }
                ]
            },
        )
    conn.execute(
        text(
            "UPDATE memories SET indexed_version=version WHERE owner_id=:owner_id AND id=:target"
        ),
        job,
    )


def recall(conn, owner, question):
    if not prefs(conn, owner)["memory_enabled"]:
        return {"error": "memory_disabled"}
    dense, _ = vectors.encoders()
    hits = vectors.request(
        "POST",
        PATH + "/query",
        {
            "using": "dense",
            "query": next(dense.query_embed(question)).tolist(),
            "limit": 5,
            "score_threshold": 0.48,
            "filter": {"must": [vectors.match("owner_id", str(owner))]},
            "with_payload": True,
        },
    )["points"]
    for hit in hits:
        source = {
            "kind": "memory",
            "memory_id": hit["id"],
            "version": hit["payload"]["version"],
        }
        if resolve(conn, owner, source):
            return source
    return {"error": "no_approved_memory"}


def resolve(conn, owner, source):
    return (
        conn.execute(
            text("""SELECT m.id,m.label,m.value,m.version,m.kind,m.approved_at
        FROM memories m JOIN user_settings s USING(owner_id) WHERE m.owner_id=:o AND m.id=:memory_id
        AND m.version=:version AND m.deleted_at IS NULL AND s.memory_enabled FOR SHARE OF m,s"""),
            {"o": owner, **source},
        )
        .mappings()
        .one_or_none()
    )
