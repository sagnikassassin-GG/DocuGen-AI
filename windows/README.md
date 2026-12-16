# DocuGen AI for Windows

This edition keeps accounts, conversations and uploaded documents on the host computer. The [Streamlit demo](../README.md) runs independently.

## Local setup

Use Windows x64, Git, Python 3.12 with pip, Node.js 22.22 or a compatible LTS release with npm, and Docker Desktop running Linux containers. Run commands from this `windows` folder in PowerShell. The retained internal name `nexus` appears in database identifiers, environment variables and scripts.

```powershell
.\setup.bat
.\start.bat
```

Setup installs pinned dependencies, generates private local settings, downloads the retrieval and reading models and initializes PostgreSQL and Qdrant through Docker Compose. The first run needs Internet access. Start opens local services. Visit [the workspace](http://localhost:5173/workspace) and create a local account.

1. Choose **Upload file** and select `benchmark\fixtures\S01\guide.pdf`.
2. Wait for **Ready** and ask “Which receiving code does the Alder Reach guide list?”
3. Check for **AL-170**, then choose **Open cited passage [1]** to verify page 1.

When finished, run `.\stop.bat` before quitting Docker Desktop. For subsequent sessions, start Docker Desktop and use `.\start.bat`.

## Architecture

The React frontend communicates with a FastAPI service and a background indexing worker. PostgreSQL holds account data, permissions, versions, jobs and conversation history. Qdrant searches dense embeddings and sparse BM25 representations. The reader verifies quoted text and offsets before linking an answer to a passage.

Study can find question numbers and subject terms in indexed text. Generative explanations and general questions require a separately installed llama.cpp runtime and compatible model. Supply `llama-completion.exe`, its runtime dependencies and `Qwen3-4B-Q4_K_M.gguf` in `output\study-runtime` to use those options. Generated answers can be wrong. Check them separately from extracted quotations.

The default document workflow uses local models. Optional cloud providers require separate credentials and permissions. Keep `.env`, `.profiles`, model downloads, backups and real uploads private. The Windows app is intended for loopback use. Keep its services off the public Internet.

## Verification

Run the focused checks from this directory after setup.

```powershell
.\.venv\Scripts\python.exe scripts\check_units.py
npm run build --prefix frontend
```

The unit runner generates temporary settings and verifies the tokenizer checksum. It downloads the tokenizer if needed. Seven integration checks require separate running database and worker services. The scripts under `scripts\test-phase*.ps1` exercise isolated environments. Browser tests require an installed Chromium browser.

To repeat the synthetic evaluation, run

```powershell
.\scripts\evaluate.ps1 -Split all -Configuration V6
```

The workspace includes historical [comparison runs](docs/evidence/) for its evaluation screen. The latest [verification results](../docs/verification/metrics.csv) use 40 development cases and 160 previously exercised holdout cases, including expected refusals. Replay inputs are synthetic and web responses are recorded. These tests do not measure real-time search quality or prove accuracy on every document.

The deployable repository contains application source and synthetic examples. User data, development logs, local credentials and large model binaries are excluded.
