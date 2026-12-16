"""Scoring boundaries and request translation for the fixed suite."""

import json
from pathlib import Path
from shutil import copyfile

from evaluation.run import inputs, verify
from evaluation.score import fact_check, matches, paired, ratio, report


def test_manifest_and_source_translation():
    assert verify()["case_count"] == 200
    name = "fixtures/S01/ledger.csv"
    request = inputs(
        "How many more crates for the middle shift than the early shift? Give the signed difference.",
        {name: "test"},
        None,
        [name],
    )
    assert request["csv"]["operation"] == "difference" and request["csv"]["rows"] == [
        2,
        1,
    ]
    assert inputs("Find a dispatch phrase", {}, None, [])["search_library"]


def test_scoring_units_signs_and_locator():
    assert fact_check({"number": 14, "unit": "crates"}, "14 crates")
    assert not fact_check({"number": 14, "unit": "crates"}, "14 items")
    assert not fact_check({"signed_minutes": 25}, "-25 minutes")
    assert fact_check({"signed_minutes": -25}, "−25 minutes")
    assert ratio(0, 0)["percent"] is None
    assert matches(
        {
            "path": "ledger",
            "locator": {"row_start": 1, "row_end": 2, "column": "count"},
        },
        {"path": "ledger", "locator": {"rows": [2, 1], "column": "count"}},
    )


def test_pairs_intersect_supported_ids_and_keep_failures():
    ok = {"id": "A", "outcome": "passed", "correct": True}
    failed = {"id": "A", "outcome": "failed"}
    skipped = {"id": "B", "outcome": "skipped"}
    assert paired([ok, skipped], [dict(ok, id="B"), failed]) == [1, 0, 1, 0, 0]


def test_repeated_span_keeps_selected_paragraph(monkeypatch):
    from backend import reader

    def select(question, passages):
        return {
            "start": passages[0]["body"].rindex("East"),
            "quote": "East",
            "score": 0.99,
        }

    monkeypatch.setattr(reader, "extract", select)
    rows = [
        {"document_id": "d", "ordinal": 2, "id": "last", "body": "Handled by East."},
        {"document_id": "d", "ordinal": 1, "id": "first", "body": "East road."},
    ]
    match = reader.contextual_span("Who handles this?", rows)
    assert (match["chunk"], match["start"]) == ("last", 11)


def test_model_only_sees_just_question(monkeypatch):
    from evaluation import run

    def fake(provider, messages, seconds):
        assert provider == "ollama" and seconds <= 20
        assert len(messages) == 2 and messages[1] == {
            "role": "user",
            "content": "Which desk?",
        }
        return {"content": "INSUFFICIENT"}

    monkeypatch.setattr(run.providers, "generate", fake)
    response = run.model_only("Which desk?")
    assert response["status"] == "insufficient_evidence"
    assert response["ranked"] == response["tools"] == response["sources"] == []


def test_bundled_reports_are_reproducible(tmp_path):
    expected = {
        json.loads(line)["id"]
        for line in Path("benchmark/cases.jsonl").read_bytes().splitlines()
    }
    for run in ("release", "followup", "context"):
        source = Path("docs/evidence") / f"replay-{run}"
        regenerated = tmp_path / run
        regenerated.mkdir()
        for name in ("manifest.json", "observations.jsonl"):
            copyfile(source / name, regenerated / name)
        rows = [
            json.loads(line)
            for line in (regenerated / "observations.jsonl").read_bytes().splitlines()
        ]
        assert len(rows) == len(expected) == 200
        assert {row["id"] for row in rows} == expected
        report(regenerated)
        for path in regenerated.iterdir():
            if path.name in ("observations.jsonl", "manifest.json"):
                continue
            assert path.read_text(encoding="utf8") == (source / path.name).read_text(
                encoding="utf8"
            ), path.name
