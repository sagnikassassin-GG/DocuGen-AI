"""Read public-demo files into short, source-labelled passages."""

import csv
import io
import math
import re
import zipfile
from collections import Counter
from pathlib import Path

import pymupdf
from docx import Document

from evidence import REF

MAX_BYTES = 3 * 1024 * 1024
STOP = {
    "a",
    "an",
    "the",
    "what",
    "which",
    "where",
    "who",
    "when",
    "how",
    "is",
    "are",
    "to",
    "at",
    "of",
    "and",
    "or",
    "does",
    "do",
    "in",
    "it",
    "me",
    "tell",
    "please",
    "list",
    "listed",
    "guide",
    "document",
    "says",
    "say",
}


def units(name, data):
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        if b"%PDF-" not in data[:1024]:
            raise ValueError("Choose a valid PDF file.")
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass or len(pdf) > 50:
                raise ValueError("Choose an unencrypted PDF with up to 50 pages.")
            for i, page in enumerate(pdf, 1):
                yield f"Page {i}", page.get_text(sort=True)
    elif suffix == ".docx":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if (
                len(z.infolist()) > 800
                or sum(x.file_size for x in z.infolist()) > 12_000_000
            ):
                raise ValueError("This Word file is too large when expanded.")
        doc = Document(io.BytesIO(data))
        for i, p in enumerate(doc.paragraphs, 1):
            yield f"Paragraph {i}", p.text
        for number, table in enumerate(doc.tables, 1):
            headers = []
            for index, row in enumerate(table.rows, 1):
                cells = [c.text.strip() for c in row.cells]
                if index == 1:
                    headers = cells
                if any(cells):
                    content = " | ".join(cells)
                    if index > 1 and len(headers) == len(cells) and all(headers):
                        content = " | ".join(
                            f"{k}: {v}" for k, v in zip(headers, cells)
                        )
                    yield f"Table {number}, row {index}", content
    elif suffix == ".txt":
        if b"\0" in data:
            raise ValueError("Choose a UTF-8 text file.")
        for i, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
            yield f"Line {i}", line
    elif suffix == ".csv":
        if b"\0" in data:
            raise ValueError("Choose a UTF-8 CSV file.")
        rows = csv.reader(
            io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True
        )
        header = [x.strip() for x in next(rows, [])]
        if (
            not header
            or not all(header)
            or len({x.casefold() for x in header}) != len(header)
        ):
            raise ValueError("Give each CSV column a unique, nonempty header.")
        for i, row in enumerate(rows, 1):
            if not row:
                continue
            if len(row) != len(header):
                raise ValueError(
                    "A row has a different number of columns from its header."
                )
            yield f"Data row {i}", dict(zip(header, row, strict=True))
    else:
        raise ValueError("Choose PDF, DOCX, TXT or CSV.")


def prepare(name, data):
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("Choose a nonempty file up to 3 MiB.")
    passages = []
    size = 0
    for label, raw in units(name, data):
        fields = raw if isinstance(raw, dict) else None
        if fields:
            raw = " | ".join(f"{k}: {v}" for k, v in fields.items())
        body = raw.strip()
        size += len(raw)
        if size > 180_000 or len(passages) >= 1500:
            raise ValueError("Try a shorter excerpt of this file.")
        if fields:
            passages.append(
                {"id": len(passages), "location": label, "body": body, "fields": fields}
            )
            continue
        for start in range(0, len(body), 1250):
            passages.append(
                {
                    "id": len(passages),
                    "location": label,
                    "body": body[start : start + 1400],
                }
            )
            if start + 1400 >= len(body):
                break
    if not passages:
        raise ValueError("No readable text found. Try a text-based file.")
    return passages


def terms(text):
    words = set(re.findall(r"[^\W_]+", text.casefold())) - STOP
    return {
        w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
        for w in words
    }


def retrieve(question, passages):
    if "fields" in passages[0] or REF.search(question.strip()):
        return passages
    query = terms(question)
    vocabulary = [terms(p["body"]) for p in passages]
    counts = Counter(t for words in vocabulary for t in words if t in query)

    def score(words):
        return sum(
            1 + math.log((len(passages) + 1) / (counts[t] + 1)) for t in query & words
        )

    if not counts:
        return []
    table_hits = [
        p
        for p, words in zip(passages, vocabulary)
        if p["location"].startswith("Table ") and query & words
    ]
    if table_hits:
        best = max(score(terms(p["body"])) for p in table_hits)
        winners = [p for p in table_hits if score(terms(p["body"])) == best]
        if len(winners) == 1 and len(query & terms(winners[0]["body"])) >= 2:
            return winners
    if sum(len(p["body"]) for p in passages) <= 1800 and len(passages) <= 16:
        return passages
    ranked = sorted(
        zip(passages, vocabulary), key=lambda item: score(item[1]), reverse=True
    )
    return [p for p, words in ranked if query & words][:5]
