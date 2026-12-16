# DocuGen AI

Ask a question about a document and check the passage that supports the answer. DocuGen AI includes a Streamlit demo and a [full Windows research workspace](windows/README.md).

## Try it in one minute

Open the [sample field guide](sample-guide.pdf) or use the built-in sample in the demo. Click **Find answer** to try the first question. No account or API key is required by the demo.

| Ask | What to check |
| --- | --- |
| Which receiving code does the guide list? | **AL-170** on page 1 |
| Where should returned crates go? | **West desk** on page 2 |
| What is the weekend storage fee? | The guide omits this detail. The app should decline to give a fee. |

<details>
<summary>See a screenshot of the first answer and its evidence</summary>

<img src="docs/demo.png" width="570" alt="The reader returns AL-170 and shows the original text from page one of the field guide.">

</details>

## How it works

Choose **Compare & study** to explore two fictional reports without a key. Select **Revenue growth** and click **Run**. Cedar grew 25% and Pine grew 5%. Ask “Which grew faster?” under **Ask or compare**. Changing files or page selection resets the recent conversation.

For a real comparison, upload the [Apple FY2024 financial statements](https://www.apple.com/newsroom/pdfs/fy2024-q4/FY24_Q4_Consolidated_Financial_Statements.pdf) and [Alphabet FY2024 results](https://s206.q4cdn.com/479360582/files/doc_financials/2024/q4/2024q4-alphabet-earnings-release.pdf). Both show annual totals on page 1. The parser looks for adjacent fiscal years and labeled revenue or net sales. It handles two annual columns or a quarter pair followed by an annual pair. Fiscal periods may end on different dates. Check the displayed evidence before using the comparison. Other layouts may require manual selection in **Tables & charts**.

The workspace accepts four uploads of up to 8 MiB each. Choose a PDF page, Word table or CSV, inspect column alignment and select numeric rows to chart. For expressions use decimal numbers and +, -, *, / or **. Without a generative model the study tools build extracts and fill-in-the-blank drills. **Ask or compare** uses short English quotes or matching lines. Matching in other scripts depends on readable Unicode text.

**Optional generation** uses an installed Qwen3 4B runtime when DOCUGEN_QWEN_DIR points to a trusted directory containing llama-completion.exe and Qwen3-4B-Q4_K_M.gguf. On a trusted server, you can instead opt into GPT-4.1 mini with a personal OpenAI API key in the model panel. Never commit keys. The server handles your key and sends selected text, questions and recent context to OpenAI. Transcription sends the selected page or recording. Speech sends up to 3,000 characters. These actions may incur charges. Use non-sensitive examples only. Photo transcription and voice require OpenAI. Review any transcription before downloading and re-uploading as text.

Generated answers can be wrong even with a matching quotation. Exam solutions can draw on outside knowledge. The model sees a selection of passages, not necessarily every page. The local exam and practice modes use the first ranked excerpt. Translation supports up to six batches, can lose meaning and should be reviewed by a fluent speaker. Select smaller page ranges for long sources. Prefer Word for multilingual text if the PDF displays characters incorrectly.

Run the checks with Python 3.12 after installing requirements. Use `python checks/studio_checks.py` for workspace tests. Append the two downloaded report paths in Apple, Alphabet order for the real-data test.

### Quick reader

- **Parsing** preserves PDF page numbers, Word paragraph and table locations, text lines and CSV rows.
- **Retrieval** ranks passages by the terms they share with the question, giving more weight to rarer terms.
- **Answer selection** uses a [quantized RoBERTa reader](https://huggingface.co/onnx-community/roberta-base-squad2-ONNX) on CPU. It scores a candidate against the no-answer option and checks the quote against the original text. [Model revisions and hashes](reader-lock.json) pin both assets.
- **Structured data** uses row and column matching plus decimal arithmetic for sums, minima and maxima. The result includes the contributing rows.

The demo is designed for English questions about text-based PDFs (up to 50 pages), simple DOCX files, UTF-8 TXT and CSV files up to 3 MiB. Use public or non-sensitive examples. The server processes uploads in memory. Scans need OCR before upload. A source can contain the right words in the wrong context, so verify the displayed passage.

## Run the demo

Use Python 3.12 from the repository root. In a virtual environment, run

```sh
python -m pip install -r requirements.txt
python -m streamlit run streamlit_app.py
```

The first text question downloads about 129 MB of model files from Hugging Face. A cold start can take longer. To use an existing cache, set `DOCUGEN_MODEL_DIR` to a directory containing the pinned `tokenizer.json` and `onnx/model_quantized.onnx` files.

Run `python checks/demo.py` to exercise the sample, citations, replacement uploads, isolated sessions and rejection of unusable files. For a hosted copy, select `main`, `streamlit_app.py` and Python 3.12 in [Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy).

## Explore the Windows application

The [Windows source](windows/) combines React and TypeScript with FastAPI, LangGraph, PostgreSQL and Qdrant. It supports separate accounts, persistent conversations, approval-based memory, hybrid search, source citations, optional research tools and an optional local Qwen study assistant.

| Area | Start here |
| --- | --- |
| Streamlit interface and file handling | [App](streamlit_app.py) · [Parsers](documents.py) · [Reader](model.py) |
| Authenticated retrieval and evidence | [Search](windows/backend/vectors.py) · [Reader](windows/backend/reader.py) · [Research](windows/backend/research_runtime.py) |
| Interactive workspace | [React components](windows/frontend/src/) · [Browser tests](windows/frontend/tests/) |
| Evaluation | [Synthetic questions](windows/benchmark/) · [Scoring](windows/evaluation/score.py) · [Results](docs/verification/metrics.csv) |

The Windows reader matched 155 expected answers and 45 expected refusals in a 200-case offline replay. All 215 citation checks passed. These project-specific cases use repeated templates and were reused during development. They measure regression behavior. Performance on unfamiliar documents and the Streamlit reader can differ.
