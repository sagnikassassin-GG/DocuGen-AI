import hashlib
import json
from pathlib import Path

from huggingface_hub import hf_hub_download

from backend.config import settings


def matches(path: Path, expected: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == expected


def fetch():
    manifest = json.loads(
        Path(__file__).with_name("model-assets.lock.json").read_text()
    )
    for name, asset in manifest.items():
        folder = settings().model_cache_dir / name / asset["revision"]
        for filename, expected in asset["sha256"].items():
            if matches(folder / filename, expected):
                continue
            hf_hub_download(
                asset["repo"],
                filename,
                revision=asset["revision"],
                local_dir=folder,
                force_download=True,
            )
            if not matches(folder / filename, expected):
                raise RuntimeError(
                    f"Model file failed integrity verification: {name}/{filename}"
                )
        print(f"{name}: {len(asset['sha256'])} verified files at {asset['revision']}")


if __name__ == "__main__":
    fetch()
