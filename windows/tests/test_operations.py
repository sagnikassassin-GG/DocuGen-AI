"""Owner access for previews, traces and offline reports."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.api import app
from tests.test_document_answers import FILES, register, wait


@pytest.mark.skipif(
    not (
        os.getenv("NEXUS_OPERATIONS_INTEGRATION") == "1"
        or os.getenv("NEXUS_DOCUMENT_INTEGRATION") == "1"
    ),
    reason="Needs isolated stores and worker",
)
def test_operations_access():
    assert os.environ["NEXUS_PROFILE"].startswith(("pg-check-", "restore-check-"))
    with TestClient(app) as a, TestClient(app) as b:
        ah, _ = register(a)
        bh, _ = register(b)
        report = a.post(
            "/api/v1/evaluations", headers=ah, json={"split": "holdout"}
        ).json()
        assert (
            report["total"] == 160
            and report["passed"] + report["skipped"] == 160
            and report["failed"] == 0
        )
        path = "/api/v1/evaluations/" + report["id"]
        assert (
            b.get(path, headers=bh).status_code == 404
            and b.get("/api/v1/evaluations", headers=bh).json() == []
        )
        assert a.get(path).status_code == 401
        replay = "/api/v1/evaluations/replay/"
        assert a.get(replay + "holdout/V6").status_code == 401
        assert (
            a.get(replay + "holdout/V6", headers=ah).json()["metrics"]["total"] == 160
        )
        assert a.get(replay + "other/V3", headers=ah).status_code == 422
        assert a.get(replay + "dev/V6?run=private", headers=ah).status_code == 422
        assert a.get(replay + "holdout/V6?run=context", headers=ah).status_code == 200
        assert (
            a.get(replay + "dev/V6?run=followup", headers=ah).json()["metrics"]["total"]
            == 40
        )
        doc = a.post(
            "/api/v1/documents",
            headers=ah,
            files={"file": ("guide.pdf", FILES[0].read_bytes())},
        ).json()["id"]
        root = "/api/v1/documents/" + doc
        wait(a, root, ah, "state", "ready")
        assert a.get(root + "/preview", headers=ah).json()["locator"]["page"] == 1
        assert b.get(root + "/preview", headers=bh).status_code == 404
        thread = a.post(
            "/api/v1/conversations", headers=ah, json={"title": "Trace ownership"}
        ).json()["id"]
        rid = a.post(
            f"/api/v1/conversations/{thread}/runs",
            headers=ah | {"Idempotency-Key": uuid4().hex},
            json={
                "text": "Which receiving code does the guide list?",
                "document_ids": [doc],
            },
        ).json()["run_id"]
        wait(a, "/api/v1/runs/" + rid, ah, "status", "completed")
        trace = "/api/v1/activity/" + rid
        assert a.get(trace, headers=ah).json()[-1]["type"] == "run.completed"
        assert (
            b.get(trace, headers=bh).status_code == 404
            and b.get("/api/v1/activity", headers=bh).json() == []
        )
        assert a.delete(root, headers=ah).status_code == 204
        assert a.get(root + "/preview", headers=ah).status_code == 404
