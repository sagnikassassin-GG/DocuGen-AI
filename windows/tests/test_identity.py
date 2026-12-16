import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from backend import identity
from backend.api import app
from backend.config import settings

pytestmark = pytest.mark.skipif(
    os.environ.get("NEXUS_IDENTITY_INTEGRATION") != "1",
    reason="Requires an isolated PostgreSQL identity test profile",
)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    assert os.environ.get("NEXUS_PROFILE", "").startswith(
        ("identity-check", "pg-check-", "restore-check-")
    )
    monkeypatch.setattr(identity, "_attempts", {})


def signup(client):
    creds = {
        "email": f"{uuid4().hex}@example.com",
        "password": secrets.token_urlsafe(16),
    }
    resp = client.post("/api/v1/auth/register", json=creds)
    assert resp.status_code == 201, resp.status_code
    return creds, resp.json()["access_token"]


def auth(token):
    return {"Authorization": "Bearer " + token}


def csrf(client):
    return {
        "Origin": settings().app_origin,
        "X-CSRF-Token": client.cookies.get(identity.CSRF),
    }


def test_accounts_login_and_expiry():
    with TestClient(app) as client:
        creds, token = signup(client)
        assert client.post("/api/v1/auth/register", json=creds).status_code == 409
        wrong = creds | {"password": secrets.token_urlsafe(12)}
        assert client.post("/api/v1/auth/login", json=wrong).status_code == 401
        assert client.post("/api/v1/auth/login", json=creds).status_code == 200
        url = "/api/v1/conversations"
        assert client.get(url).status_code == 401
        assert client.get(url, headers=auth(token)).status_code == 200
        config = settings()
        secret = config.jwt_secret.get_secret_value()
        data = jwt.decode(
            token, secret, algorithms=["HS256"], audience=identity.AUDIENCE
        )
        for changed in (
            {"exp": datetime.now(UTC) - timedelta(seconds=1)},
            {"aud": "other"},
            {"iss": "other"},
        ):
            invalid = jwt.encode(data | changed, secret, algorithm="HS256")
            assert client.get(url, headers=auth(invalid)).status_code == 401


def test_refresh_csrf_replay_and_logout():
    with TestClient(app) as client:
        creds, original = signup(client)
        raw, original_csrf = client.cookies.get(identity.COOKIE), csrf(client)
        url = "/api/v1/auth/refresh"
        assert client.post(url).status_code == 403
        assert (
            client.post(
                url, headers=original_csrf | {"Origin": "http://evil.invalid"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                url, headers=original_csrf | {"X-CSRF-Token": "wrong"}
            ).status_code
            == 403
        )
        renewed = client.post(url, headers=original_csrf)
        assert renewed.status_code == 200
        assert raw != client.cookies.get(identity.COOKIE)
        with TestClient(app) as stale:
            stale.cookies.set(identity.COOKIE, raw)
            assert stale.post(url, headers=original_csrf).status_code == 401
        for token in (original, renewed.json()["access_token"]):
            assert (
                client.get("/api/v1/documents", headers=auth(token)).status_code == 401
            )
        second = client.post("/api/v1/auth/login", json=creds).json()["access_token"]
        assert (
            client.post("/api/v1/auth/logout", headers=csrf(client)).status_code == 204
        )
        assert not client.cookies.get(identity.COOKIE)
        assert client.get("/api/v1/documents", headers=auth(second)).status_code == 401


def test_private_resources_and_pagination():
    with TestClient(app) as a, TestClient(app) as b:
        _, ta = signup(a)
        _, tb = signup(b)
        ac, bc = auth(ta), auth(tb)
        url = "/api/v1/conversations"
        ids = []
        for title in ("A private conversation", "A second conversation"):
            result = a.post(url, headers=ac, json={"title": title})
            assert result.status_code == 201
            ids.append(result.json()["id"])
        first = a.get(url, params={"limit": 1}, headers=ac).json()[0]
        second = a.get(
            url, params={"cursor": first["id"], "limit": 1}, headers=ac
        ).json()[0]
        assert {first["id"], second["id"]} == set(ids)
        assert b.get(url, headers=bc).json() == []
        detail = url + "/" + ids[0]
        assert b.get(detail, headers=bc).status_code == 404
        assert b.delete(detail, headers=bc).status_code == 404
        assert a.get(detail, headers=ac).json()["messages"] == []
        assert a.delete(detail, headers=ac).status_code == 204
        assert a.get(detail, headers=ac).status_code == 404
        data = b"private receiving record"
        doc = a.post(
            "/api/v1/documents",
            headers=ac,
            files={"file": ("guide.txt", data, "text/plain")},
        )
        assert doc.status_code == 202
        own = doc.json()
        assert own["bytes"] == len(data) and own["state"] in {"pending", "ready"}
        assert "storage_key" not in own
        path = "/api/v1/documents/" + own["id"]
        detail = a.get(path, headers=ac).json()
        assert detail["state"] in {"pending", "ready"}
        assert detail == own | {"state": detail["state"]}
        assert b.get(path, headers=bc).status_code == 404
        assert b.get("/api/v1/documents", headers=bc).json() == []
        invalid = a.post(
            "/api/v1/documents", headers=ac, files={"file": ("bad.pdf", data)}
        )
        assert invalid.status_code == 415
        assert len(a.get("/api/v1/documents", headers=ac).json()) == 1


def test_rls_on_same_physical_connection():
    with TestClient(app) as client:
        _, ta = signup(client)
        _, tb = signup(client)
    owners = [identity.claims(token)[0] for token in (ta, tb)]
    db = create_engine(
        settings().database_url.get_secret_value(), pool_size=1, max_overflow=0
    )
    try:
        with db.begin() as conn:
            pid = conn.scalar(text("SELECT pg_backend_pid()"))
            assert not conn.scalar(
                text(
                    "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user"
                )
            )
            identity.scope(conn, owners[0])
            row_id = conn.scalar(
                text("""INSERT INTO conversations(owner_id,title) VALUES (:id,'private')
                RETURNING id"""),
                {"id": owners[0]},
            )
        with db.begin() as conn:
            assert conn.scalar(text("SELECT pg_backend_pid()")) == pid
            assert not conn.scalar(text("SELECT count(*) FROM conversations"))
            identity.scope(conn, owners[1])
            assert not conn.scalar(
                text("SELECT count(*) FROM conversations WHERE id=:id"), {"id": row_id}
            )
            assert not conn.execute(
                text("DELETE FROM conversations WHERE id=:id"), {"id": row_id}
            ).rowcount
        with pytest.raises(DBAPIError) as failure, db.begin() as conn:
            identity.scope(conn, owners[1])
            conn.execute(
                text("INSERT INTO conversations(owner_id,title) VALUES (:id,'wrong')"),
                {"id": owners[0]},
            )
        assert failure.value.orig.sqlstate == "42501"
        with db.begin() as conn:
            identity.scope(conn, owners[0])
            assert isinstance(
                conn.scalar(
                    text("SELECT id FROM conversations WHERE id=:id"), {"id": row_id}
                ),
                UUID,
            )
    finally:
        db.dispose()
