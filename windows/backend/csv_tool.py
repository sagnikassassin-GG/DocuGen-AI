import csv
import hashlib
import re
from decimal import Decimal

from sqlalchemy import text

from backend.config import settings
from backend.live_sources import SourceIssue


def calculate(conn, owner, spec):
    doc = (
        conn.execute(
            text("""SELECT id,filename,storage_key,sha256,version FROM documents WHERE owner_id=:owner
        AND id=:id AND mime='text/csv' AND state='ready' AND deleted_at IS NULL"""),
            {"owner": owner, "id": spec["document_id"]},
        )
        .mappings()
        .one_or_none()
    )
    if not doc:
        raise SourceIssue("csv_unavailable")
    path = settings().upload_dir / str(owner) / str(doc["storage_key"])
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != doc["sha256"]:
            raise SourceIssue("original_changed")
    numbers = {}
    requested = spec["rows"]
    selected = set(requested)
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or reader.fieldnames.count(spec["column"]) != 1:
            raise SourceIssue("unknown_csv_column")
        for i, row in enumerate(reader, 1):
            if i > 50000:
                raise SourceIssue("csv_row_limit")
            if selected and i not in selected:
                continue
            value = (row.get(spec["column"]) or "").strip()
            if not re.fullmatch(r"[+-]?\d{1,15}(?:\.\d{1,8})?", value):
                raise SourceIssue("non_numeric_csv_value")
            numbers[i] = Decimal(value)
            if len(numbers) > 500:
                raise SourceIssue("select_fewer_rows")
    order = requested or list(numbers)
    if not order or any(i not in numbers for i in order):
        raise SourceIssue("csv_rows_unavailable")
    values = [numbers[i] for i in order]
    op = spec["operation"]
    if op == "sum":
        value = sum(values)
    elif op == "min":
        value = min(values)
    elif op == "max":
        value = max(values)
    else:
        value = values[0] - values[1]
    chunk = conn.scalar(
        text("""SELECT id FROM chunks WHERE owner_id=:owner AND document_id=:doc
        AND version=:version AND locator->>'row'=:row ORDER BY ordinal LIMIT 1"""),
        {
            "owner": owner,
            "doc": doc["id"],
            "version": doc["version"],
            "row": str(order[0]),
        },
    )
    if not chunk:
        raise SourceIssue("csv_rows_unavailable")
    return {
        "kind": "csv",
        "chunk": str(chunk),
        "doc": str(doc["id"]),
        "version": doc["version"],
        "title": doc["filename"],
        "excerpt": f"{value:f} {spec['column']}",
        "source_hash": doc["sha256"],
        "locator": {"rows": order, "column": spec["column"], "operation": op},
        "operands": [str(v) for v in values],
    }
