import hashlib
import logging
from pathlib import Path

import streamlit as st

from documents import prepare, retrieve
from model import answer

logger = logging.getLogger(__name__)

st.set_page_config(
    page_title="DocuGen AI · Document reader", page_icon="📖", layout="centered"
)
st.title("DocuGen AI")
st.write("Ask a question about a document, then check the words behind the answer.")

source_type = st.radio(
    "Choose a document", ["Sample field guide", "Upload your own"], horizontal=True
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
        passages = prepare(name, data)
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
    st.session_state.source = {"identity": identity, "passages": passages}

source = st.session_state.source
sample = source_type == "Sample field guide"
with st.form("ask"):
    question = st.text_input(
        "Your question",
        value="Which receiving code does the guide list?" if sample else "",
        placeholder="Ask about a detail in your file",
        max_chars=350,
        key=f"question_{identity[1]}",
    )
    submit = st.form_submit_button("Find answer", type="primary")

if submit and not question.strip():
    source.pop("result", None)
    st.info("Enter a question about your file.")
elif submit:
    source.pop("result", None)
    candidates = retrieve(question, source["passages"])
    with st.spinner("Reading the relevant passages…"):
        try:
            result = answer(question.strip(), candidates)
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
