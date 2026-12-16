"""Extract a verified passage or decline a question using a SQuAD 2 reader."""

import hashlib
import json
import os
import re
import threading
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

from documents import terms
from evidence import REF, question_span, supported

spec = json.loads(Path(__file__).with_name("reader-lock.json").read_text())
slot = threading.BoundedSemaphore(1)


@lru_cache(maxsize=1)
def reader():
    paths = {}
    for name, digest in spec["sha256"].items():
        local = os.getenv("DOCUGEN_MODEL_DIR")
        path = (
            Path(local) / name
            if local
            else Path(
                hf_hub_download(
                    repo_id=spec["repo"],
                    revision=spec["revision"],
                    filename=name,
                    token=False,
                )
            )
        )
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise RuntimeError("Reader checksum mismatch")
        paths[name] = str(path)
    codec = Tokenizer.from_file(paths["tokenizer.json"])
    question_codec = Tokenizer.from_file(paths["tokenizer.json"])
    question_codec.no_truncation()
    question_codec.no_padding()
    codec.enable_truncation(max_length=512, stride=64, strategy="only_second")
    codec.no_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        paths["onnx/model_quantized.onnx"], options, providers=["CPUExecutionProvider"]
    )
    return codec, question_codec, session


def extract(question, passages):
    codec, question_codec, session = reader()
    if len(question_codec.encode(question, add_special_tokens=False).ids) > 120:
        return None
    best = None
    for passage in passages:
        body = passage["body"]
        pair = codec.encode(question, body)
        for enc in [pair, *pair.overflowing]:
            mask = np.array([which == 1 for which in enc.sequence_ids])
            if not mask.any():
                continue
            inputs = {
                "input_ids": np.array([enc.ids], dtype="int64"),
                "attention_mask": np.array([enc.attention_mask], dtype="int64"),
            }
            start, end = session.run(None, inputs)
            # The first token represents "unanswerable" in SQuAD 2.
            null_score = start[0, 0] + end[0, 0]
            positions = np.flatnonzero(mask)
            for i in positions[np.argsort(start[0, positions])[-12:]]:
                j = i + int(np.argmax(end[0, i : min(i + 40, positions[-1] + 1)]))
                score = float(start[0, i] + end[0, j] - null_score)
                if score <= 0 or (best and score <= best["score"]):
                    continue
                lo, hi = enc.offsets[i][0], enc.offsets[j][1]
                quote = body[lo:hi].strip()
                if quote and len(quote) <= 400:
                    best = {
                        "chunk": str(passage["id"]),
                        "quote": quote,
                        "score": score,
                        "start": lo + len(body[lo:hi]) - len(body[lo:hi].lstrip()),
                    }
    return best


def tabular_answer(question, rows):
    """Resolve the column and row before looking up a value or doing arithmetic."""
    query = terms(question)
    headers = list(rows[0]["fields"])
    matched = [h for h in headers if terms(h) and terms(h) <= query]
    aggregate = re.search(
        r"\b(?:total|sum|across all|minimum|maximum|lowest|highest|altogether)\b",
        question,
        re.IGNORECASE,
    )
    if len(matched) > 1 and aggregate:
        matched = [
            h
            for h in matched
            if all(
                re.fullmatch(r"[+-]?\d+(?:\.\d+)?", row["fields"][h].strip())
                for row in rows
            )
        ]
    if len(matched) > 1:
        # A row label such as 'shift' can also appear in the question.
        matched = [
            h
            for h in matched
            if not any(terms(row["fields"][h]) & query for row in rows)
        ]
    if len(matched) != 1:
        return None
    column = matched[0]
    filters = [h for h in headers if h != column]
    hits = rows
    matched_filters = set()
    for header in filters:
        group = []
        for row in rows:
            tokens = terms(row["fields"][header])
            if tokens and tokens <= query:
                group.append(row["id"])
                matched_filters.update(tokens)
        if group:
            ids = set(group)
            hits = [row for row in hits if row["id"] in ids]
    if matched_filters and not hits:
        return None
    operations = {
        "sum": ({"total", "sum", "altogether"}, sum),
        "minimum": ({"minimum", "lowest", "smallest", "min"}, min),
        "maximum": ({"maximum", "highest", "largest", "max"}, max),
    }
    if re.search(r"\bacross all\b", question, re.IGNORECASE):
        query.add("sum")
    selected = [(op, func) for op, (words, func) in operations.items() if words & query]
    if len(selected) > 1:
        return None
    # Avoid including unrelated rows for an unknown filter.
    accepted = {
        "all",
        "across",
        "many",
        "much",
        "arrived",
        "number",
        "calculate",
        "combined",
        "give",
        "for",
        "there",
        "were",
        "was",
        "from",
        "show",
        "grand",
        "value",
        "row",
        "recorded",
        "find",
        "on",
        "used",
        "has",
        "with",
        "and",
        "receive",
        "received",
        "did",
        "by",
        "get",
        "per",
        "can",
        "you",
    }
    accepted.update(*(words for words, _ in operations.values()))
    accepted.update(*(terms(h) for h in headers))
    accepted.update(matched_filters)
    if query - accepted:
        return None
    if not selected:
        if len(hits) != 1 or not matched_filters:
            return None
        value = hits[0]["fields"][column].strip()
        return (value, hits[0]) if value else None
    op, func = selected[0]
    used = hits
    values = [r["fields"][column].strip() for r in used]
    if not all(re.fullmatch(r"[+-]?\d{1,15}(?:\.\d{1,8})?", v) for v in values):
        return None
    value = func(Decimal(v) for v in values)
    return format(value, "f"), {
        "location": f"{op.title()} of {column} · {len(used)} rows",
        "body": "\n".join(r["location"] + " · " + r["body"] for r in used),
    }


def answer(question, passages):
    if not passages:
        return None
    if re.match(
        r"(?i)^(?:is|are|was|were|do|does|did|can|could|has|have|will)\b", question
    ):
        # A quoted phrase cannot establish a yes/no answer.
        return None
    if "fields" in passages[0]:
        return tabular_answer(question, passages)
    ordered = sorted(passages, key=lambda row: row["id"])
    if REF.search(question.strip()):
        ref = question_span(question, ordered)
        if ref:
            return ref["quote"], next(
                p for p in ordered if str(p["id"]) == ref["chunk"]
            )
        return None
    body = "\n".join(row["body"] for row in ordered)
    topic = re.match(
        r"(?i)^(?:what|which|who)\s+(?:is |are )?(?:the )?(.+?)\s+(?:of|for|at|about)\b",
        question,
    )
    if topic:
        keywords = terms(topic[1]) - {
            "name",
            "number",
            "time",
            "date",
            "value",
            "allowed",
        }
        vocabulary = terms(body)
        if (
            keywords
            and not keywords & vocabulary
            and not any(
                len(word) >= 5 and word[:5] in {v[:5] for v in vocabulary}
                for word in keywords
            )
        ):
            return None
    with slot:
        pick = extract(question, [{"id": 0, "body": body}])
        if (
            not pick
            and 1 < len(ordered) <= 5
            and all(p["location"].startswith("Page ") for p in ordered)
        ):
            # Compare page-local spans when combined context obscures a short answer.
            local = extract(question, ordered)
            if local:
                ordered = [p for p in ordered if str(p["id"]) == local["chunk"]]
                pick = local
    if not pick:
        return None
    offset, quote = pick["start"], pick["quote"]
    for source in ordered:
        if offset < len(source["body"]):
            if source["body"].startswith(quote, offset) and supported(
                question, source["body"], quote
            ):
                # Recover a trailing noun when the reader selected its modifier.
                noun = re.match(r"(?i)^(?:what|which) (\w+) ", question)
                end = offset + len(quote)
                if noun:
                    trailing = re.match(
                        r"(?i) +" + re.escape(noun[1]) + r"\b", source["body"][end:]
                    )
                    if trailing:
                        quote += trailing[0]
                return quote, source
            return None
        offset -= len(source["body"]) + 1
    return None
