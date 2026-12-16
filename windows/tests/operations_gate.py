"""Isolated phase 5 ingestion interruption, backup and restore checks over real HTTP."""

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import httpx
from sqlalchemy import text

from backend import job_worker, vectors
from backend.db import engine
from backend.identity import claims, scope


def run(mode, state):
    profile = os.environ["NEXUS_PROFILE"]
    assert profile.startswith(("ops-check-", "restore-check-", "pg-check-"))
    if mode == "crash":
        publish = vectors.publish

        def interrupted(*args):
            publish(*args)
            os._exit(78)

        vectors.publish = interrupted
        job_worker.process_one()
        raise AssertionError(
            "Isolated ingestion worker did not reach vector publication"
        )
    data = json.loads(state.read_text()) if state.exists() else {}
    with httpx.Client(
        base_url="http://127.0.0.1:" + os.environ["NEXUS_API_PORT"] + "/api/v1",
        trust_env=False,
        timeout=30,
    ) as client:

        def req(method, path, status=200, **kw):
            response = client.request(method, path, **kw)
            assert response.status_code == status, (path, response.status_code)
            return response.json() if status != 204 else None

        if mode == "interrupt":
            data["auth"] = {
                "email": uuid4().hex + "@example.com",
                "password": uuid4().hex,
            }
            req("POST", "/auth/register", 201, json=data["auth"])
        auth = req("POST", "/auth/login", json=data["auth"])
        client.headers["Authorization"] = "Bearer " + auth["access_token"]
        owner = claims(auth["access_token"])[0]

        def wait(path, key, value):
            for _ in range(240):
                row = req("GET", path)
                if row[key] == value:
                    return row
                time.sleep(0.35)
            raise AssertionError("Timed out at " + path)

        def ask(thread, query, **options):
            rid = req(
                "POST",
                f"/conversations/{thread}/runs",
                202,
                headers={"Idempotency-Key": uuid4().hex},
                json={"text": query, **options},
            )["run_id"]
            return wait("/runs/" + rid, "status", "completed")["result"]

        def memory(label, value):
            return req(
                "POST",
                "/memories",
                201,
                json={
                    "label": label,
                    "value": value,
                    "kind": "procedural",
                    "approved": True,
                },
            )

        if mode == "interrupt":
            doc = Path("benchmark/fixtures/S01/guide.pdf")
            data["doc"] = req(
                "POST", "/documents", 202, files={"file": (doc.name, doc.read_bytes())}
            )["id"]
            state.write_text(json.dumps(data))
            child = subprocess.run(
                [sys.executable, "-m", "tests.operations_gate", "crash", str(state)],
                check=False,
            )
            assert child.returncode == 78
            assert req("GET", "/documents/" + data["doc"])["state"] == "pending"
            req("GET", "/documents/" + data["doc"] + "/preview", 404)
            with engine(worker=True).begin() as db:
                scope(db, owner)
                assert (
                    db.execute(
                        text(
                            "UPDATE jobs SET lease_until=now()-interval '1 second' WHERE owner_id=:o AND kind='ingest' AND target=:id AND state='running'"
                        ),
                        {"o": owner, "id": data["doc"]},
                    ).rowcount
                    == 1
                )
            print(
                "PASS interrupted after vector write. Partial ingestion hidden. Expired the isolated test lease."
            )
        elif mode == "seed":
            wait("/documents/" + data["doc"], "state", "ready")
            data["thread"] = req(
                "POST", "/conversations", 201, json={"title": "Restored thread"}
            )["id"]
            result = ask(
                data["thread"],
                "Which receiving code does the Alder Reach guide list?",
                document_ids=[data["doc"]],
            )
            assert "AL-170" in result["answer"]
            data["evidence"] = result["citations"][0]["evidence_id"]
            data["locator"] = req("GET", "/evidence/" + data["evidence"])["locator"]
            data["memory"] = memory("Report format", "numbered steps")["id"]
            edited = req(
                "PATCH",
                "/memories/" + data["memory"],
                json={"value": "short paragraph", "approved": True, "version": 1},
            )
            data["version"] = edited["version"]
            data["forgotten"] = memory("Spare preference", "purple folder")["id"]
            data["removed_doc"] = req(
                "POST",
                "/documents",
                202,
                files={"file": ("retired.txt", b"Retired test note.")},
            )["id"]
            data["removed_thread"] = req(
                "POST", "/conversations", 201, json={"title": "Retired thread"}
            )["id"]
            wait("/documents/" + data["removed_doc"], "state", "ready")
            state.write_text(json.dumps(data))
            print(
                "PASS reclaimed ingestion, PDF answer and locator. Saved versioned memory and three deletion test items."
            )
        elif mode == "delete":
            req("DELETE", "/memories/" + data["forgotten"] + "?version=1", 204)
            req("DELETE", "/documents/" + data["removed_doc"], 204)
            req("DELETE", "/conversations/" + data["removed_thread"], 204)
            req("PATCH", "/settings", json={"web_enabled": False})
            print("PASS post-backup deletions and privacy change committed.")
        else:
            wait("/documents/" + data["doc"], "state", "ready")
            assert len(req("GET", "/documents")) == 1
            req("GET", "/documents/" + data["removed_doc"], 404)
            req("GET", "/conversations/" + data["removed_thread"], 404)
            source = req("GET", "/evidence/" + data["evidence"])
            assert (
                source["locator"] == data["locator"]
                and source["locator"]["page"] == 1
                and "AL-170" in source["passage"]
            )
            items = req("GET", "/memories")
            assert (
                len(items) == 1
                and items[0]["id"] == data["memory"]
                and items[0]["version"] == data["version"]
            )
            assert req("GET", "/settings")["web_enabled"] is False
            thread = req(
                "POST", "/conversations", 201, json={"title": "After restore"}
            )["id"]
            for _ in range(180):
                if req("GET", "/memories")[0]["indexed_version"] == data["version"]:
                    break
                time.sleep(0.3)
            assert (
                "short paragraph"
                in ask(thread, "What report format did I save?", recall_memory=True)[
                    "answer"
                ]
            )
            assert (
                "AL-170"
                in ask(
                    thread,
                    "Which receiving code does the Alder Reach guide list?",
                    document_ids=[data["doc"]],
                )["answer"]
            )

            def preview(_):
                start = time.perf_counter()
                page = req("GET", "/documents/" + data["doc"] + "/preview")
                assert "AL-170" in json.dumps(page)
                return (time.perf_counter() - start) * 1000

            with ThreadPoolExecutor(max_workers=4) as pool:
                elapsed = sorted(pool.map(preview, range(40)))
            print(
                f"PASS 40/40 authenticated previews, one PDF, four concurrent threads, p50 {elapsed[19]:.1f} ms, p95 {elapsed[37]:.1f} ms."
            )
            print(
                "PASS fresh-profile restore: one document, original page 1 citation, memory version 2, both rebuilt vector indexes and three post-backup deletions. Web stayed disabled."
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode", choices=["interrupt", "crash", "seed", "delete", "verify"]
    )
    parser.add_argument("state", type=Path)
    args = parser.parse_args()
    run(args.mode, args.state)
