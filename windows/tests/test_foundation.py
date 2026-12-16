import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from backend import api
from backend.config import Settings
from scripts.configure import configure


@pytest.fixture
def profile(tmp_path, monkeypatch):
    file = tmp_path / "phase zero.env"
    for key, value in {
        "NEXUS_ENV_FILE": str(file),
        "PG_PORT": "15432",
        "QDRANT_PORT": "16333",
        "NEXUS_PROFILE": "trial",
        "NEXUS_UI_PORT": "15173",
    }.items():
        monkeypatch.setenv(key, value)
    configure()
    return file


def test_repeat_setup_preserves_config(profile):
    original = profile.read_bytes()
    configure()
    assert profile.read_bytes() == original
    cfg = Settings(_env_file=profile)
    assert cfg.provider_states() == {
        "OpenAI": "missing_key",
        "Tavily": "missing_key",
        "Ollama": "model_unset",
    }
    assert len(cfg.jwt_secret.get_secret_value()) >= 32
    assert cfg.jwt_secret.get_secret_value() not in repr(cfg)


@pytest.mark.parametrize(
    "key,value",
    [
        ("qdrant_url", "http://192.168.1.1:6333"),
        ("app_origin", "https://public.invalid"),
        ("ollama_base_url", "http://user@localhost:11434"),
        (
            "database_url",
            "postgresql+psycopg://a:b@127.0.0.1/nexus?host=external.invalid",
        ),
    ],
)
def test_local_service_boundary(profile, key, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=profile, **{key: value})


def test_outage_is_redacted(profile, monkeypatch):
    import httpx

    def missing_database():
        raise OperationalError("private_sql", {}, Exception("secret_database_password"))

    def unavailable(request):
        return httpx.Response(503, text="secret_vector_key")

    config = Settings(_env_file=profile)
    client_type = httpx.Client
    with TestClient(api.app) as client:
        monkeypatch.setattr(api, "settings", lambda: config)
        monkeypatch.setattr(api, "engine", missing_database)
        monkeypatch.setattr(
            api.httpx,
            "Client",
            lambda **kw: client_type(**kw, transport=httpx.MockTransport(unavailable)),
        )
        assert client.get("/health/live").json() == {"status": "alive"}
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json()["services"] == {
            "PostgreSQL": "unavailable",
            "Qdrant": "unavailable",
            "Worker": "unknown",
        }
        assert "secret_" not in response.text
        assert config.qdrant_api_key.get_secret_value() not in response.text


def test_fixture_integrity():
    root = Path("benchmark")
    manifest = json.loads((root / "manifest.json").read_text())
    assert len(manifest["assets"]) == 80
    for filename, digest in (
        manifest["assets"] | {"cases.jsonl": manifest["cases_sha256"]}
    ).items():
        assert hashlib.sha256((root / filename).read_bytes()).hexdigest() == digest
    assert len((root / "cases.jsonl").read_bytes().splitlines()) == 200
