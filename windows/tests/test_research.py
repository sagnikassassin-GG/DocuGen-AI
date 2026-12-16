"""Real worker and database acceptance checks with an explicitly selected replay provider."""

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text

from backend import live_sources
from backend.api import app
from backend.research_inputs import ResearchInputs
from backend.research_runtime import external, transaction
from tests.test_document_answers import FILES, register, wait


def test_public_tool_consent():
    with pytest.raises(ValidationError):
        ResearchInputs(public_query="private input")
    with pytest.raises(ValidationError):
        ResearchInputs(allow_web=True, weather={"latitude": 95, "longitude": 0})
    with pytest.raises(ValidationError):
        ResearchInputs(
            csv={"document_id": uuid4(), "column": "crates", "operation": "difference"}
        )
    assert not live_sources.safe_reference("https://127.0.0.1/path")


def frames(response):
    assert response.status_code == 200, response.text
    return [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


@pytest.mark.skipif(
    os.getenv("NEXUS_RESEARCH_INTEGRATION") != "1",
    reason="requires isolated worker and storage",
)
def test_research_gate(monkeypatch):
    assert live_sources.adapter()[0] == "replay"
    with TestClient(app) as a, TestClient(app) as b:
        ah, owner = register(a)
        bh, _ = register(b)
        thread = a.post(
            "/api/v1/conversations", headers=ah, json={"title": "Research"}
        ).json()["id"]

        def submit(**body):
            response = a.post(
                f"/api/v1/conversations/{thread}/runs",
                headers=ah | {"Idempotency-Key": uuid4().hex},
                json={"text": "Research the selected sources", **body},
            )
            assert response.status_code == 202, response.text
            return "/api/v1/runs/" + response.json()["run_id"]

        docs = []
        for path in (FILES[0], FILES[3]):
            r = a.post(
                "/api/v1/documents",
                headers=ah,
                files={"file": (path.name, path.read_bytes())},
            )
            assert r.status_code == 202, r.text
            doc = r.json()["id"]
            wait(a, "/api/v1/documents/" + doc, ah, "state", "ready")
            docs.append(doc)
        query = "Alder Reach receiving bulletin"
        run = submit(
            text="Compare the delivery cutoff in the guide and the dated bulletin. Give the signed change in minutes.",
            document_ids=[docs[0]],
            mode="research",
            allow_web=True,
            public_query=query,
        )
        snapshot = wait(a, run, ah, "status", "completed")
        result = snapshot["result"]
        for part in ("15:00", "14:35", "-25 minutes", "Recorded replay"):
            assert part in result["answer"], result
        assert snapshot["call_limit"] == 12 and 2 <= snapshot["calls"] <= 3
        citations = [c for c in result["citations"] if c["claim_id"] == "comparison"]
        assert len(citations) == 2
        for c in citations:
            path = "/api/v1/evidence/" + c["evidence_id"]
            assert a.get(path, headers=ah).status_code == 200
            assert b.get(path, headers=bh).status_code == 404
        events = frames(a.get(run + "/events", headers=ah))
        names = [e["type"] for e in events]
        assert (
            names[0] == "run.queued"
            and names[-1] == "run.completed"
            and names.count("answer.delta") == 1
        )
        assert len(events) == snapshot["event_seq"]
        cursor = names.index("tool.finished") + 1
        assert (
            frames(a.get(run + "/events", headers=ah | {"Last-Event-ID": str(cursor)}))
            == events[cursor:]
        )
        assert (
            a.get(run + "/events", headers=ah | {"Last-Event-ID": "99999"}).status_code
            == 410
        )
        assert b.get(run + "/events", headers=bh).status_code == 404
        assert b.post(run + "/cancel", headers=bh).status_code == 404
        print(
            "PASS mixed guide and dated replay: 15:00 to 14:35 UTC, -25 minutes. Authenticated SSE resumed at event",
            cursor,
        )
        calc = submit(
            document_ids=[docs[1]],
            csv={"document_id": docs[1], "operation": "sum", "column": "crates"},
        )
        row = wait(a, calc, ah, "status", "completed")
        assert (
            row["call_limit"] == 6
            and row["calls"] == 1
            and row["result"]["answer"] == "46 crates"
        ), row
        evidence = a.get(
            "/api/v1/evidence/" + row["result"]["citations"][0]["evidence_id"],
            headers=ah,
        ).json()
        assert evidence["locator"]["rows"] == [1, 2, 3] and evidence["operands"] == [
            "12",
            "23",
            "11",
        ]
        down = submit(allow_web=True, public_query="unavailable source")
        result = wait(a, down, ah, "status", "completed")["result"]
        assert (
            result["status"] == "insufficient_evidence"
            and result["issues"]["web"] == "provider_unavailable"
        )
        pending = submit(allow_web=True, public_query=query, document_ids=[docs[0]])
        assert a.post(pending + "/cancel", headers=ah).json()["status"] == "cancelled"
        assert (
            frames(a.get(pending + "/events", headers=ah))[-1]["type"]
            == "run.cancelled"
        )
        assert a.get(pending, headers=ah).json()["result"] is None
        with transaction(owner) as db:
            db.execute(
                text(
                    "UPDATE source_cache SET expires_at=now()-interval '1 second' WHERE owner_id=:owner"
                ),
                {"owner": owner},
            )

        # Publish an old weather observation in the test namespace, then let the worker
        # use the replay adapter's weather outage to exercise the user-visible fallback.
        observation = json.loads(
            Path("docs/evidence/phase3-live-weather.json").read_text(encoding="utf-8")
        )
        coords = {"latitude": 52.52, "longitude": 13.41}
        monkeypatch.setattr(
            live_sources, "adapter", lambda: ("replay", lambda *_: observation)
        )
        external(owner, "weather", coords, 2)
        with transaction(owner) as db:
            db.execute(
                text(
                    "UPDATE source_cache SET expires_at=now()-interval '1 second' WHERE owner_id=:owner"
                ),
                {"owner": owner},
            )
        cold = submit(allow_web=True, weather=coords)
        result = wait(a, cold, ah, "status", "completed")["result"]
        assert result["status"] == "partial" and "Historical source" in result["answer"]
        assert "stale source" in result["answer"]
        source = a.get(
            "/api/v1/evidence/" + result["citations"][0]["evidence_id"], headers=ah
        ).json()
        assert (
            source["outage"] == "provider_unavailable"
            and source["published_at"] == observation["published_at"]
        )

        def down_adapter(*args):
            raise live_sources.SourceIssue("provider_unavailable")

        monkeypatch.setattr(live_sources, "adapter", lambda: ("replay", down_adapter))
        cached = external(owner, "web", {"query": query}, 2)
        assert (
            cached["freshness"] == "stale"
            and cached["cache"] == "fallback"
            and cached["outage"] == "provider_unavailable"
        )
        print(
            "PASS cited CSV sum 46, outage abstention, cancellation, expired snapshot fallback, second-account isolation."
        )
