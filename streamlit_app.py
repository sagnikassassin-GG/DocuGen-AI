import hashlib
import logging
from pathlib import Path

import streamlit as st

from documents import prepare, retrieve, section_result, missing_definition
from model import answer

logger = logging.getLogger(__name__)


def download_answer(question, items):
    from analysis_tools import export

    with st.expander("Save this answer"):
        for word, extension in ((True, "docx"), (False, "pdf")):
            try:
                content = export(items, question, word)
            except Exception:
                st.info(f"Could not render {extension}. Try the other format.")
                continue
            st.download_button(
                "Download Word" if word else "Download PDF",
                content, file_name="DocuGen." + extension, on_click="ignore"
            )

st.set_page_config(
    page_title="DocuGen AI · Document reader", page_icon="📖", layout="centered"
)
st.title("DocuGen AI")
st.write("Ask a question about a document, then check the words behind the answer.")

source_type = st.radio(
    "Choose a document",
    ["Sample field guide", "Upload your own", "Compare & study"],
    horizontal=True,
)
if source_type == "Compare & study":
    st.session_state.pop("source", None)
    from studio import workspace

    workspace()
    st.stop()
st.session_state.pop("studio", None)
st.caption(
    "Choose Compare & study for multiple files, charts, summaries, study tools and exports."
)
if source_type == "Sample field guide":
    name = "Alder Reach field guide.pdf"
    data = Path(__file__).with_name("sample-guide.pdf").read_bytes()
    st.download_button(
        "Download the sample PDF",
        data,
        file_name="alder-reach-guide.pdf",
        mime="application/pdf",
    )
else:
    st.caption(
        "Use public or non-sensitive files only. The demo reads uploads on a shared "
        "server. Choose a text-based PDF (up to 50 pages), DOCX, TXT or CSV up to 3 MiB."
    )
    file = st.file_uploader(
        "Upload a document",
        type=["pdf", "docx", "txt", "csv"],
        max_upload_size=3,
        help="Choose a public or non-sensitive file. The server reads it in memory.",
    )
    if file is None:
        st.session_state.pop("source", None)
        st.stop()
    name, data = file.name, file.getvalue()

identity = (name, hashlib.sha256(data).hexdigest())
if st.session_state.get("source", {}).get("identity") != identity:
    st.session_state.pop("source", None)
    try:
        originals = []
        passages = prepare(name, data, originals=originals)
    except ValueError as exc:
        st.error(
            str(exc)
            if type(exc) is ValueError
            else "Could not read this file. Check the format and text encoding."
        )
        st.stop()
    except Exception as exc:  # noqa: BLE001 - isolate third-party file parsers at the upload boundary
        logger.warning("Document parser rejected input (%s)", type(exc).__name__)
        st.error(
            "The file could not be opened. Try an unencrypted document with readable text."
        )
        st.stop()
    st.session_state.source = {
        "identity": identity,
        "passages": passages,
        "originals": originals,
    }

source = st.session_state.source
sample = source_type == "Sample field guide"
if not sample and source["originals"]:
    st.caption(
        "Try “Show Section B” or “List all questions in Section B” to read the original text."
    )
with st.form("ask"):
    question = st.text_input(
        "Your question",
        value="Which receiving code does the guide list?" if sample else "",
        placeholder="Ask about a detail in your file",
        max_chars=350,
        key=f"question_{identity[1]}",
    )
    submit = st.form_submit_button("Find answer", type="primary")

if submit:
    source.pop("section", None)
    source.pop("result", None)
    source["section"] = section_result(question, source["originals"])
if submit and not question.strip():
    st.info("Enter a question about your file.")
elif source.get("section"):
    title, blocks, error = source["section"]
    if error:
        st.info(error)
    else:
        st.subheader(title)
        st.caption(
            "Original document text, including any instructions and answer choices."
        )
        if blocks[0][0].startswith("Page "):
            for label, lines in blocks:
                st.caption(label)
                st.text("\n".join(lines))
        else:
            st.caption(f"{blocks[0][0]} – {blocks[-1][0]}")
            st.text("\n".join(line for _, lines in blocks for line in lines))
        download_answer(title, [("\n".join(lines), name + " · " + label, "") for label, lines in blocks])
elif submit:
    candidates = retrieve(question, source["passages"])
    with st.spinner("Reading the relevant passages…"):
        try:
            result = (
                None
                if missing_definition(question, source["originals"])
                else answer(question.strip(), candidates)
            )
            source["result"] = (question, result, candidates, False)
        except Exception as exc:  # noqa: BLE001 - retain the source preview if model loading or inference fails
            logger.error("Reader failed (%s)", type(exc).__name__)
            source["result"] = (question, None, candidates, True)

if "result" in source:
    asked, result, candidates, unavailable = source["result"]
    st.text("Result for “" + asked + "”")
    if result:
        quote, passage = result
        st.subheader("Answer")
        st.text(quote)
        with st.expander(f"Source · {passage['location']}", expanded=True):
            st.text(name)
            st.text(passage["body"])
        download_answer(asked, [(quote, name + " · " + passage["location"], passage["body"])])
    else:
        if unavailable:
            st.warning(
                "The AI reader is unavailable. You can still inspect the matching passages and retry."
            )
        else:
            st.info("I couldn’t verify an answer. Try a term from your document.")
        for p in candidates[:4]:
            with st.expander(p["location"] + " · matching passage"):
                st.text(p["body"])

with st.expander("How this demo works"):
    st.write(
        "The app searches your document, then uses RoBERTa to select a quotation or decline an unsupported question. A quote can still be misleading. Check the source before relying on an answer."
    )
    st.write(
        "For CSV files, name a column and a row, or request a sum, minimum or maximum. For exam papers, try “What is question 3(b)?” to find the wording. Use a text-based file. Image scans need OCR first."
    )
    st.write(
        "This portfolio edition demonstrates document Q&A. The full Windows application also supports local Qwen3 study tools, saved conversations and private databases."
    )
