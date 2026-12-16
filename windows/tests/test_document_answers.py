import hashlib
import os
import time
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend import identity, vectors
from backend.api import app
from backend.db import engine
from backend.passages import parse
from backend.reader import model_id

FIXTURES = Path("benchmark/fixtures")
FILES = [
    FIXTURES / "S01/guide.pdf",
    FIXTURES / "S02/guide.docx",
    FIXTURES / "S03/guide.txt",
    FIXTURES / "S01/ledger.csv",
]


@pytest.mark.parametrize(
    ("file", "locator"),
    list(zip(FILES, ["page", "paragraph", "line", "row"], strict=True)),
)
def test_stable_locators(file, locator):
    owner, doc = uuid4(), uuid4()
    chunks = parse(file, file.suffix, owner, doc, 1)
    assert chunks and chunks[0]["locator"][locator] == 1
    assert len({c["id"] for c in chunks}) == len(chunks)
    assert chunks == parse(file, file.suffix, owner, doc, 1)
    assert all(
        hashlib.sha256(c["body"].encode()).hexdigest() == c["text_hash"] for c in chunks
    )


def register(client):
    response = client.post(
        "/api/v1/auth/register",
        json={"email": f"{uuid4().hex}@example.com", "password": uuid4().hex},
    )
    assert response.status_code == 201
    token = response.json()["access_token"]
    return {"Authorization": "Bearer " + token}, identity.claims(token)[0]


def wait(client, path, headers, key, terminal):
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline:
        r = client.get(path, headers=headers)
        assert r.status_code == 200
        row = r.json()
        if row[key] == terminal:
            return row
        assert row[key] in {"queued", "running", "pending"}, row
        time.sleep(0.4)
    pytest.fail(f"Timed out waiting for {terminal}")


@pytest.mark.skipif(
    os.environ.get("NEXUS_DOCUMENT_INTEGRATION") != "1",
    reason="Requires isolated stores and worker",
)
def test_document_answer_gate():
    assert os.environ["NEXUS_PROFILE"].startswith(("doc-check-", "pg-check-", "restore-check-"))
    with TestClient(app) as a, TestClient(app) as b:
        ah, owner = register(a)
        bh, foreign_owner = register(b)
        docs = []
        for path in FILES:
            r = a.post(
                "/api/v1/documents",
                headers=ah,
                files={"file": (path.name, path.read_bytes())},
            )
            assert r.status_code == 202
            docs.append(r.json()["id"])
        for doc in docs:
            wait(a, "/api/v1/documents/" + doc, ah, "state", "ready")

        def published():
            with engine().begin() as conn:
                identity.scope(conn, owner)
                rows = (
                    conn.execute(
                        text(
                            "SELECT id FROM chunks WHERE document_id=:d AND owner_id=:o ORDER BY id"
                        ),
                        {"d": UUID(docs[0]), "o": owner},
                    )
                    .scalars()
                    .all()
                )
            count = vectors.request(
                "POST",
                vectors.PATH + "/count",
                {
                    "exact": True,
                    "filter": {
                        "must": [
                            vectors.match("owner_id", str(owner)),
                            vectors.match("document_id", docs[0]),
                        ]
                    },
                },
            )["count"]
            assert count == len(rows) > 0
            return rows

        assert (
            vectors.search("Receiving code", foreign_owner, [(UUID(docs[0]), 1)]) == []
        )
        before = published()
        assert (
            a.post("/api/v1/documents/" + docs[0] + "/reindex", headers=ah).status_code
            == 202
        )
        wait(a, "/api/v1/documents/" + docs[0], ah, "state", "ready")
        assert before == published()
        thread = a.post(
            "/api/v1/conversations", headers=ah, json={"title": "Document gate"}
        ).json()["id"]
        url = f"/api/v1/conversations/{thread}/runs"
        key = ah | {"Idempotency-Key": uuid4().hex}
        question = {
            "text": "Which receiving code does the Alder Reach guide list?",
            "document_ids": [docs[0]],
        }
        r = a.post(url, headers=key, json=question)
        assert r.status_code == 202, r.text
        run = r.json()["run_id"]
        assert a.post(url, headers=key, json=question).json()["run_id"] == run
        assert (
            a.post(
                url, headers=key, json=question | {"text": "Changed question"}
            ).status_code
            == 409
        )
        result = wait(a, "/api/v1/runs/" + run, ah, "status", "completed")
        assert (
            result["model"] == model_id() and "AL-170" in result["result"]["answer"]
        ), result
        eid = result["result"]["citations"][0]["evidence_id"]
        path = "/api/v1/evidence/" + eid
        source = a.get(path, headers=ah).json()
        assert source["locator"]["page"] == 1 and source["excerpt"] in source["passage"]
        assert b.get(path, headers=bh).status_code == 404
        assert b.get("/api/v1/runs/" + run, headers=bh).status_code == 404
        foreign = b.post(
            "/api/v1/conversations", headers=bh, json={"title": "Foreign"}
        ).json()["id"]
        assert (
            b.post(
                f"/api/v1/conversations/{foreign}/runs",
                headers=bh | {"Idempotency-Key": "foreign"},
                json=question,
            ).status_code
            == 404
        )
        assert a.delete("/api/v1/documents/" + docs[0], headers=ah).status_code == 204
        assert a.get(path, headers=ah).status_code == 404
        print(
            f"Four formats ready. Reindex preserved {len(before)} PDF chunks and vectors. Model {result['model']}; "
            f"answer {result['result']['answer']!r}, page {source['locator']['page']}. Foreign and deleted previews denied."
        )
