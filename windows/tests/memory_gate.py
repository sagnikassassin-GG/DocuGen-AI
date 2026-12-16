"""Exercise process death, checkpoint recovery and the memory lifecycle on an isolated profile."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx
from sqlalchemy import text

from backend import job_worker, research_runtime
from backend.db import engine
from backend.identity import claims, scope


def gate(mode):
    assert os.environ["NEXUS_PROFILE"].startswith(("memory-check-", "pg-check-"))
    path = Path(os.environ["NEXUS_ENV_FILE"]).parent / "memory-gate.json"
    if mode == "crash-worker":
        # Die after the final graph checkpoint commits, before the answer transaction publishes.
        research_runtime.finish = lambda *_: os._exit(77)
        job_worker.process_one()
        raise RuntimeError("Expected the isolated worker to terminate at publication")
    url = "http://127.0.0.1:" + os.environ["NEXUS_API_PORT"] + "/api/v1"
    data = json.loads(path.read_text()) if path.exists() else {}
    with httpx.Client(base_url=url, trust_env=False, timeout=30) as client:

        def request(method, route, status=200, **kw):
            response = client.request(method, route, **kw)
            assert response.status_code == status, (
                route,
                response.status_code,
                response.text[:350],
            )
            return response.json() if status != 204 else None

        if mode == "prepare":
            data["auth"] = {
                "email": uuid4().hex + "@example.com",
                "password": uuid4().hex,
            }
            request("POST", "/auth/register", 201, json=data["auth"])
        auth = request("POST", "/auth/login", json=data["auth"])
        client.headers["Authorization"] = "Bearer " + auth["access_token"]
        owner = claims(auth["access_token"])[0]

        def thread():
            return request(
                "POST", "/conversations", 201, json={"title": "Memory gate"}
            )["id"]

        question = "Which report format did I ask you to remember?"

        def ask(t, **kw):
            return request(
                "POST",
                f"/conversations/{t}/runs",
                202,
                headers={"Idempotency-Key": uuid4().hex},
                json={"text": question, "recall_memory": True, **kw},
            )["run_id"]

        def result(rid):
            for _ in range(240):
                row = request("GET", "/runs/" + rid)
                if row["status"] == "completed":
                    return row
                assert row["status"] in ("queued", "running"), row
                time.sleep(0.25)
            raise AssertionError("Worker failed to publish in time")

        def indexed(version):
            for _ in range(240):
                items = request("GET", "/memories")
                if any(
                    i["id"] == data["mid"] and i["indexed_version"] == version
                    for i in items
                ):
                    return
                time.sleep(0.25)
            raise AssertionError("Memory index not published")

        template = {
            "label": "Report format",
            "value": "numbered steps",
            "kind": "procedural",
        }
        if mode == "prepare":
            data["thread"] = thread()
            request("POST", "/memories", 422, json=template | {"approved": False})
            m = request(
                "POST",
                "/memories",
                201,
                json=template | {"approved": True, "conversation_id": data["thread"]},
            )
            data["mid"] = m["id"]
            indexed(1)
            path.write_text(json.dumps(data))
            print("PASS explicit approval and indexed workflow preference.")
        elif mode == "interrupt":
            rid = ask(data["thread"])
            data["rid"] = rid
            path.write_text(json.dumps(data))
            p = subprocess.run(
                [sys.executable, "-m", "tests.memory_gate", "crash-worker"], check=False
            )
            assert p.returncode == 77, p.returncode
            row = request("GET", "/runs/" + rid)
            assert (
                row["status"] == "running"
                and row["calls"] == 1
                and row["result"] is None
            ), row
            with engine(worker=True).begin() as db:
                scope(db, owner)
                assert (
                    db.scalar(
                        text("SELECT count(*) FROM checkpoints WHERE thread_id=:t"),
                        {"t": data["thread"]},
                    )
                    >= 2
                )
                # Advance only the dead test worker's lease expiry to avoid a two-minute wait.
                assert (
                    db.execute(
                        text(
                            "UPDATE jobs SET lease_until=now()-interval '1 second' WHERE owner_id=:o AND kind='answer' AND target=:r AND state='running'"
                        ),
                        {"o": owner, "r": rid},
                    ).rowcount
                    == 1
                )
            print(
                "PASS worker interrupted after durable checkpoint, before final answer. One test lease expired."
            )
        else:
            rid = data["rid"]
            mid = data["mid"]
            recovered = result(rid)
            assert (
                recovered["calls"] == 1
                and "numbered steps" in recovered["result"]["answer"]
            )
            preview = "/evidence/" + recovered["result"]["citations"][0]["evidence_id"]
            assert request("GET", preview)["passage"] == "numbered steps"
            r = result(ask(thread()))
            assert "numbered steps" in r["result"]["answer"]
            request(
                "PATCH",
                "/memories/" + mid,
                json={"value": "short paragraph", "version": 1, "approved": True},
            )
            request(
                "PATCH",
                "/memories/" + mid,
                409,
                json={"value": "old", "version": 1, "approved": True},
            )
            request("GET", preview, 404)
            indexed(2)
            updated = result(ask(thread()))["result"]
            assert (
                "short paragraph" in updated["answer"]
                and "numbered steps" not in updated["answer"]
            )
            preview = "/evidence/" + updated["citations"][0]["evidence_id"]
            request(
                "PATCH",
                "/settings",
                json={"memory_enabled": False, "provider": "openai"},
            )
            assert (
                result(ask(thread()))["result"]["issues"]["memory"] == "memory_disabled"
            )
            request("GET", preview, 404)
            # Prove cloud selection alone cannot authorize private document transfer.
            pdf = Path("benchmark/fixtures/S01/guide.pdf")
            doc = request(
                "POST", "/documents", 202, files={"file": (pdf.name, pdf.read_bytes())}
            )["id"]
            for _ in range(200):
                if request("GET", "/documents/" + doc)["state"] == "ready":
                    break
                time.sleep(0.25)
            private = result(ask(thread(), document_ids=[doc], recall_memory=False))[
                "result"
            ]
            assert private["issues"]["document"] == "private_cloud_consent_required", (
                private
            )
            request("PATCH", "/settings", json={"web_enabled": False})
            public = result(
                ask(
                    thread(),
                    recall_memory=False,
                    allow_web=True,
                    public_query="isolated privacy check",
                )
            )["result"]
            assert public["issues"]["web"] == "web_disabled"
            assert request("GET", "/capabilities")["selected"] == "openai"
            for provider in ("openai", "ollama", "builtin"):
                policy = request("PATCH", "/settings", json={"provider": provider})
                assert (
                    not policy["web_enabled"]
                    and not policy["memory_enabled"]
                    and not policy["private_cloud_consent"]
                )
                capabilities = request("POST", "/capabilities/probe")
                if provider == "builtin":
                    assert capabilities["status"] == "available", capabilities
                print(
                    "Provider",
                    provider,
                    capabilities["status"],
                    "tool calling",
                    capabilities["tool_calling"],
                )
            request("PATCH", "/settings", json={"memory_enabled": True})
            foreign = request(
                "POST",
                "/auth/register",
                201,
                json={"email": uuid4().hex + "@example.com", "password": uuid4().hex},
            )
            h = {"Authorization": "Bearer " + foreign["access_token"]}
            assert request("GET", "/memories", headers=h) == []
            second_thread = request(
                "POST",
                "/conversations",
                201,
                headers=h,
                json={"title": "Independent memory lookup"},
            )["id"]
            foreign_run = request(
                "POST",
                f"/conversations/{second_thread}/runs",
                202,
                headers=h | {"Idempotency-Key": uuid4().hex},
                json={"text": question, "recall_memory": True},
            )["run_id"]
            for _ in range(180):
                foreign_row = request("GET", "/runs/" + foreign_run, headers=h)
                if foreign_row["status"] == "completed":
                    break
                time.sleep(0.25)
            assert foreign_row["result"]["status"] == "insufficient_evidence"
            for kind, label in (
                ("semantic", "Preferred language"),
                ("episodic", "Design review"),
            ):
                saved = request(
                    "POST",
                    "/memories",
                    201,
                    headers=h,
                    json={
                        "kind": kind,
                        "label": label,
                        "value": "Synthetic memory for another account",
                        "approved": True,
                        "conversation_id": second_thread,
                    },
                )
                assert (
                    saved["kind"] == kind and saved["conversation_id"] == second_thread
                )
            request("DELETE", "/conversations/" + second_thread, 204, headers=h)
            assert all(
                item["conversation_id"] is None
                for item in request("GET", "/memories", headers=h)
            )

            request(
                "PATCH",
                "/memories/" + mid,
                404,
                headers=h,
                json={"version": 2, "approved": True, "value": "foreign"},
            )
            request("GET", preview, 404, headers=h)
            with engine(worker=True).begin() as db:
                scope(db, claims(foreign["access_token"])[0])
                assert not db.scalar(
                    text("SELECT count(*) FROM checkpoints WHERE thread_id=:t"),
                    {"t": data["thread"]},
                )
            request("DELETE", "/memories/" + mid + "?version=2", 204)
            request("GET", preview, 404)
            assert result(ask(thread()))["result"]["status"] == "insufficient_evidence"
            request("DELETE", "/conversations/" + data["thread"], 204)
            request("GET", "/runs/" + rid, 404)
            with engine(worker=True).begin() as db:
                scope(db, owner)
                assert not db.scalar(
                    text("SELECT count(*) FROM checkpoints WHERE thread_id=:t"),
                    {"t": data["thread"]},
                )
            print(
                "PASS checkpoint resumed once, new-thread recall after restart, version conflict, edit, disable, deletion, isolation and local-only privacy."
            )
            path.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode", choices=["prepare", "interrupt", "crash-worker", "verify"]
    )
    gate(parser.parse_args().mode)
