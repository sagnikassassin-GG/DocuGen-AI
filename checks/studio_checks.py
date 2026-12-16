"""Run with the two optional 2024 Apple and Alphabet release PDF paths, in that order."""

import io
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pymupdf
from docx import Document
from streamlit.testing.v1 import AppTest

paths = [Path(v).resolve() for v in sys.argv[1:]]
folder = Path(__file__).resolve().parents[1]
os.chdir(folder)
sys.path.insert(0, str(folder))
from analysis_tools import calc, compare, export, grid, highlights, load
from intelligence import ServiceError, checked, listen, speak, transcribe
from studio import DEMO, scan, study, translated, respond

docs = [load(n, d) for n, d in DEMO]
paper = load(
    "science.txt",
    b"Section B\nQ.3 Define thermal conductivity.\nSection C\nQ.4 Define rain.",
)
parts, _, _ = respond(
    [paper],
    "Ask or compare",
    "find all questions is section B",
    [],
    "",
    False,
    "English",
)
assert (
    len(parts) == 1
    and "thermal conductivity" in parts[0][0]
    and "rain" not in parts[0][0]
)
with patch("intelligence.requests.post") as post:
    response = post.return_value
    response.status_code = 200
    response.json.return_value = {
        "choices": [
            {"finish_reason": "stop", "message": {"content": "draft transcription"}}
        ]
    }
    assert transcribe("test", b"png") == "draft transcription"
    assert "data:image/png" in str(post.call_args.kwargs["json"])
    response.json.return_value = {"text": "question"}
    assert listen("test", b"wave") == "question"
    response.content = b"mp3"
    assert speak("test", "read me") == b"mp3"
    response.status_code = 401
    try:
        speak("test", "read me")
    except ServiceError:
        pass
    else:
        raise AssertionError("access denied")
assert list(compare(docs)[1].values()) == [25, 5]
assert calc("(125-100)/100*100") == "25.00"
for bad in ["2**100000", "1/0", "sum(42)", "-1//2", "2**2**12"]:
    try:
        calc(bad)
    except ValueError:
        pass
    else:
        raise AssertionError(bad)
for changed in [
    b"Quarter ended\n2023 2024\nRevenue 100 200",
    b"Year ended\n2023 2024\nRevenue 0 200",
    b"Year ended\n2023 2024\nRevenue 100 200\nRevenue 100 300",
]:
    try:
        compare([load("x.txt", changed)])
    except ValueError:
        pass
    else:
        raise AssertionError(changed)
assert grid("table.csv", b"City,Units\nParis,42", 1, "text")[1] == ["Paris", "42"]
d = Document()
t = d.add_table(rows=2, cols=3)
t.cell(0, 0).merge(t.cell(0, 1)).text = "Revenue"
t.cell(1, 0).text = "2024"
f = io.BytesIO()
d.save(f)
assert grid("x.docx", f.getvalue(), 1, "lines")[0][:2] == ["Revenue", "Revenue"]
for q in ["পানি", "पानी", "lumière"]:
    assert highlights([load("x.txt", ("Example " + q + " 15").encode())], q)
assert study("MCQs", docs)
assert study("Flashcards", docs)
assert study("Interview questions", docs)
items, chart = compare(docs)
assert (
    "25.00%" in Document(io.BytesIO(export(items, "Report", True))).paragraphs[2].text
)
with pymupdf.open(stream=export(items, "Report", False), filetype="pdf") as pdf:
    assert "25.00%" in pdf[0].get_text()
refs = {"S1": ("file p1", "The annual figure is 45.")}
for false in [
    '{"items":[{"text":"45","id":"S1","quote":"annual figure is 90"}]}',
    '{"items":[{"text":"90","id":"S1","quote":"annual figure is 45"}]}',
]:
    with patch("intelligence.generate", return_value=false):
        try:
            checked("test", "Summary", "", refs, [], "English")
        except ServiceError:
            pass
        else:
            raise AssertionError(false)
with patch("studio.generate", return_value="missing digits"):
    try:
        translated(docs, "Hindi", "test")
    except ServiceError:
        pass
    else:
        raise AssertionError("numeric translation")
a = AppTest.from_file(str(folder / "streamlit_app.py"), default_timeout=45).run()
a.radio[0].set_value("Compare & study").run()


def run():
    next(b for b in a.button if b.label in ("Run", "Ask")).click().run()
    assert not a.exception and not a.error, [e.value for e in a.error]


run()
assert any("25.00%" in p.value for p in a.text)
a.selectbox[0].set_value("Ask or compare").run()
a.text_input[-1].set_value("Which grew faster?")
run()
assert any("20.00 percentage" in p.value for p in a.text)
for mode in ("Summary", "Revision notes", "MCQs", "Interview questions", "Flashcards"):
    a.selectbox[0].set_value(mode).run()
    run()
    assert a.session_state["studio"]["history"][-1]["task"] == mode
a.file_uploader[0].upload("table.csv", b"City,Units\nParis,42\nDelhi,43").run()
assert not a.session_state["studio"]["history"]
a.selectbox[0].set_value("Tables & charts").run()
a.multiselect[-1].set_value([2, 3]).run()
assert any("Sum 85" in t.value for t in a.text), a.error
print(
    "PASS offline calculations, input rejection, citations, Indic search, study tools, exports, history and charts"
)
if paths:
    docs = [
        load(n, p.read_bytes()) for n, p in zip(["Apple.pdf", "Alphabet.pdf"], paths)
    ]
    items, chart = compare(docs)
    assert list(chart.values()) == [13.87, 2.02]
    assert "Services +10,969" in items[1][0] and "Products -3,219" in items[1][0]
    assert "11.84" in items[-1][0]
    assert scan("a.pdf", paths[0].read_bytes(), 1).startswith(b"\x89PNG")
    a.file_uploader[0].set_value(
        [
            (name, p.read_bytes(), "application/pdf")
            for name, p in zip(["Apple.pdf", "Alphabet.pdf"], paths)
        ]
    ).run()
    a.selectbox[0].set_value("Ask or compare").run()
    a.text_input[-1].set_value(
        "Compare the revenue growth of both companies, explain the differences and provide supporting page references."
    )
    run()
    assert a.session_state["studio"]["history"][-1]["chart"] == chart, (
        list(a.session_state["studio"]["cache"]),
        a.session_state["studio"]["history"][-1]["chart"],
        chart,
    )
    print(
        "PASS Apple and Alphabet FY2024 reports with opposite year orders, components and interview prompt"
    )
