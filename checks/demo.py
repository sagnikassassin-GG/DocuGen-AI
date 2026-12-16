import io
import os
import sys
from pathlib import Path

import pymupdf
from docx import Document
from streamlit.testing.v1 import AppTest

folder = Path(__file__).resolve().parents[1]
os.chdir(folder)
sys.path.insert(0, str(folder))
checks = []


def check(test, label):
    assert test, label
    checks.append(label)
    print("PASS", label)


def ask(app, q, expect, loc):
    app.text_input[0].set_value(q)
    app.button[0].click().run()
    assert not app.exception and not app.warning, app.exception
    check(
        any(p.value == expect for p in app.text) and loc in app.expander[0].label,
        q + " / " + loc,
    )


def upload(app, name, content):
    app.file_uploader[0].upload(name, content).run()
    assert not app.exception


def clean():
    return AppTest.from_file(str(folder / "streamlit_app.py"), default_timeout=70).run()


a = clean()
check(not a.exception and len(a.text_input) == 1, "loads with a sample")
ask(a, a.text_input[0].value, "AL-170", "Page 1")
ask(a, "Where should returned crates go?", "west desk", "Page 2")
a.text_input[0].set_value("   ")
a.button[0].click().run()
check(bool(a.info) and len(a.text) == 0, "blank submission clears previous answer")
a.radio[0].set_value("Upload your own").run()
upload(a, "sample.pdf", Path("sample-guide.pdf").read_bytes())
ask(a, "Which receiving code does the guide list?", "AL-170", "Page 1")
upload(a, "visit.txt", b"The campsite is at Green Lake.")
ask(a, "Where is the campsite?", "Green Lake", "Line 1")
b = clean()
check(
    all("Green Lake" not in t.value for t in b.text) and len(b.text) == 0,
    "second session starts clean",
)
upload(a, "visit.txt", b"The campsite is at Blue Springs.")
check(len(a.text) == 0, "same filename replacement clears old answer")
ask(a, "Where is the campsite?", "Blue Springs", "Line 1")
a.text_input[0].set_value("What is the campsite fee?")
a.button[0].click().run()
check(
    bool(a.info) and not any(t.value == "Blue Springs" for t in a.text),
    "absent fact declines",
)
d = Document()
t = d.add_table(rows=3, cols=2)
for row, values in zip(
    t.rows, [("City", "Manager"), ("London", "Olivia Park"), ("Paris", "Ravi Shah")]
):
    for cell, v in zip(row.cells, values):
        cell.text = v
stream = io.BytesIO()
d.save(stream)
upload(a, "manager.docx", stream.getvalue())
ask(a, "Who is the manager for Paris?", "Ravi Shah", "Table 1, row 3")
upload(a, "records.csv", b"shift,crates\nearly,12\nmiddle,23\nlate,11")
ask(a, "How many crates arrived on the early shift?", "12", "Data row 1")
ask(a, "How many crates arrived across all shifts?", "46", "3 rows")
a.file_uploader[0].clear().run()
check(not a.text and not a.text_input, "remove upload clears display")
d = pymupdf.open()
d.new_page()
blank = d.tobytes()
locked = d.tobytes(
    encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="example", owner_pw="example2"
)
for i in range(50):
    d.new_page()
large = d.tobytes()
for name, content in [
    ("zero.txt", b""),
    ("big.txt", b"x" * (3 * 1024 * 1024 + 1)),
    ("empty.pdf", blank),
    ("locked.pdf", locked),
    ("long.pdf", large),
    ("broken.pdf", b"broken"),
    ("broken.docx", b"broken"),
    ("binary.txt", b"\0\1\2"),
    ("nonutf.txt", b"\xf0\xee"),
    ("header.csv", b"a,a\nx,y"),
    ("rows.csv", b"a,b\n1,2,3"),
    ("malformed.csv", b'a,b\n"a,1'),
    ("columns.csv", b"a, \n1,2"),
]:
    upload(a, name, content)
    check(bool(a.error) and not a.text, "reject " + name)
a.radio[0].set_value("Sample field guide").run()
ask(a, "Which receiving code does the guide list?", "AL-170", "Page 1")
print(len(checks), "interface checks")
