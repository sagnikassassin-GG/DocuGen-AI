"""Deterministic provider test boundary. It never opens a network connection."""

import hashlib
import json
import os
from pathlib import Path

from backend.live_sources import SourceIssue

ROOT = Path(__file__).resolve().parents[1] / "benchmark" / "fixtures"


def fetch_replay(tool, argument, remaining):
    if tool != "web":
        raise SourceIssue("provider_unavailable")
    query = argument["query"].casefold()
    for path in sorted(ROOT.glob("S*/bulletin.json")):
        raw = path.read_bytes()
        item = json.loads(raw)
        frozen = os.getenv("NEXUS_REPLAY_TIME")
        if frozen and item["retrieved_at"] > frozen:
            continue
        if item["title"].removesuffix(" receiving bulletin").casefold() in query:
            return {
                "kind": "web",
                "title": item["title"],
                "url": item["url"],
                "excerpt": item["content"],
                "retrieved_at": item["retrieved_at"],
                "published_at": item["published_at"],
                "freshness": "replay",
                "source_hash": hashlib.sha256(raw).hexdigest(),
                "locator": {"fixture": str(path.parent.name)},
            }
    raise SourceIssue("provider_unavailable")
