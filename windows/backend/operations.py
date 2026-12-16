"""Authenticated document previews, run history and offline fixture checks."""

import hashlib
import json
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text

from backend.workspace import User, absent

router = APIRouter(prefix="/api/v1")
PACK = Path(__file__).resolve().parents[1] / "benchmark"


@router.get("/documents/{doc}/preview")
def preview(doc: UUID, user: User, offset: int = Query(default=0, ge=0)):
    row = (
        user.conn.execute(
            text("""SELECT d.filename,c.body,c.locator,c.ordinal FROM documents d JOIN chunks c
        ON (c.owner_id,c.document_id,c.version)=(d.owner_id,d.id,d.version) WHERE d.owner_id=:o AND d.id=:id
        AND d.deleted_at IS NULL AND d.state='ready' ORDER BY c.ordinal LIMIT 2 OFFSET :offset"""),
            {"id": doc, "o": user.owner, "offset": offset},
        )
        .mappings()
        .all()
    )
    if not row:
        raise absent()
    return dict(row[0]) | {"more": len(row) > 1}


@router.get("/activity")
def activity(user: User):
    return [
        dict(row)
        for row in user.conn.execute(
            text("""SELECT r.id,r.status,r.created_at,r.finished_at,
      r.calls,r.call_limit,c.title FROM agent_runs r JOIN conversations c ON (c.owner_id,c.id)=(r.owner_id,r.conversation_id)
      WHERE r.owner_id=:o ORDER BY r.created_at DESC,r.id LIMIT 100"""),
            {"o": user.owner},
        ).mappings()
    ]


@router.get("/activity/{rid}")
def trace(rid: UUID, user: User):
    p = {"o": user.owner, "r": rid}
    if not user.conn.scalar(
        text("SELECT id FROM agent_runs WHERE owner_id=:o AND id=:r"), p
    ):
        raise absent()
    rows = user.conn.execute(
        text("""SELECT seq,type,created_at,payload-'text' AS details FROM run_events
        WHERE owner_id=:o AND run_id=:r ORDER BY seq"""),
        p,
    ).mappings()
    return [dict(row) for row in rows]


class FixtureCheck(BaseModel):
    suite: Literal["bundled-200"] = "bundled-200"
    split: Literal["dev", "holdout", "all"] = "dev"
    configuration: Literal["fixture-integrity"] = "fixture-integrity"


@router.post("/evaluations", status_code=201)
def evaluate(body: FixtureCheck, user: User):
    manifest = json.loads((PACK / "manifest.json").read_text(encoding="utf-8"))
    raw = (PACK / "cases.jsonl").read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest["cases_sha256"]:
        raise HTTPException(409, "Case manifest checksum mismatch")
    cases = [json.loads(s) for s in raw.splitlines()]
    cache = {}
    results = []
    for case in cases:
        if body.split != "all" and case["split"] != body.split:
            continue
        paths = [*case["uploads"]]
        if case.get("replay"):
            paths.append(case["replay"])
        errors = []
        for name in paths:
            if name not in cache:
                path = (PACK / name).resolve()
                cache[name] = (
                    path.is_relative_to(PACK / "fixtures")
                    and path.is_file()
                    and hashlib.sha256(path.read_bytes()).hexdigest()
                    == manifest["assets"].get(name)
                )
            if not cache[name]:
                errors.append(name)
        results.append(
            {
                "id": case["id"],
                "outcome": "failed" if errors else "passed" if paths else "skipped",
                "files": paths,
                "errors": errors,
            }
        )
    failed = sum(r["outcome"] == "failed" for r in results)
    skipped = sum(r["outcome"] == "skipped" for r in results)
    report = {
        "suite": body.suite,
        "total": len(results),
        "failed": failed,
        "passed": len(results) - failed - skipped,
        "skipped": skipped,
        "cases": results,
    }
    row = user.conn.execute(
        text("""INSERT INTO evaluations(owner_id,split,configuration,report)
      VALUES(:o,:s,:c,CAST(:r AS jsonb)) RETURNING id"""),
        {
            "o": user.owner,
            "s": body.split,
            "c": body.configuration,
            "r": json.dumps(report),
        },
    ).scalar_one()
    return {"id": row, **report}


@router.get("/evaluations")
def evaluations(user: User):
    return [
        dict(r)
        for r in user.conn.execute(
            text("""SELECT id,split,configuration,created_at,report-'cases' AS summary FROM evaluations
        WHERE owner_id=:o ORDER BY created_at DESC LIMIT 100"""),
            {"o": user.owner},
        ).mappings()
    ]


@router.get("/evaluations/{eid}")
def evaluation(eid: UUID, user: User):
    row = user.conn.execute(
        text("SELECT report FROM evaluations WHERE owner_id=:o AND id=:id"),
        {"o": user.owner, "id": eid},
    ).scalar_one_or_none()
    if row is None:
        raise absent()
    return row


@router.get("/evaluations/replay/{split}/{configuration}")
def replay_report(
    split: Literal["dev", "holdout"],
    configuration: Literal["V2", "V3", "V4", "V5", "V6"],
    user: User,
    run: Literal["release", "followup", "context"] = "release",
):
    """Read only the synthetic, bundled release measurements, never user-selected files."""
    folder = PACK.parent / "docs" / "evidence" / f"replay-{run}"
    path = folder / f"{split}-{configuration}.json"
    if not path.is_file():
        raise HTTPException(404, "This replay report has not been generated")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    return {
        "split": split,
        "configuration": configuration,
        "model": manifest["model"],
        "recorded": manifest["started_utc"],
        "revision": manifest["revision"][:7],
        "metrics": json.loads(path.read_text(encoding="utf-8")),
    }
