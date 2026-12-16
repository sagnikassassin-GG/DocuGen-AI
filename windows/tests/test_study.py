from uuid import uuid4

import pytest
from fastapi import HTTPException, Response
from pydantic import ValidationError

from backend import study


def test_reassemble_and_find():
    rows = [
        {"locator": {"page": 1, "start": 0, "end": 7}, "body": "red fox"},
        {"locator": {"page": 1, "start": 4, "end": 13}, "body": "fox leaps"},
        {"locator": {"page": 2, "start": 0, "end": 5}, "body": "green"},
    ]
    pages = study.units(rows)
    assert pages[0]["text"] == "red fox leaps"
    assert (
        study.rank(list(study.excerpts(pages)), "Where is green?")[0]["location"]
        == "Page 2"
    )
    assert not study.rank(pages, "unmentioned")


def test_multipart():
    pages = [
        {
            "location": "Page 2",
            "text": "SECTION – B\nQ.3. Answer briefly\n(a) Why is the sky blue?\n(b) Define energy.\nQ.4. Read this story\n(a) Some text\n(i) Where is it?\n(ii) What happened?",
        }
    ]
    items = study.questions(pages)
    assert [r["label"] for r in items] == ["Q3(a)", "Q3(b)", "Q4(a)(i)", "Q4(a)(ii)"]
    assert study.rank(items, "What is question 3(b)?")[0]["text"] == "Define energy."
    assert study.rank(items, "where is the question about energy?")[0]["section"] == "B"
    assert items[3]["context"] == "Some text"
    assert study.rank(items, "Q4(a)(ii)") == [items[3]]
    assert study.rank(items, "Question 12") == []
    assert study.rank(items, "Some text") == items[2:]


def test_options_are_attached():
    rows = study.questions(
        [
            {
                "location": "Line 1",
                "text": "1. Which color?\n(a) Blue\n(b) Green\n2. Define light.",
            }
        ]
    )
    assert len(rows) == 2
    assert "(b) Green" in rows[0]["text"]


def test_invalid_requests():
    with pytest.raises(ValidationError):
        study.StudyRequest(mode="solve", item=-1)
    with pytest.raises(ValidationError):
        study.StudyRequest(mode="solve", owner=str(uuid4()))
    with pytest.raises(HTTPException) as e:
        study.study(study.StudyRequest(mode="summary"), None, Response())
    assert e.value.status_code == 422


def test_version_change_prevents_solving(monkeypatch):
    monkeypatch.setattr(study, "load", lambda *_: (2, []))
    with pytest.raises(HTTPException) as e:
        study.study(
            study.StudyRequest(mode="solve", item=0, document_id=uuid4(), version=1),
            None,
            Response(),
        )
    assert e.value.status_code == 409
