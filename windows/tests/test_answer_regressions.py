import pytest
from docx import Document

from backend import passages, reader, study
from backend.evidence import question_span, supported
from backend.live_sources import SourceIssue
from backend.research_runtime import quote_offset, row_lookup


def test_word_table_labels(tmp_path):
    doc = Document()
    table = doc.add_table(rows=2, cols=2)
    for row, values in zip(
        table.rows, [("City", "Manager"), ("Paris", "Ravi Shah")], strict=True
    ):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    path = tmp_path / "staff.docx"
    doc.save(path)
    loc, body = list(passages.source_units(path, ".docx"))[-1]
    assert loc == {"table": 1, "row": 2}
    assert body == "City: Paris | Manager: Ravi Shah"
    assert (
        study.units([{"locator": loc, "body": body}])[0]["location"] == "Table 1, row 2"
    )


def test_csv_value_and_row_are_bound():
    rows = [
        {"id": "a", "body": "shift: early | crates: 12"},
        {"id": "b", "body": "shift: late | crates: 11"},
    ]
    answer = row_lookup("How many crates in the early shift?", rows)
    assert answer["quote"] == "12"
    assert answer["chunk"] == "a"
    assert row_lookup("What is the total number of crates?", rows) is None
    assert row_lookup("How many crates in the night shift?", rows) is None
    assert row_lookup("How many crates in the early shift?", rows + rows) is None


def test_repeated_quote_offset_inside_chunk():
    text = "First at 14:00 or second at 14:00"
    pos = text.rindex("14:00")
    assert quote_offset(text, {"quote": "14:00", "start": pos}) == pos
    with pytest.raises(SourceIssue):
        quote_offset(text, {"quote": "14:00", "start": 8})


def test_csv_requires_all_filters():
    rows = [
        {"id": "a", "body": "city: Paris | shift: early | crates: 12"},
        {"id": "b", "body": "city: London | shift: late | crates: 9"},
        {"id": "c", "body": "city: London | shift: early | crates: 7"},
    ]
    assert row_lookup("How many crates in Berlin on the early shift?", rows) is None
    assert row_lookup("How many crates in Paris on the late shift?", rows) is None
    assert (
        row_lookup("How many crates in Paris on the early shift?", rows)["quote"]
        == "12"
    )
    assert (
        row_lookup("How many crates in London on the early shift?", rows)["quote"]
        == "7"
    )
    assert row_lookup("How many crates on the early shift?", rows) is None


def test_source_subject_breaks_repeated_quote_tie():
    paragraphs = [
        {"id": 1, "body": "Coordinator: Team Iris."},
        {"id": 2, "body": "Broken labels are checked by Team Iris."},
    ]
    choice = {"chunk": "1", "start": 13, "quote": "Team Iris"}
    assert (
        reader.prefer_matching_context("Who checks each label?", paragraphs, choice)[
            "chunk"
        ]
        == "2"
    )
    assert (
        reader.prefer_matching_context("Who is responsible?", paragraphs, choice)
        == choice
    )


def test_exam_location_and_options():
    rows = [
        {"id": "a", "body": "Q.3. Answer briefly\n(a) Define heat.\n(b) Define cold."}
    ]
    span = question_span("What is question 3(b)?", rows)
    assert span["quote"] == "Define cold."
    assert rows[0]["body"][span["start"] :] == span["quote"]
    assert question_span("Question 3(c)", rows) is None
    assert not supported("Which gas?", "Q.1. Which gas?\n(a) Air (b) Hydrogen", "Air")
    assert not supported("What is the phone number?", "Call Team Iris.", "Team Iris")


def test_price_evidence_belongs_to_the_requested_group():
    text = "Children aged 5 or younger travel free. Adults pay $12."
    assert not supported("What is the fare for an adult?", text, "travel free")
    assert supported("What is the adult fare?", text, "$12")
    assert supported("How much is a child ticket?", text, "free")
    assert not supported("What is the student fare?", text, "$12")
    assert not supported("What is the member fee?", "Non-members pay $5.", "$5")
    assert supported("What is the fee?", "Parking costs $10.", "$10")
