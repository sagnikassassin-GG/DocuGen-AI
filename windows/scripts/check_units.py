"""Run offline-capable tests from a fresh checkout with a temporary profile."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx


def check():
    root = Path(__file__).resolve().parents[1]
    dense = json.loads((root / "backend/model-assets.lock.json").read_text())["dense"]
    relative = Path("dense") / dense["revision"] / "tokenizer.json"
    expected = dense["sha256"]["tokenizer.json"]
    cached = Path(os.getenv("MODEL_CACHE_DIR", root / ".profiles/models")) / relative
    with tempfile.TemporaryDirectory(prefix="docugen-units-") as temp:
        scratch = Path(temp)
        tokenizer = scratch / "models" / relative
        tokenizer.parent.mkdir(parents=True)
        if cached.is_file():
            shutil.copyfile(cached, tokenizer)
        else:
            url = f"https://huggingface.co/{dense['repo']}/resolve/{dense['revision']}/tokenizer.json"
            response = httpx.get(url, follow_redirects=True, timeout=60)
            response.raise_for_status()
            tokenizer.write_bytes(response.content)
        if hashlib.sha256(tokenizer.read_bytes()).hexdigest() != expected:
            raise RuntimeError("Dense tokenizer checksum mismatch")

        env = os.environ.copy()
        for key in list(env):
            if key.startswith("NEXUS_") or key in {
                "DATABASE_URL",
                "WORKER_DATABASE_URL",
                "OPENAI_API_KEY",
                "TAVILY_API_KEY",
                "QDRANT_URL",
                "QDRANT_API_KEY",
                "JWT_SECRET",
                "APP_ORIGIN",
            }:
                del env[key]
        env.update(
            NEXUS_ENV_FILE=str(scratch / ".env"),
            NEXUS_PROFILE="unit-check",
            NEXUS_UI_PORT="15173",
            PG_PORT="15432",
            QDRANT_PORT="16333",
            UPLOAD_DIR=str(scratch / "uploads"),
            MODEL_CACHE_DIR=str(scratch / "models"),
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONUTF8="1",
        )
        for args in [
            ["scripts/configure.py"],
            ["-m", "pytest", "-p", "no:cacheprovider", "-q", "-rs", "tests"],
        ]:
            subprocess.run([sys.executable, *args], cwd=root, env=env, check=True)


if __name__ == "__main__":
    check()
