"""Execute approved tools with durable budgets, verifiable receipts and public events."""

import hashlib
import json
import re
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from sqlalchemy import text

from backend import checkpoints, live_sources, memory, providers, vectors
from backend.csv_tool import calculate
from backend.db import engine
from backend.identity import scope
from backend.live_sources import SourceIssue
from backend.research_inputs import ResearchInputs
from backend.run_events import TERMINAL, emit


class Stopped(Exception):
    pass


@contextmanager
def transaction(owner):
    with engine(worker=True).begin() as db:
        scope(db, owner)
        yield db


def scope_run(db, p):
    if not db.scalar(
        text("""SELECT 1 FROM jobs WHERE id=:id AND lease=:lease AND state='running'
        AND lease_until>clock_timestamp() FOR SHARE"""),
        p,
    ):
        raise Stopped()
    row = (
        db.execute(
            text(
                """SELECT * FROM agent_runs WHERE owner_id=:owner_id AND id=:target FOR UPDATE"""
            ),
            p,
        )
        .mappings()
        .one_or_none()
    )
    if not row or row["status"] in TERMINAL:
        raise Stopped()
    return row


def begin(job):
    with transaction(job["owner_id"]) as db:
        run = scope_run(db, job)
        if run["started_at"] is None:
            seconds = 180 if run["options"].get("mode") == "research" else 90
            db.execute(
                text("""UPDATE agent_runs SET started_at=clock_timestamp(),deadline=clock_timestamp()
                + make_interval(secs=>:seconds),status='running' WHERE owner_id=:owner_id AND id=:target"""),
                dict(job) | {"seconds": seconds},
            )
            emit(
                db,
                job["owner_id"],
                job["target"],
                "run.started",
                {"call_limit": run["call_limit"], "seconds": seconds},
            )
        return dict(run)


def tool(job, step, name, work):
    p = dict(job) | {"step": step, "name": name}
    own, rid = p["owner_id"], p["target"]
    with transaction(own) as db:
        run = scope_run(db, p)
        remaining = (run["deadline"] - datetime.now(UTC)).total_seconds()
        if remaining <= 0:
            raise SourceIssue("time_budget_exhausted")
        previous = db.execute(
            text("""SELECT outcome,receipt FROM tool_calls WHERE owner_id=:owner_id
            AND run_id=:target AND step=:step"""),
            p,
        ).one_or_none()
        if previous:
            return previous.receipt or {"error": "previous_outcome_unknown"}
        if run["calls"] >= run["call_limit"]:
            raise SourceIssue("call_budget_exhausted")
        db.execute(
            text(
                "UPDATE agent_runs SET calls=calls+1 WHERE owner_id=:owner_id AND id=:target"
            ),
            p,
        )
        db.execute(
            text(
                """INSERT INTO tool_calls(owner_id,run_id,step,tool) VALUES (:owner_id,:target,:step,:name)"""
            ),
            p,
        )
        emit(db, own, rid, "tool.started", {"tool": name, "step": step})
    started = time.monotonic()
    try:
        receipt = work(remaining)
        outcome = "unavailable" if receipt.get("error") else "ok"
    except SourceIssue as exc:
        receipt = {"error": str(exc)}
        outcome = "unavailable"
    elapsed = round((time.monotonic() - started) * 1000)
    with transaction(own) as db:
        run = scope_run(db, p)
        if datetime.now(UTC) >= run["deadline"]:
            receipt = {"error": "time_budget_exhausted"}
            outcome = "timeout"
        db.execute(
            text("""UPDATE tool_calls SET receipt=CAST(:receipt AS jsonb),outcome=:outcome,duration_ms=:elapsed
            WHERE owner_id=:owner_id AND run_id=:target AND step=:step"""),
            p
            | {"receipt": json.dumps(receipt), "outcome": outcome, "elapsed": elapsed},
        )
        emit(
            db,
            own,
            rid,
            "tool.finished",
            {
                "tool": name,
                "step": step,
                "outcome": outcome,
                "duration_ms": elapsed,
                **({"code": receipt["error"]} if receipt.get("error") else {}),
            },
        )
    return receipt


def external(owner, name, argument, seconds):
    profile, adapter = live_sources.adapter()
    key = hashlib.sha256(
        json.dumps([profile, name, argument], sort_keys=True).encode()
    ).hexdigest()
    p = {"owner": owner, "key": key}
    with transaction(owner) as db:
        cached = db.execute(
            text(
                "SELECT source,expires_at FROM source_cache WHERE owner_id=:owner AND key=:key"
            ),
            p,
        ).one_or_none()
    if cached and datetime.now(UTC) < cached.expires_at:
        return cached.source | {"cache": "hit"}
    try:
        source = adapter(name, argument, seconds)
    except SourceIssue as exc:
        if cached:
            return cached.source | {
                "freshness": "stale",
                "cache": "fallback",
                "outage": str(exc),
            }
        raise
    ttl = timedelta(minutes=15 if name == "weather" else 60)
    with transaction(owner) as db:
        db.execute(
            text("""INSERT INTO source_cache(owner_id,key,source,expires_at) VALUES (:owner,:key,CAST(:source AS jsonb),:expires)
            ON CONFLICT(owner_id,key) DO UPDATE SET source=excluded.source,expires_at=excluded.expires_at"""),
            p | {"source": json.dumps(source), "expires": datetime.now(UTC) + ttl},
        )
    return source


def quote_offset(body, selected):
    quote = selected["quote"]
    start = selected.get("start")
    if start is None:
        start = body.find(quote)
    if start < 0 or not body.startswith(quote, start):
        raise SourceIssue("invalid_source_span")
    return start


def row_lookup(question, passages):
    """Restrict simple CSV lookups to an unambiguous row and requested column."""

    def terms(value):
        return {
            w.removesuffix("s") if len(w) > 3 and not w.endswith("ss") else w
            for w in re.findall(r"[^\W_]+", value.casefold())
        }

    if re.search(
        r"\b(sum|total|maximum|minimum|average|all|difference|combined)\b",
        question,
        re.IGNORECASE,
    ):
        return None  # Arithmetic belongs to the explicit CSV tool.
    words = terms(question)
    filler = terms(
        "what which where who when is are the how many much for at on in to from of "
        "by row was were did does number arrived received get recorded with has "
        "give me show find please tell value listed according document file"
    )
    matches = []
    for p in passages:
        fields = [entry.partition(": ") for entry in p["body"].split(" | ")]
        if p.get("locator", {}).get("start", 0) or any(
            not sep or not key for key, sep, _ in fields
        ):
            continue
        labels = set().union(*(terms(key) for key, _, _ in fields))
        for key, _, value in fields:
            if not value or not terms(key) or not terms(key) <= words:
                continue
            filters = [
                terms(label)
                for other, _, label in fields
                if other != key and terms(label) and terms(label) <= words
            ]
            if not filters or words - filler - labels - set().union(*filters):
                continue
            start = p["body"].find(key + ": " + value) + len(key) + 2
            matches.append({"chunk": str(p["id"]), "quote": value, "start": start})
            if len(matches) > 1:
                return None
    return matches[0] if len(matches) == 1 else None


def document(db, owner, ids, question, expected_model, seconds, cloud_allowed):
    params = {"owner": owner, "ids": ids}
    docs = db.execute(
        text("""SELECT id,version FROM documents WHERE owner_id=:owner AND id=ANY(:ids)
        AND state='ready' AND deleted_at IS NULL"""),
        params,
    ).all()
    ranking = vectors.search(question, owner, docs)
    if not ranking:
        return {"error": "no_matching_passage"}
    # A top-five search cannot establish that a row label is unique. Check
    # the complete active version for a single CSV, within the upload limits.
    csv_only = (
        len(docs) == 1
        and db.scalar(
            text("""SELECT mime FROM documents WHERE owner_id=:owner AND id=:doc
        AND state='ready' AND deleted_at IS NULL"""),
            {"owner": owner, "doc": docs[0].id},
        )
        == "text/csv"
    )
    rows = (
        db.execute(
            text("""SELECT c.id,c.body,c.document_id,c.ordinal,c.locator,d.mime FROM chunks c JOIN documents d
        ON (d.owner_id,d.id,d.version)=(c.owner_id,c.document_id,c.version) WHERE c.owner_id=:owner
          AND (:csv_only OR c.id=ANY(:hits)) AND d.id=ANY(:ids)
          AND d.state='ready' AND d.deleted_at IS NULL"""),
            params | {"hits": [UUID(i) for i in ranking], "csv_only": csv_only},
        )
        .mappings()
        .all()
    )
    indexed = {str(r["id"]): dict(r) for r in rows}
    passages = [indexed[i] for i in ranking if i in indexed]
    policy = memory.prefs(db, owner, lock=True)
    provider = policy["provider"]
    if providers.identifier(provider) != expected_model:
        raise SourceIssue("provider_changed")
    if provider == "openai" and not (cloud_allowed and policy["private_cloud_consent"]):
        raise SourceIssue("private_cloud_consent_required")
    selected = None
    if passages:
        if all(p["mime"] == "text/csv" for p in passages):
            if csv_only:
                selected = row_lookup(question, indexed.values())
                if selected and selected["chunk"] not in ranking:
                    passages.append(indexed[selected["chunk"]])
        else:
            selected = providers.select_span(provider, question, passages, seconds)
    trace = {"ranked": ranking, "context_ids": [str(p["id"]) for p in passages]}
    if not selected:
        return {"error": "insufficient_evidence", **trace}
    row = indexed[selected["chunk"]]
    lo = quote_offset(row["body"], selected)
    return {
        **trace,
        "kind": "document",
        "chunk": selected["chunk"],
        "doc": str(row["document_id"]),
        "lo": lo,
        "hi": lo + len(selected["quote"]),
    }


class PlanState(TypedDict, total=False):
    run_id: str
    pending: list[str]
    receipts: dict
    repair: bool


def execute(db, job, run):
    owner = job["owner_id"]
    stored = dict(run["options"])
    submitted = stored.pop("submission_policy", {})
    opts = ResearchInputs.model_validate(stored).model_dump(mode="json")
    public = opts.get("public_query") if opts.get("allow_web") else None
    weather = opts.get("weather") if opts.get("allow_web") else None
    calc = opts.get("csv")
    ids = [i for i in run["document_ids"] if not calc or str(i) != calc["document_id"]]
    mixed = bool(public and ids)
    question = run["question"]
    comparison = bool(
        mixed
        and re.search(r"(cutoff|deliver|closing|deadline)", question, re.IGNORECASE)
    )

    def public_tool(name, argument, remaining):
        if (
            not submitted.get("web_enabled", True)
            or not memory.prefs(db, owner, lock=True)["web_enabled"]
        ):
            return {"error": "web_disabled"}
        return external(owner, name, argument, remaining)

    memory_allowed = (
        opts["recall_memory"]
        and submitted.get("memory_enabled", True)
        and memory.prefs(db, owner)["memory_enabled"]
    )

    def route(state):
        plan = []
        if ids or opts["search_library"]:
            plan.append("document")
        if memory_allowed:
            plan.append("memory")
        if calc:
            plan.append("csv")
        if public:
            plan.append("web")
        if weather:
            plan.append("weather")
        return {"pending": plan, "receipts": {}, "repair": False}

    def gather(state):
        name, *rest = state["pending"]
        if name == "document":
            q = "What is the stated delivery cutoff time?" if comparison else question
            if state["repair"]:
                q = " ".join(re.findall(r"[\w:-]+", q))[:350]
            work = lambda remaining: document(
                db,
                owner,
                ids,
                q,
                run["model"],
                remaining,
                submitted.get("private_cloud_consent", False),
            )
        elif name == "memory":
            work = lambda _: (
                memory.recall(db, owner, question)
                if submitted.get("memory_enabled", True)
                else {"error": "memory_disabled"}
            )
        elif name == "csv":
            work = lambda _: calculate(db, owner, calc)
        elif name == "web":
            work = lambda remaining: public_tool(name, {"query": public}, remaining)
        else:
            work = lambda remaining: public_tool(name, weather, remaining)
        step = name + (".repair" if state["repair"] and name == "document" else "")
        receipt = tool(job, step, name, work)
        return {
            "pending": rest,
            "receipts": state["receipts"]
            | {name: {"step": step, "error": receipt.get("error")}},
        }

    def check(state):
        retry = (
            state["receipts"].get("document", {}).get("error")
            == "insufficient_evidence"
            and not state["repair"]
        )
        return {
            "pending": ["document"] if retry else [],
            "repair": retry or state["repair"],
        }

    flow = StateGraph(PlanState)
    flow.add_node("route", route)
    flow.add_node("gather", gather)
    flow.add_node("verify", check)
    flow.add_edge(START, "route")
    flow.add_conditional_edges(
        "route", lambda s: "gather" if s["pending"] else "verify"
    )
    flow.add_conditional_edges(
        "gather", lambda s: "gather" if s["pending"] else "verify"
    )
    flow.add_conditional_edges("verify", lambda s: "gather" if s["pending"] else END)
    out = checkpoints.resume(flow, db, job, run)
    if not out:
        raise Stopped()
    receipts = {}
    if opts["recall_memory"] and not memory_allowed:
        receipts["memory"] = {"error": "memory_disabled"}
    for name, ref in out["receipts"].items():
        value = db.scalar(
            text(
                "SELECT receipt FROM tool_calls WHERE owner_id=:owner_id AND run_id=:target AND step=:step"
            ),
            dict(job) | ref,
        )
        receipts[name] = value or {"error": "previous_outcome_unknown"}
    return receipts, comparison


def verified_claim(db, job, run, source):
    name = source["kind"]
    p = dict(job)
    if name == "memory":
        row = memory.resolve(db, job["owner_id"], source)
        if not row:
            return None
        return (
            f"From your approved memory ({row['label']}): {row['value']}",
            row["value"],
            None,
            source,
        )
    if name in ("document", "csv"):
        row = db.execute(
            text("""SELECT c.body,d.filename,d.sha256 FROM chunks c JOIN documents d
            ON (d.owner_id,d.id,d.version)=(c.owner_id,c.document_id,c.version) WHERE c.owner_id=:owner_id
            AND c.id=:chunk AND d.id=:doc AND d.id=ANY(:allowed) AND d.deleted_at IS NULL AND d.state='ready' FOR SHARE OF d"""),
            p
            | {
                "chunk": UUID(source["chunk"]),
                "doc": UUID(source["doc"]),
                "allowed": run["document_ids"],
            },
        ).one_or_none()
        if not row:
            return None
        if name == "document":
            excerpt = row.body[source["lo"] : source["hi"]]
            if row.body[source["hi"] :].startswith(" UTC"):
                excerpt += " UTC"
            if not excerpt:
                return None
            return excerpt, excerpt, source["chunk"], None
        if row.sha256 != source["source_hash"]:
            return None
        vals = source["operands"]
        passage = "\n".join(
            f"Row {i}: {v}"
            for i, v in zip(source["locator"]["rows"], vals, strict=True)
        )
        return (
            source["excerpt"],
            source["excerpt"],
            source["chunk"],
            source | {"passage": passage},
        )
    if name not in ("weather", "web") or not source.get("excerpt"):
        return None
    stamp = source.get("published_at") or source["retrieved_at"]
    label = {
        "replay": "Recorded replay",
        "stale": "Historical source",
        "live": "Live source",
    }[source["freshness"]]
    return (
        f"{label} ({stamp}): {source['excerpt']}",
        source["excerpt"],
        None,
        source | {"passage": source["excerpt"]},
    )


TIME = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?:\s*UTC)?(?!\d)", re.IGNORECASE)


def finish(db, job, run, receipts, comparison):
    params = dict(job)
    locked = scope_run(db, params)
    if datetime.now(UTC) >= locked["deadline"]:
        raise SourceIssue("time_budget_exhausted")
    claims = []
    citations = []
    facts = {}
    citation_by_tool = {}
    issues = {}
    for tool_name, source in receipts.items():
        if source.get("error"):
            issues[tool_name] = source["error"]
            continue
        verified = verified_claim(db, job, run, source)
        if not verified:
            issues[tool_name] = "source_unavailable"
            continue
        line, excerpt, chunk, meta = verified
        eid = db.scalar(
            text("""INSERT INTO evidence(owner_id,run_id,chunk_id,excerpt,source)
            VALUES (:owner_id,:target,:chunk,:excerpt,CAST(:source AS jsonb)) RETURNING id"""),
            params
            | {
                "chunk": UUID(chunk) if chunk else None,
                "excerpt": "" if tool_name == "memory" else excerpt,
                "source": json.dumps(meta) if meta else None,
            },
        )
        index = str(len(citations) + 1)
        citations.append(
            {"id": index, "claim_id": "C" + index, "evidence_id": str(eid)}
        )
        citation_by_tool[tool_name] = citations[-1]
        claims.append(line)
        facts[tool_name] = excerpt
        if source.get("outage"):
            issues[tool_name] = source["outage"]
        if source.get("freshness") == "stale":
            issues[tool_name] = "stale_source"
    if (
        comparison
        and "web" not in issues
        and all(k in facts for k in ("document", "web"))
    ):
        old, new = (TIME.findall(facts[k]) for k in ("document", "web"))
        if (
            len(old) == len(new) == 1
            and "UTC" in facts["web"]
            and "UTC" in facts["document"]
        ):
            minutes = lambda t: int(t[0]) * 60 + int(t[1])
            change = minutes(new[0]) - minutes(old[0])
            claims.append(f"Bulletin minus guide: {change:+d} minutes.")
            for name in ("document", "web"):
                citations.append(citation_by_tool[name] | {"claim_id": "comparison"})
    status = (
        ("partial" if issues else "answered") if claims else "insufficient_evidence"
    )
    answer = (
        "\n\n".join(claims)
        if claims
        else "I could not verify an answer from the selected sources."
    )
    if issues:
        answer += (
            "\n\n"
            + "; ".join(f"{k}: {v.replace('_', ' ')}" for k, v in issues.items())
            + "."
        )
    result = {
        "status": status,
        "answer": answer,
        "answer_markdown": answer,
        "citations": citations,
        "issues": issues,
    }
    db.execute(
        text("""INSERT INTO messages(owner_id,conversation_id,role,content,run_id)
        VALUES(:owner_id,:thread,'assistant',:answer,:target)"""),
        params | {"thread": run["conversation_id"], "answer": answer},
    )
    db.execute(
        text("""UPDATE agent_runs SET status='completed',finished_at=clock_timestamp(),result=CAST(:result AS jsonb)
        WHERE owner_id=:owner_id AND id=:target"""),
        params | {"result": json.dumps(result)},
    )
    # Clients fetch authorized source text from the preview route; events carry IDs only.
    for eid in dict.fromkeys(c["evidence_id"] for c in citations):
        emit(db, job["owner_id"], job["target"], "citation.ready", {"evidence_id": eid})
    emit(db, job["owner_id"], job["target"], "answer.delta", {"text": answer})
    emit(db, job["owner_id"], job["target"], "run.completed", {"status": status})


def answer(db, job):
    try:
        run = begin(job)
        receipts, comparison = execute(db, job, run)
        finish(db, job, run, receipts, comparison)
    except Stopped:
        return
    except SourceIssue as exc:
        try:
            scope_run(db, job)
        except Stopped:
            return
        db.execute(
            text("""UPDATE agent_runs SET status='failed',finished_at=clock_timestamp(),
            result=jsonb_build_object('error',CAST(:code AS text)) WHERE id=:target AND owner_id=:owner_id"""),
            dict(job) | {"code": str(exc)},
        )
        emit(db, job["owner_id"], job["target"], "run.failed", {"code": str(exc)})
