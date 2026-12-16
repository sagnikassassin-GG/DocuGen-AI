"""Extract source-local spans. Offsets in locators refer to the normalized unit."""

import csv
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import pymupdf
from docx import Document
from tokenizers import Tokenizer

from backend.config import settings


class DocumentIssue(ValueError):
    pass


@lru_cache
def model_manifest():
    return json.loads(Path(__file__).with_name("model-assets.lock.json").read_text())


def model_dir(key):
    return settings().model_cache_dir / key / model_manifest()[key]["revision"]


@lru_cache
def tokenizer():
    codec = Tokenizer.from_file(str(model_dir("dense") / "tokenizer.json"))
    codec.no_truncation()
    codec.no_padding()
    return codec


def source_units(path, suffix):
    if suffix == ".pdf":
        with pymupdf.open(path) as doc:
            if doc.needs_pass:
                raise DocumentIssue("encrypted_pdf")
            if doc.page_count > 500:
                raise DocumentIssue("page_limit")
            for i, page in enumerate(doc, 1):
                yield {"page": i}, page.get_text(sort=True)
    elif suffix == ".docx":
        document = Document(path)
        nonempty = (p.text for p in document.paragraphs if p.text.strip())
        for i, body in enumerate(nonempty, 1):
            yield {"paragraph": i}, body
        for number, table in enumerate(document.tables, 1):
            headers = []
            for index, row in enumerate(table.rows, 1):
                cells = [c.text.strip() for c in row.cells]
                if index == 1:
                    headers = cells
                if not any(cells):
                    continue
                content = " | ".join(cells)
                if index > 1 and len(headers) == len(cells) and all(headers):
                    content = " | ".join(
                        f"{key}: {value}"
                        for key, value in zip(headers, cells, strict=True)
                    )
                yield {"table": number, "row": index}, content
    elif suffix == ".txt":
        with path.open(encoding="utf-8-sig") as stream:
            for i, line in enumerate(stream, 1):
                yield {"line": i}, line
    elif suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            header = next(reader, [])
            if (
                len(header) > 128
                or not header
                or any(not name.strip() for name in header)
                or len({name.strip().casefold() for name in header}) != len(header)
            ):
                raise DocumentIssue("invalid_csv_header")
            for i, row in enumerate((row for row in reader if row), 1):
                if i > 50000 or len(row) != len(header):
                    raise DocumentIssue("invalid_csv_rows")
                yield (
                    {"row": i},
                    " | ".join(
                        f"{key}: {value}"
                        for key, value in zip(header, row, strict=True)
                    ),
                )
    else:
        raise DocumentIssue("unsupported_format")


def parse(path, suffix, owner, document, version):
    chunks = []
    total = 0
    for locator, raw in source_units(path, suffix):
        body = raw.strip()
        if not body:
            continue
        total += len(body)
        if total > 4_000_000 or len(body) > 500_000:
            raise DocumentIssue("extracted_text_limit")
        offsets = tokenizer().encode(body, add_special_tokens=False).offsets
        for start in range(0, len(offsets), 425):
            end = min(start + 500, len(offsets))
            lo, hi = offsets[start][0], offsets[end - 1][1]
            span = body[lo:hi]
            place = {**locator, "start": lo, "end": hi}
            sha = hashlib.sha256(span.encode()).hexdigest()
            key = f"nexus:chunk:v1:{owner}:{document}:{version}:{json.dumps(place, sort_keys=True)}:{sha}"
            chunks.append(
                {
                    "id": str(uuid5(NAMESPACE_URL, key)),
                    "ordinal": len(chunks),
                    "locator": place,
                    "body": span,
                    "text_hash": sha,
                }
            )
            if len(chunks) > 8000:
                raise DocumentIssue("chunk_limit")
            if end == len(offsets):
                break
    if not chunks:
        raise DocumentIssue("ocr_needed" if suffix == ".pdf" else "empty_document")
    return chunks


if __name__ == "__main__":
    import sys

    # Parent invokes only this module with trusted storage paths and server-owned IDs.
    source, suffix, owner, document, version, destination = sys.argv[1:]
    try:
        chunks = parse(Path(source), suffix, owner, document, int(version))
        Path(destination).write_text(
            json.dumps(chunks, ensure_ascii=False), encoding="utf-8"
        )
    except DocumentIssue as exc:
        print(str(exc))
        sys.exit(2)
