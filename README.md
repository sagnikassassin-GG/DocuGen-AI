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
