"""Generate secrets once. A simultaneous setup cannot replace an existing profile."""

import os
import secrets
from pathlib import Path


def configure():
    target = Path(os.environ["NEXUS_ENV_FILE"])
    if target.exists():
        print("Existing configuration preserved.")
        return
    text = Path(".env.example").read_text(encoding="utf-8")
    for token in ("ADMIN", "APP", "WORKER", "VECTOR", "JWT"):
        text = text.replace(f"__{token}__", secrets.token_hex(32))
    for token, env in {
        "PG": "PG_PORT",
        "QPORT": "QDRANT_PORT",
        "PROFILE": "NEXUS_PROFILE",
        "UI": "NEXUS_UI_PORT",
    }.items():
        text = text.replace(f"__{token}__", os.environ[env])
    stage = Path(os.environ.get("NEXUS_CONFIG_STAGE", str(target)))
    with stage.open("x", encoding="utf-8") as handle:
        handle.write(text)
    if stage != target:
        try:
            stage.rename(
                target
            )  # Windows refuses to overwrite a concurrently created profile.
        finally:
            stage.unlink(missing_ok=True)
    print("Created private profile configuration.")


if __name__ == "__main__":
    configure()
