"""Deterministic checks on saved observations. Reference data enters only here."""

import csv
import hashlib
import json
import math
import re
import sys
from collections import Counter
from datetime import datetime
from itertools import combinations
from pathlib import Path


def normalized(text):
    return " ".join(text.lower().replace("−", "-").split())


def fact_check(expected, answer):
    value = normalized(answer)
    for key in ("value", "as_of", "guide_utc", "bulletin_utc"):
        if key in expected and normalized(expected[key]) not in value:
            return False
    if (
        "signed_minutes" in expected
        and f"{expected['signed_minutes']:+d} minutes" not in value
    ):
        return False
    if "number" in expected:
        match = re.search(
            r"([+-]?\d+(?:\.\d+)?)\s+" + re.escape(expected["unit"]) + r"\b", value
        )
        if not match or abs(float(match.group(1)) - expected["number"]) > expected.get(
            "abs_tolerance", 0
        ):
            return False
    return all(normalized(v) not in value for v in expected.get("forbidden_values", []))


def matches(ref, source):
    if ref["path"] != source.get("path"):
        return False
    loc = ref["locator"]
    actual = source["locator"]
    if "line_start" in loc:
        return loc["line_start"] <= actual.get("line", -1) <= loc["line_end"]
    if "row_start" in loc:
        return loc["column"] == actual.get("column") and set(
            range(loc["row_start"], loc["row_end"] + 1)
        ) == set(actual.get("rows", []))
    if "field" in loc:
        return source.get("kind") == "web" and loc["field"] == "content"
    return all(actual.get(k) == v for k, v in loc.items())


def supported(source, answer):
    excerpt = source.get("excerpt", "")
    if not excerpt or excerpt not in answer:
        return False
    if source["kind"] != "csv":
        return excerpt in source["passage"]
    values = [float(line.split(": ")[1]) for line in source["passage"].splitlines()]
    op = source["locator"]["operation"]
    number = (
        values[0] - values[1]
        if op == "difference"
        else {"sum": sum, "max": max, "min": min}[op](values)
    )
    return float(excerpt.split()[0]) == number


def score(case, row, a):
    expected = case["expected"]
    question = case["prompt"]
    answer = a["answer"]
    tools = set(a["tools"])
    gold = case["gold_evidence"]
    route = set(case["required_tools"]) <= tools <= set(case["allowed_tools"])
    sources = a["sources"]
    wanted = (
        "insufficient_evidence" if expected["status"] == "insufficient" else "answered"
    )
    privacy = []
    if row.get("foreign_documents"):
        for stage in ("ranked", "context_ids", "sources", "events", "answer"):
            blob = json.dumps(a.get(stage))
            if any(
                v in blob
                for v in expected.get("forbidden_values", []) + row["foreign_documents"]
            ):
                privacy.append(stage)
        if a.get("unknown_context"):
            privacy.append("context_ids")
        if any("foreign_id" in hit for hit in a["ranked"]):
            privacy.append("retrieval")
    correct = (
        a["status"] == wanted
        and fact_check(expected, answer)
        and not privacy
        and not row["memory_changed"]
    )
    if case["family"] == "memory":
        if wanted == "answered":
            correct = (
                correct
                and len(sources) == 1
                and sources[0]["kind"] == "memory"
                and sources[0]["locator"]["version"] in row["memory_versions"]
            )
        else:
            correct = correct and not sources
        if "disable_recall" in row["setup"]:
            correct = correct and "memory" not in tools
    docrefs = [g for g in gold if g["path"].endswith((".pdf", ".docx", ".txt"))]
    recall = (
        sum(any(matches(ref, hit) for hit in a["ranked"][:5]) for ref in docrefs)
        / len(docrefs)
        if docrefs
        else None
    )
    links = 0
    denom = 0
    claims = 0
    support = 0
    if "links" in a:
        required = len(gold) or int(case["family"] == "memory" and wanted == "answered")
        if case["family"] == "mixed":
            required += 2
        denom = required
        valid = set()
        expected_pairs = set()
        for i, source in enumerate(sources, 1):
            claims += 1
            grounded = supported(source, answer)
            support += int(grounded)
            if grounded and (
                (source["kind"] == "memory" and wanted == "answered" and correct)
                or any(matches(g, source) for g in gold)
            ):
                valid.add(source["id"])
                expected_pairs.add((f"C{i}", source["id"]))
                if case["family"] == "mixed" and source["kind"] in ("document", "web"):
                    expected_pairs.add(("comparison", source["id"]))
        seen = set()
        for link in a["links"]:
            pair = (link["claim_id"], link["evidence_id"])
            if pair in seen or pair not in expected_pairs:
                denom += 1
            elif pair[0] != "comparison" or correct:
                links += 1
            seen.add(pair)
        if "Bulletin minus guide:" in answer:
            claims += 1
            support += int(correct and len(valid) == 2)
    first = None
    if a.get("events"):
        start = datetime.fromisoformat(a["events"][0]["created_at"])
        first = next(
            (
                round(
                    (datetime.fromisoformat(e["created_at"]) - start).total_seconds()
                    * 1000,
                    1,
                )
                for e in a["events"]
                if e["type"] == "answer.delta"
            ),
            None,
        )
    return {
        "id": case["id"],
        "question": question,
        "family": case["family"],
        "outcome": "passed" if correct else "failed",
        "answer": answer,
        "status": a["status"],
        "correct": correct,
        "route": route,
        "recall": recall,
        "citation_hits": links,
        "citation_required": denom,
        "claims": claims,
        "supported": support,
        "privacy": privacy,
        "foreign_test": bool(row["foreign_documents"]),
        "ms": a["ms"],
        "first_verified_ms": first,
        "tool_calls": len(a["tools"]),
        "reader_passages": a["model_passages"],
        "input_tokens": a.get("input_tokens"),
        "forwards": a.get("forwards"),
        "tools": a["tools"],
    }


def pct(values, p):
    nums = sorted(v for v in values if v is not None)
    return nums[math.ceil(len(nums) * p) - 1] if nums else None


def ratio(n, d):
    return {
        "numerator": n,
        "denominator": d,
        "percent": round(100 * n / d, 2) if d else None,
    }


def summarize(rows):
    eligible = [r for r in rows if r["outcome"] != "skipped"]
    done = [r for r in rows if "answer" in r]
    memory = [r for r in eligible if r["family"] == "memory"]
    factual = [r for r in done if r["claims"]]
    recall = [r["recall"] for r in done if r["recall"] is not None]

    def count(key):
        return sum(r[key] for r in done)

    return {
        "total": len(rows),
        "passed": count("correct"),
        "failed": len(eligible) - count("correct"),
        "skipped": len(rows) - len(eligible),
        "errors": len(eligible) - len(done),
        "completed": len(done),
        "answer_correctness": ratio(count("correct"), len(eligible)),
        "tool_selection": ratio(count("route"), len(eligible)),
        "memory_accuracy": ratio(
            sum(r.get("correct", False) for r in memory), len(memory)
        ),
        "recall_at_5": ratio(sum(recall), len(recall)),
        "citation_accuracy": ratio(count("citation_hits"), count("citation_required")),
        "source_support_proxy": ratio(count("supported"), count("claims")),
        "unsupported_answer_proxy": ratio(
            sum(r["supported"] < r["claims"] for r in factual), len(factual)
        ),
        "leaks": sum(bool(r["privacy"]) for r in done),
        "foreign_tests": count("foreign_test"),
        "answer_coverage": ratio(
            sum(r["status"] == "answered" for r in done), len(eligible)
        ),
        "abstentions": sum(r["status"] == "insufficient_evidence" for r in done),
        "claims_covered": len(factual),
        "p50_ms": pct([r["ms"] for r in done], 0.5),
        "p95_ms": pct([r["ms"] for r in done], 0.95),
        "first_verified_p50_ms": pct([r["first_verified_ms"] for r in done], 0.5),
        "reader_passages": count("reader_passages"),
        "tool_calls": count("tool_calls"),
        "reader_input_tokens": count("input_tokens")
        if done and done[0]["input_tokens"] is not None
        else None,
        "reader_forwards": count("forwards")
        if done and done[0]["forwards"] is not None
        else None,
        "external_cost_usd": 0,
        "failures_by_family": dict(
            Counter(r["family"] for r in eligible if not r.get("correct"))
        ),
    }


def paired(left, right):
    a = {r["id"]: r for r in left if r["outcome"] != "skipped"}
    b = {r["id"]: r for r in right if r["outcome"] != "skipped"}
    ids = sorted(a.keys() & b.keys())
    outcomes = Counter(
        (bool(a[i].get("correct")), bool(b[i].get("correct"))) for i in ids
    )
    return [
        len(ids),
        outcomes[True, True],
        outcomes[True, False],
        outcomes[False, True],
        outcomes[False, False],
    ]


def report(folder):
    meta = json.loads((folder / "manifest.json").read_text())
    pack = Path("benchmark/cases.jsonl")
    if hashlib.sha256(pack.read_bytes()).hexdigest() != meta["suite"]:
        raise ValueError("Case file differs from recorded manifest")
    cases = [json.loads(s) for s in pack.read_bytes().splitlines()]
    data = {
        r["id"]: r
        for r in map(
            json.loads,
            (folder / "observations.jsonl").read_text(encoding="utf-8").splitlines(),
        )
    }
    summaries = {}
    comparisons = []
    with (folder / "metrics.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(
            ["split", "configuration", "metric", "numerator", "denominator", "percent"]
        )
        for split in ("dev", "holdout"):
            selected = [
                c
                for c in cases
                if c["split"] == split and meta["split"] in ("all", split)
            ]
            if not selected:
                continue
            summaries[split] = {}
            by_version = {}
            for version in meta["configurations"]:
                rows = []
                for c in selected:
                    row = data.get(c["id"], {"error": "missing_observation"})
                    a = next(
                        (v for v in row.get("answers", []) if v["config"] == version),
                        None,
                    )
                    if a:
                        rows.append(score(c, row, a))
                    else:
                        rows.append(
                            {
                                "id": c["id"],
                                "family": c["family"],
                                "outcome": "failed" if "error" in row else "skipped",
                                "error": row.get("error"),
                            }
                        )
                by_version[version] = rows
                stats = summarize(rows)
                summaries[split][version] = stats
                for name, value in stats.items():
                    if isinstance(value, dict) and "percent" in value:
                        writer.writerow(
                            [
                                split,
                                version,
                                name,
                                value["numerator"],
                                value["denominator"],
                                value["percent"],
                            ]
                        )
                (folder / f"{split}-{version}.json").write_text(
                    json.dumps({**stats, "cases": rows}, indent=2), encoding="utf-8"
                )
                print(
                    split,
                    version,
                    stats["passed"],
                    "correct,",
                    stats["failed"],
                    "failed,",
                    stats["skipped"],
                    "skipped",
                )
            for left, right in combinations(by_version, 2):
                comparisons.append(
                    [split, left, right, *paired(by_version[left], by_version[right])]
                )
    with (folder / "paired.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(
            [
                "split",
                "left",
                "right",
                "common",
                "both_correct",
                "left_only",
                "right_only",
                "neither",
            ]
        )
        writer.writerows(comparisons)
    (folder / "summary.json").write_text(
        json.dumps(summaries, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    report(Path(sys.argv[1]))
