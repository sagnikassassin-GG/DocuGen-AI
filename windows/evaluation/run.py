"""Run the fixed inputs against real application handlers, storage, worker and reader."""

import argparse
import csv
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from backend import job_worker, live_sources, providers, vectors
from backend.api import app
from backend.config import settings
from backend.db import engine
from backend.identity import claims, scope
from backend.passages import model_manifest
from backend.reader import extract, model_id, reader_usage, separate_passages

PACK = Path("benchmark")


def verify():
    m = json.loads((PACK / "manifest.json").read_text())
    for name, sha in {**m["assets"], "cases.jsonl": m["cases_sha256"]}.items():
        path = PACK / name
        if (
            not path.resolve().is_relative_to(PACK.resolve())
            or hashlib.sha256(path.read_bytes()).hexdigest() != sha
        ):
            raise ValueError("Fixture checksum mismatch: " + name)
    return m


def require_isolation():
    profile = os.environ.get("NEXUS_PROFILE", "")
    if (
        not profile.startswith(("bench-", "pg-check-"))
        or live_sources.adapter()[0] != "replay"
        or not settings().offline_mode
    ):
        raise RuntimeError("Use a dedicated offline replay profile")
    if (
        Path(os.environ["NEXUS_ENV_FILE"]).resolve().parent
        != Path(".profiles", profile).resolve()
    ):
        raise RuntimeError("Profile mismatch")


def drain():
    for _ in range(100):
        if not job_worker.process_one():
            return
    raise RuntimeError("Worker queue did not settle")


class Account:
    def __init__(self, credentials=None):
        self.client = TestClient(app, client=("test-" + uuid4().hex, 42000))
        self.auth = credentials or {
            "email": uuid4().hex + "@example.com",
            "password": uuid4().hex,
        }
        result = self.request(
            "POST", "/auth/login" if credentials else "/auth/register", json=self.auth
        )
        self.owner = claims(result["access_token"])[0]
        self.client.headers["Authorization"] = "Bearer " + result["access_token"]

    def request(self, method, path, **kw):
        response = self.client.request(method, "/api/v1" + path, **kw)
        if not response.is_success:
            raise RuntimeError(f"{method} {path} returned {response.status_code}")
        return response.json() if response.content else None

    def upload(self, name, raw):
        row = self.request("POST", "/documents", files={"file": (name, raw)})
        drain()
        if self.request("GET", "/documents/" + row["id"])["state"] != "ready":
            raise RuntimeError("Ingestion failed")
        return row["id"]

    def approve(self, action):
        record = self.request(
            "POST",
            "/memories",
            json={
                "label": action["key"].replace("_", " "),
                "kind": action["kind"],
                "value": action["value"],
                "approved": True,
            },
        )
        drain()
        return record


def seed_restarts(cases):
    saved = {}
    for c in cases:
        if any(a["action"] == "restart_services" for a in c["setup"]):
            a = Account()
            a.approve(c["setup"][0])
            saved[c["id"]] = a.auth
            a.client.close()
    return saved


def setup(account, actions, already_restarted):
    foreign = []
    for action in actions:
        kind = action["action"]
        if kind == "approve_memory" and not already_restarted:
            mem = account.approve(action)
        elif kind == "edit_memory":
            account.request(
                "PATCH",
                "/memories/" + mem["id"],
                json={
                    "version": mem["version"],
                    "value": action["value"],
                    "approved": True,
                },
            )
        elif kind == "delete_memory":
            account.request(
                "DELETE", "/memories/" + mem["id"] + "?version=" + str(mem["version"])
            )
        elif kind == "disable_recall":
            account.request("PATCH", "/settings", json={"memory_enabled": False})
        elif kind == "decline_memory":
            r = account.client.post(
                "/api/v1/memories",
                json={
                    "label": action["key"],
                    "kind": "procedural",
                    "value": action["value"],
                    "approved": False,
                },
            )
            if r.status_code != 422:
                raise RuntimeError("Decline unexpectedly persisted")
        elif kind == "upload_foreign_txt":
            other = Account()
            foreign.append(other.upload(action["name"], action["text"].encode()))
            other.client.close()
        elif kind not in ("new_thread", "restart_services", "approve_memory"):
            raise ValueError("Unknown setup action")
        drain()
    return foreign


def inputs(question, files, web, attachments):
    # Translate explicit source selections and CSV operations as the interactive form does.
    q = question.lower()
    body = {"text": question, "document_ids": list(files.values())}
    if web:
        body.update(allow_web=True, public_query=question[:250])
    if "guide" in q and "only" in q:
        body["document_ids"] = [
            i for path, i in files.items() if not path.endswith(".csv")
        ]
    for path, doc in files.items():
        if not path.endswith(".csv") or doc not in body["document_ids"]:
            continue
        with (PACK / path).open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        column = next(k for k in rows[0] if all(r[k].isnumeric() for r in rows))
        op = (
            "max"
            if "largest" in q
            else "min"
            if "smallest" in q
            else "difference"
            if "difference" in q
            else "sum"
        )
        matches = sorted(
            (q.index(r["shift"].lower() + " shift"), i)
            for i, r in enumerate(rows, 1)
            if r["shift"].lower() + " shift" in q
        )
        body.update(
            document_ids=[doc],
            csv={
                "document_id": doc,
                "operation": op,
                "column": column,
                "rows": [i for _, i in matches],
            },
        )
    if not attachments and not web:
        if any(w in q for w in ("remember", "saved memory", "preferred")):
            body["recall_memory"] = True
        else:
            body["search_library"] = True
    return body


def inventory(user, files):
    docs = {UUID(v): k for k, v in files.items()}
    with engine().begin() as db:
        scope(db, user.owner)
        chunks = db.execute(
            text(
                "SELECT id,document_id,version,locator,body FROM chunks WHERE owner_id=:o"
            ),
            {"o": user.owner},
        ).mappings()
        return {
            str(c["id"]): dict(c) | {"path": docs[c["document_id"]]} for c in chunks
        }


def passage(row):
    return {"id": str(row["id"]), "path": row["path"], "locator": row["locator"]}


def model_only(question):
    """The local generator sees the question alone. No retrieval or tool schema."""
    start = time.perf_counter()
    message = providers.generate(
        "ollama",
        [
            {
                "role": "system",
                "content": "Give a short factual answer with units. If you lack the necessary information, return only INSUFFICIENT.",
            },
            {"role": "user", "content": question},
        ],
        20,
    )
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Missing standalone model response")
    return {
        "config": "V1",
        "answer": content.strip(),
        "status": "insufficient_evidence"
        if content.strip().upper().rstrip(".") == "INSUFFICIENT"
        else "answered",
        "ranked": [],
        "sources": [],
        "tools": [],
        "model_passages": 0,
        "input_tokens": None,
        "forwards": None,
        "ms": round((time.perf_counter() - start) * 1000, 1),
    }


def baseline(question, user, chunks, config):
    start = time.perf_counter()
    docs = {(r["document_id"], r["version"]) for r in chunks.values()}
    ids = vectors.search(
        question,
        user.owner,
        docs,
        dense_only=config == "V2",
        limit=20 if config == "V4" else 5,
    )
    ranked = [chunks[i] for i in ids]
    candidates = []
    if config == "V4":
        candidates = [extract(question, [r]) for r in ranked]
        pairs = sorted(
            zip(ranked, candidates, strict=True),
            key=lambda pair: (pair[1] or {}).get("score", 0),
            reverse=True,
        )
        ranked = [r for r, _ in pairs[:5]]
    selected = extract(question, ranked) if ranked else None
    return {
        "config": config,
        "answer": selected["quote"] if selected else "",
        "status": "answered" if selected else "insufficient_evidence",
        "ranked": [passage(r) for r in ranked],
        "sources": [passage(chunks[selected["chunk"]])] if selected else [],
        "tools": ["document"],
        "model_passages": len(candidates) + len(ranked),
        "ms": round((time.perf_counter() - start) * 1000, 1),
    }


def agent(user, body, files, chunks, variant):
    thread = user.request(
        "POST", "/conversations", json={"title": "Offline evaluation"}
    )["id"]
    start = time.perf_counter()
    rid = user.request(
        "POST",
        "/conversations/" + thread + "/runs",
        json=body,
        headers={"Idempotency-Key": uuid4().hex},
    )["run_id"]
    drain()
    run = user.request("GET", "/runs/" + rid)
    elapsed = round((time.perf_counter() - start) * 1000, 1)
    if run["status"] != "completed":
        raise RuntimeError("Run status " + run["status"])
    result = run["result"]
    events = user.request("GET", "/activity/" + rid)
    with engine(worker=True).begin() as db:
        scope(db, user.owner)
        calls = db.execute(
            text(
                "SELECT tool,receipt FROM tool_calls WHERE owner_id=:o AND run_id=:r ORDER BY started_at"
            ),
            {"o": user.owner, "r": rid},
        ).all()
    context = [i for _, receipt in calls for i in receipt.get("context_ids", [])]
    ids = next(
        (receipt.get("ranked", []) for tool, receipt in calls if tool == "document"), []
    )
    ranked = [passage(chunks[i]) if i in chunks else {"foreign_id": i} for i in ids]
    sources = []
    for eid in dict.fromkeys(c["evidence_id"] for c in result["citations"]):
        s = user.request("GET", "/evidence/" + eid)
        name = next(
            (name for name, doc in files.items() if doc == s.get("document_id")), None
        )
        if s["kind"] == "web":
            name = "fixtures/" + s["locator"]["fixture"] + "/bulletin.json"
        sources.append(
            {
                "id": eid,
                "path": name,
                "kind": s["kind"],
                "locator": s["locator"],
                "excerpt": s["excerpt"],
                "retrieved_at": s["retrieved_at"],
                "document_id": s.get("document_id"),
                "passage": s["passage"],
            }
        )
    return {
        "config": variant,
        "answer": result["answer"],
        "status": result["status"],
        "tools": [t for t, _ in calls],
        "events": events,
        "links": result["citations"],
        "sources": sources,
        "ranked": ranked,
        "model_passages": len(context),
        "context_ids": context,
        "unknown_context": any(i not in chunks for i in context),
        "ms": elapsed,
    }


def execute(case, credentials, configs):
    os.environ["NEXUS_REPLAY_TIME"] = case["frozen_utc"]
    user = Account(credentials)
    try:
        files = {
            name: user.upload(Path(name).name, (PACK / name).read_bytes())
            for name in case["uploads"]
        }
        foreign = setup(user, case["setup"], credentials is not None)
        chunks = inventory(user, files)
        before = user.request("GET", "/memories")
        request = inputs(case["prompt"], files, case["replay"], case["uploads"])
        answers = []
        for variant in configs:
            if variant == "V1":
                answers.append(model_only(case["prompt"]))
                continue
            usage = {"forwards": 0, "input_tokens": 0}
            counter = reader_usage.set(usage)
            window = separate_passages.set(variant == "V5")
            try:
                if variant in ("V2", "V3", "V4"):
                    if (
                        not any(not f.endswith(".csv") for f in files)
                        or "csv" in request
                        or case["replay"]
                    ):
                        continue
                    observed = baseline(case["prompt"], user, chunks, variant)
                else:
                    if variant == "V5" and request.get("recall_memory"):
                        continue
                    observed = agent(user, request, files, chunks, variant)
                answers.append(observed | usage)
            finally:
                reader_usage.reset(counter)
                separate_passages.reset(window)
        after = user.request("GET", "/memories")
        return {
            "answers": answers,
            "foreign_documents": foreign,
            "memory_changed": before != after,
            "memory_versions": [m["version"] for m in after],
            "setup": [s["action"] for s in case["setup"]],
        }
    finally:
        user.client.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "holdout", "all"], required=True)
    parser.add_argument("--profile", choices=["replay"], required=True)
    parser.add_argument(
        "--configuration",
        choices=["all", "V1", "V2", "V3", "V4", "V5", "V6"],
        required=True,
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed-restarts", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    require_isolation()
    manifest = verify()
    cases = [
        json.loads(s)
        for s in (PACK / "cases.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    cases = [c for c in cases if args.split in ("all", c["split"])]
    if args.seed_restarts:
        print(json.dumps(seed_restarts(cases)))
        return
    configs = (
        ["V2", "V3", "V4", "V5", "V6"]
        if args.configuration == "all"
        else [args.configuration]
    )
    if args.configuration == "V1" and not providers.configured("ollama"):
        parser.error(
            "V1 requires OLLAMA_MODEL and a local Ollama service. No inference was attempted."
        )
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    meta = {
        "model": providers.identifier("ollama")
        if args.configuration == "V1"
        else model_id(),
        "indexes": {k: v["revision"] for k, v in model_manifest().items()},
        "configurations": configs,
        "suite": manifest["cases_sha256"],
        "started_utc": datetime.now(UTC).isoformat(),
        "os": platform.platform(),
        "cpu": platform.processor(),
        "logical_cores": os.cpu_count(),
        "profile": args.profile,
        "split": args.split,
        "python": platform.python_version(),
        "revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "concurrency": 1,
    }
    (out / "manifest.json").write_text(json.dumps(meta, indent=2))
    seeded = json.loads(
        subprocess.check_output(
            [sys.executable, "-m", "evaluation.run", *sys.argv[1:], "--seed-restarts"]
        )
    )
    print(
        "Restarted the application and worker after",
        len(seeded),
        "durable memory approvals.",
        flush=True,
    )
    with (out / "observations.jsonl").open("x", encoding="utf-8") as f:
        for i, c in enumerate(cases, 1):
            row = {"id": c["id"], "frozen_utc": c["frozen_utc"]}
            try:
                row.update(
                    execute(
                        {
                            k: c[k]
                            for k in (
                                "prompt",
                                "uploads",
                                "setup",
                                "replay",
                                "frozen_utc",
                            )
                        },
                        seeded.get(c["id"]),
                        configs,
                    )
                )
            except Exception as exc:  # noqa: BLE001 -- retain an explicit failed case in the report
                row["error"] = type(exc).__name__
                print(
                    "Failure",
                    c["id"],
                    type(exc).__name__,
                    str(exc)[:110] if type(exc) is RuntimeError else "",
                    flush=True,
                )
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            if i % 10 == 0:
                print(f"Recorded {i}/{len(cases)}", flush=True)
    from evaluation.score import report

    meta["finished_utc"] = datetime.now(UTC).isoformat()
    (out / "manifest.json").write_text(json.dumps(meta, indent=2))
    report(out)


if __name__ == "__main__":
    main()
