"""Explicitly invoke the production adapter outside the replay test suite."""

import argparse
import json
from pathlib import Path

from backend.live_sources import fetch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--online", required=True, action="store_true")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--search", help="Explicitly send these public search terms to Tavily"
    )
    args = parser.parse_args()
    capture = {}
    source = (
        fetch("web", {"query": args.search}, 8, capture=capture)
        if args.search
        else fetch(
            "weather", {"latitude": 52.52, "longitude": 13.41}, 8, capture=capture
        )
    )
    args.output.write_text(
        json.dumps(
            source | {"provider_response": capture}, ensure_ascii=False, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"Live {source['kind']} response saved to {args.output} at {source['retrieved_at']}"
    )


if __name__ == "__main__":
    main()
