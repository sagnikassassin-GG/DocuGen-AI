"""Private workspace resources. The session supplies the owner of every query."""

import hashlib
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from backend.config import settings
from backend.identity import Principal, private

router = APIRouter(prefix="/api/v1", tags=["Workspace"])
User = Annotated[Principal, Depends(private, scope="function")]
Limit = Annotated[int, Query(ge=1, le=100)]
MAX_UPLOAD = 20 * 1024 * 1024
TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".csv": "text/csv",
}


class NewConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="New conversation", min_length=1, max_length=160)

    @field_validator("title")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("Enter a conversation title")
        return value.strip()


class Conversation(BaseModel):
    id: UUID
    title: str
    created_at: datetime


class Citation(BaseModel):
    id: str
    evidence_id: UUID
    claim_id: str | None = None


class Message(BaseModel):
    citations: list[Citation] = Field(default_factory=list)
    run_id: UUID | None = None
    id: UUID
    role: str
    content: str
    created_at: datetime


class Thread(Conversation):
    messages: list[Message]


class Document(BaseModel):
    id: UUID
    filename: str
    mime: str
    bytes: int
    sha256: str
    state: str
    version: int
    created_at: datetime


DOC_FIELDS = "id,filename,mime,bytes,sha256,state,version,created_at"


def absent():
    return HTTPException(404, "Resource unavailable")


@router.post("/conversations", status_code=201)
def create_conversation(body: NewConversation, user: User) -> Conversation:
    return user.conn.execute(
        text("""INSERT INTO conversations(owner_id,title) VALUES (:owner,:title)
        RETURNING id,title,created_at"""),
        {"owner": user.owner, "title": body.title},
    ).one()


@router.get("/conversations")
def conversations(
    user: User, cursor: UUID | None = None, limit: Limit = 50
) -> list[Conversation]:
    return user.conn.execute(
        text("""SELECT id,title,created_at FROM conversations WHERE owner_id=:owner
        AND (CAST(:cursor AS uuid) IS NULL OR id > :cursor) ORDER BY id LIMIT :limit"""),
        {"owner": user.owner, "cursor": cursor, "limit": limit},
    ).all()


@router.get("/conversations/{conversation_id}")
def conversation(
    conversation_id: UUID, user: User, cursor: UUID | None = None, limit: Limit = 50
) -> Thread:
    params = {
        "owner": user.owner,
        "id": conversation_id,
        "cursor": cursor,
        "limit": limit,
    }
    row = (
        user.conn.execute(
            text(
                "SELECT id,title,created_at FROM conversations WHERE owner_id=:owner AND id=:id"
            ),
            params,
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise absent()
    messages = (
        user.conn.execute(
            text("""SELECT m.id,m.run_id,m.role,m.content,m.created_at,
        coalesce(r.result->'citations','[]'::jsonb) AS citations FROM messages m LEFT JOIN agent_runs r
        ON m.role='assistant' AND (r.owner_id,r.id)=(m.owner_id,m.run_id)
        WHERE m.owner_id=:owner AND m.conversation_id=:id AND
        (CAST(:cursor AS uuid) IS NULL OR (m.created_at,m.id) > (SELECT created_at,id FROM messages
        WHERE owner_id=:owner AND conversation_id=:id AND id=:cursor))
        ORDER BY m.created_at,m.id LIMIT :limit"""),
            params,
        )
        .mappings()
        .all()
    )
    return Thread(**row, messages=messages)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: UUID, user: User):
    p = {"id": conversation_id, "owner": user.owner, "thread": str(conversation_id)}
    if not user.conn.scalar(
        text("SELECT id FROM conversations WHERE id=:id AND owner_id=:owner"), p
    ):
        raise absent()
    user.conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:thread,1))"), p
    )
    user.conn.execute(
        text(
            "SELECT id FROM conversations WHERE id=:id AND owner_id=:owner FOR UPDATE"
        ),
        p,
    )
    for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
        user.conn.execute(text(f"DELETE FROM {table} WHERE thread_id=:thread"), p)
    if not user.conn.execute(
        text("DELETE FROM conversations WHERE owner_id=:owner AND id=:id"),
        {"owner": user.owner, "id": conversation_id},
    ).rowcount:
        raise absent()


@router.get("/documents")
def documents(
    user: User, cursor: UUID | None = None, limit: Limit = 50
) -> list[Document]:
    return user.conn.execute(
        text(f"""SELECT {DOC_FIELDS} FROM documents WHERE owner_id=:owner
        AND deleted_at IS NULL AND (CAST(:cursor AS uuid) IS NULL OR id > :cursor) ORDER BY id LIMIT :limit"""),
        {"owner": user.owner, "cursor": cursor, "limit": limit},
    ).all()


@router.get("/documents/{document_id}")
def document(document_id: UUID, user: User) -> Document:
    row = user.conn.execute(
        text(f"""SELECT {DOC_FIELDS} FROM documents WHERE owner_id=:owner
        AND id=:id AND deleted_at IS NULL"""),
        {"owner": user.owner, "id": document_id},
    ).one_or_none()
    if row is None:
        raise absent()
    return row


def validate_file(path, suffix):
    if suffix == ".docx":
        try:
            with zipfile.ZipFile(path) as archive:
                entries = archive.infolist()
                if (
                    len(entries) > 2000
                    or sum(x.file_size for x in entries) > 64 * 1024 * 1024
                ):
                    raise HTTPException(413, "Expanded document exceeds the limit")
                if not {"[Content_Types].xml", "word/document.xml"} <= set(
                    archive.namelist()
                ):
                    raise HTTPException(415, "Expected a Word document")
        except zipfile.BadZipFile:
            raise HTTPException(415, "Invalid Word document") from None
    elif suffix == ".pdf":
        with path.open("rb") as stream:
            if not stream.read(5) == b"%PDF-":
                raise HTTPException(415, "Expected a PDF document")
    else:
        try:
            with path.open(encoding="utf-8-sig") as stream:
                while chunk := stream.read(65536):
                    if "\0" in chunk:
                        raise HTTPException(415, "Expected a text document")
        except UnicodeError:
            raise HTTPException(415, "Expected UTF-8 text") from None


@router.post("/documents", status_code=202)
def store_document(user: User, file: Annotated[UploadFile, File()]) -> Document:
    name = Path((file.filename or "").replace(chr(92), "/")).name
    suffix = Path(name).suffix.lower()
    if len(name) > 255 or suffix not in TYPES or any(ord(c) < 32 for c in name):
        raise HTTPException(415, "Choose a PDF, DOCX, TXT or CSV file")
    key = uuid4()
    directory = settings().upload_dir / str(user.owner)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / str(key)
    total = 0
    digest = hashlib.sha256()
    try:
        with path.open("xb") as target:
            while chunk := file.file.read(65536):
                total += len(chunk)
                if total > MAX_UPLOAD:
                    raise HTTPException(413, "File exceeds 20 MiB")
                digest.update(chunk)
                target.write(chunk)
        if not total:
            raise HTTPException(422, "File is empty")
        validate_file(path, suffix)
        row = user.conn.execute(
            text(f"""INSERT INTO documents(owner_id,filename,mime,bytes,sha256,storage_key)
            VALUES (:owner,:name,:mime,:size,:sha,:key) RETURNING {DOC_FIELDS}"""),
            {
                "owner": user.owner,
                "name": name,
                "mime": TYPES[suffix],
                "size": total,
                "sha": digest.hexdigest(),
                "key": key,
            },
        ).one()
        user.conn.execute(
            text("INSERT INTO jobs(owner_id,kind,target) VALUES (:owner,'ingest',:id)"),
            {"owner": user.owner, "id": row.id},
        )
        user.conn.commit()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return row
