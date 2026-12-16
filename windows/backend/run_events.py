import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from backend.db import engine
from backend.identity import claims, scope
from backend.workspace import User, absent

router = APIRouter(prefix="/api/v1/runs", tags=["Run activity"])
TERMINAL = {"completed", "failed", "cancelled"}


def emit(conn, owner, run, kind, payload=None):
    params = {
        "owner": owner,
        "run": run,
        "kind": kind,
        "data": json.dumps(payload or {}),
    }
    seq = conn.scalar(
        text("""UPDATE agent_runs SET event_seq=event_seq+1 WHERE id=:run AND owner_id=:owner
                       RETURNING event_seq"""),
        params,
    )
    if seq is None:
        return
    conn.execute(
        text("""INSERT INTO run_events(owner_id,run_id,seq,type,payload)
        VALUES(:owner,:run,:seq,:kind,CAST(:data AS jsonb))"""),
        params | {"seq": seq},
    )


@router.post("/{run_id}/cancel")
def cancel(run_id: UUID, user: User):
    params = {"run": run_id, "owner": user.owner}
    status = user.conn.scalar(
        text(
            "SELECT status FROM agent_runs WHERE id=:run AND owner_id=:owner FOR UPDATE"
        ),
        params,
    )
    if status is None:
        raise absent()
    if status not in TERMINAL:
        user.conn.execute(
            text("""UPDATE agent_runs SET status='cancelled',finished_at=clock_timestamp()
            WHERE id=:run AND owner_id=:owner"""),
            params,
        )
        emit(user.conn, user.owner, run_id, "run.cancelled")
        status = "cancelled"
    return {"run_id": run_id, "status": status}


def poll(token, run_id, cursor):
    owner, sid = claims(token)
    params = {"owner": owner, "sid": sid, "run": run_id, "cursor": cursor}
    with engine().begin() as conn:
        scope(conn, owner)
        if not conn.scalar(
            text("""SELECT 1 FROM sessions WHERE id=:sid AND owner_id=:owner
            AND revoked_at IS NULL AND expires_at>now() FOR SHARE"""),
            params,
        ):
            raise HTTPException(401, "Session expired")
        snap = conn.execute(
            text(
                "SELECT status,event_seq FROM agent_runs WHERE id=:run AND owner_id=:owner"
            ),
            params,
        ).one_or_none()
        if not snap:
            raise absent()
        events = (
            conn.execute(
                text("""SELECT seq,type,payload,created_at FROM run_events WHERE owner_id=:owner
            AND run_id=:run AND seq>:cursor ORDER BY seq LIMIT 64"""),
                params,
            )
            .mappings()
            .all()
        )
        return snap, events


@router.get("/{run_id}/events")
def events(
    run_id: UUID,
    request: Request,
    user: User,
    last_event_id: int = Header(default=0, ge=0),
):
    snap = user.conn.execute(
        text("SELECT event_seq FROM agent_runs WHERE id=:run AND owner_id=:owner"),
        {"run": run_id, "owner": user.owner},
    ).one_or_none()
    if not snap:
        raise absent()
    if last_event_id > snap.event_seq:
        raise HTTPException(410, "Cursor unavailable. Fetch the run snapshot.")
    token = request.headers["authorization"].split()[1]

    async def stream():
        cursor = last_event_id
        idle = 0
        while not await request.is_disconnected():
            try:
                snapshot, rows = await run_in_threadpool(poll, token, run_id, cursor)
            except HTTPException:
                return
            for row in rows:
                cursor = row["seq"]
                data = json.dumps(
                    {
                        "type": row["type"],
                        "time": row["created_at"].isoformat(),
                        **row["payload"],
                    }
                )
                yield f"id: {cursor}\nevent: {row['type']}\ndata: {data}\n\n"
            if snapshot.status in TERMINAL and cursor >= snapshot.event_seq:
                return
            if not rows:
                idle += 1
                if idle % 25 == 0:
                    yield ": heartbeat\n\n"
                await asyncio.sleep(0.35)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
