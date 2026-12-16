"""Local extractive document-answer graph, with an exact-source verification step."""

import re
from contextvars import ContextVar
from functools import lru_cache
from typing import TypedDict

import numpy as np
import onnxruntime as ort
from langgraph.graph import END, START, StateGraph
from tokenizers import Tokenizer

from backend.evidence import REF, question_span, supported
from backend.passages import model_dir, model_manifest

reader_usage: ContextVar[dict | None] = ContextVar("reader_usage", default=None)
separate_passages = ContextVar("separate_passages", default=False)


def model_id():
    spec = model_manifest()["reader"]
    return spec["repo"] + "@" + spec["revision"]


@lru_cache
def reader():
    path = model_dir("reader")
    codec = Tokenizer.from_file(str(path / "tokenizer.json"))
    question_codec = Tokenizer.from_file(str(path / "tokenizer.json"))
    question_codec.no_truncation()
    question_codec.no_padding()
    codec.enable_truncation(max_length=512, stride=64, strategy="only_second")
    codec.no_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        str(path / "onnx/model_quantized.onnx"),
        sess_options=options,
        providers=["CPUExecutionProvider"],
    )
    return codec, question_codec, session


def probabilities(values, mask):
    values = np.where(mask, values, -1e9)
    ex = np.exp(values - values.max())
    return ex / ex.sum()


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
            usage = reader_usage.get()
            if usage is not None:
                usage["forwards"] += 1
                usage["input_tokens"] += len(enc.ids)
            start, end = session.run(None, inputs)
            pstart, pend = probabilities(start[0], mask), probabilities(end[0], mask)
            for i in np.argsort(pstart)[-8:]:
                if not mask[i]:
                    continue
                j = i + int(np.argmax(pend[i : i + 40]))
                if not mask[j]:
                    continue
                score = float(pstart[i] * pend[j])
                if score < 0.08 or (best and score <= best["score"]):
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


class AnswerState(TypedDict, total=False):
    question: str
    passages: list
    candidate: dict | None
    verified: dict | None


PRICE_QUESTION = re.compile(
    r"\b(fee|cost|price|charge|deposit|rate|fare|how much)\b", re.IGNORECASE
)
PRICE_VALUE = re.compile(
    r"(?:[$£€₹¥]\s*\d|\b\d+(?:\.\d+)?\s*(?:usd|gbp|eur|inr|dollars?|pounds?|euros?|rupees?)\b|\b(?:free|no charge|no fee)\b)",
    re.IGNORECASE,
)
TIME_QUESTION = re.compile(
    r"\b(what time|cutoff|closing time|opening time)\b", re.IGNORECASE
)
TIME_VALUE = re.compile(
    r"\b(?:[01]?\d|2[0-3]):[0-5]\d\b|\b\d{1,2}\s*(?:am|pm)\b|\b(?:noon|midnight)\b",
    re.IGNORECASE,
)


def contextual_span(question, passages):
    """Score short units together, then map each exact span back to its source."""
    groups = {}
    for passage in passages:
        groups.setdefault(passage.get("document_id", passage["id"]), []).append(passage)
    candidates = []
    for rows in groups.values():
        ordered = sorted(rows, key=lambda r: r.get("ordinal", 0))
        if REF.search(question.strip()):
            selected = question_span(question, ordered)
            if selected:
                candidates.append(selected)
            continue
        body = "\n".join(r["body"] for r in ordered)
        query = question
        if PRICE_QUESTION.search(question) and not PRICE_VALUE.search(body):
            continue
        if TIME_QUESTION.search(question) and TIME_VALUE.search(body):
            query = "What time? " + question
        pick = extract(query, [{"id": ordered[0]["id"], "body": body}])
        if not pick:
            continue
        quote = pick["quote"]
        if PRICE_QUESTION.search(question) and not PRICE_VALUE.search(quote):
            continue
        if TIME_QUESTION.search(question) and not TIME_VALUE.search(quote):
            continue
        # The same phrase may occur in unrelated paragraphs. Preserve the
        # reader's actual character position, including the join separators.
        offset = pick["start"]
        for row in ordered:
            if offset < len(row["body"]):
                if row["body"].startswith(quote, offset) and supported(
                    question, row["body"], quote
                ):
                    chosen = pick | {"chunk": str(row["id"]), "start": offset}
                    candidates.append(
                        prefer_matching_context(question, ordered, chosen)
                    )
                break
            offset -= len(row["body"]) + 1
    return max(candidates, key=lambda item: item["score"], default=None)


def prefer_matching_context(question, passages, chosen):
    """Disambiguate identical quotes when one surrounding line names the queried subject."""

    def keywords(value):
        stop = {
            "what",
            "where",
            "when",
            "which",
            "would",
            "could",
            "should",
            "this",
            "that",
            "from",
            "with",
            "does",
            "have",
            "about",
            "there",
            "they",
            "their",
        }
        return {
            word.removesuffix("s")
            for word in re.findall(r"\w{4,}", value.casefold())
            if word not in stop
        }

    quote = chosen["quote"]
    focus = keywords(question) - keywords(quote)
    if not focus:
        return chosen
    positions = []
    for passage in passages:
        body = passage["body"]
        for occurrence in re.finditer(re.escape(quote), body):
            lo = occurrence.start()
            hi = occurrence.end()
            if (lo and body[lo - 1].isalnum()) or (
                hi < len(body) and body[hi].isalnum()
            ):
                continue
            context = (
                body[max(0, lo - 150) : lo].split("\n")[-1]
                + " "
                + body[hi : hi + 150].split("\n")[0]
            )
            positions.append((len(focus & keywords(context)), str(passage["id"]), lo))
    if len(positions) < 2:
        return chosen
    positions.sort(reverse=True)
    best, chunk, start = positions[0]
    if best > 0 and positions[1][0] == 0:
        return chosen | {"chunk": chunk, "start": start}
    return chosen


def draft(state):
    select = extract if separate_passages.get() else contextual_span
    return {"candidate": select(state["question"], state["passages"])}


def verify(state):
    candidate = state["candidate"]
    if candidate:
        for passage in state["passages"]:
            if (
                str(passage["id"]) == candidate["chunk"]
                and candidate["quote"] in passage["body"]
            ):
                return {"verified": candidate}
    return {"verified": None}


@lru_cache
def graph():
    flow = StateGraph(AnswerState)
    flow.add_node("read", draft)
    flow.add_node("verify_source_span", verify)
    flow.add_edge(START, "read")
    flow.add_edge("read", "verify_source_span")
    flow.add_edge("verify_source_span", END)
    return flow.compile()
