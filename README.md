# Local RAG Reservation Chatbot

Production-oriented starter project for a reservation chatbot that runs fully on local infrastructure. The design combines a local LLM served by Ollama with a hybrid storage layer: ChromaDB for static retrieval and SQLite for live operational data such as availability, pricing, and reservation state.

## Why Local-Only Infrastructure

This project is intentionally designed to avoid paid hosted APIs and external data transfer.

- **Data privacy:** reservation conversations may include sensitive booking details, so processing stays on the local machine.
- **Cost control:** Ollama enables predictable offline inference without token-based billing.
- **Operational simplicity:** the application can be developed, tested, and deployed in air-gapped or restricted environments.
- **Auditable architecture:** static knowledge and transactional data remain in storage systems the team directly controls.

## Hybrid Data Architecture

The chatbot uses two local data systems because a single database is not a good fit for both retrieval and operational queries.

### 1. ChromaDB for static knowledge

ChromaDB stores vector embeddings for documents that rarely change:

- FAQs
- location descriptions
- reservation policies
- operating procedures

This allows semantic retrieval for questions such as:

- "What is your cancellation policy?"
- "Do you have parking at the downtown branch?"

### 2. SQLite for dynamic reservation data

SQLite stores structured, frequently changing business data:

- availability by date/time
- booking status
- pricing
- reservation records

This supports deterministic queries for requests such as:

- "What tables are available tonight at 8 PM?"
- "How much is the premium room on Friday?"
- "Is booking `RSV-1024` still confirmed?"

### Why this split is the right approach

Vector databases are excellent for semantic search, but they are not the right source of truth for transactional state. SQLite is reliable and simple for dynamic reservation workflows, while ChromaDB improves answer quality for policy and FAQ-style questions. Together they create a practical RAG system that is accurate, private, and easy to maintain locally.

## Planned Project Layout

```text
.
├── .github/workflows/ci.yml
├── config/
│   ├── logging_config.py
│   └── settings.py
├── data/
│   ├── chroma/
│   ├── kb/
│   ├── seeds/
│   └── sqlite/
├── modules/
│   ├── db_handler.py
│   ├── guardrails.py
│   ├── ollama_client.py
│   └── rag_service.py
├── tests/
└── main.py
```

## Current Foundation

This initial implementation includes:

- typed application settings
- logging configuration
- a reusable Ollama client wrapper
- automatic Ollama model bootstrap for missing local models
- project scaffolding for knowledge-base and database assets
- a basic CI workflow entrypoint

The RAG orchestration, guardrails, and database modules will be added next.

## Local Setup

1. Install Python 3.11 or newer.
2. Install and start [Ollama](https://ollama.com/).
3. Run the Windows bootstrap script:

```bash
.\run_local.ps1
```

The script performs the full local startup flow:

- creates `.venv` if it does not exist
- installs dependencies from `requirements.txt`
- creates `.env` from `.env.example` if needed
- runs `main.py`
- triggers automatic Ollama model download when required models are missing

If PowerShell blocks local scripts because of execution policy, run:

```bash
powershell -ExecutionPolicy Bypass -File .\run_local.ps1
```

On first startup, the application checks whether the configured chat and embedding
models already exist in your local Ollama registry. If any of them are missing,
it automatically calls the local Ollama API and pulls them for you.

That means in the default setup you do not need to run `ollama pull` manually.
Manual pulls are only needed if you want to prewarm models yourself or if you set
`OLLAMA_AUTO_PULL_MODELS=false`.

### Manual Alternative

If you prefer not to use the script, the equivalent manual steps are:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
Copy-Item .env.example .env
python main.py
```

## Automatic Ollama Model Bootstrap

The startup flow now performs these steps:

1. Verifies that the local Ollama server is reachable.
2. Reads the locally available models from `Ollama`.
3. Compares them with `OLLAMA_CHAT_MODEL` and `OLLAMA_EMBED_MODEL`.
4. Pulls any missing models automatically.
5. Continues application startup only after both required models are available.

If Ollama is not installed or not running, startup fails fast with a clear error.
If automatic model pulling is disabled, the app will tell you exactly which models
must be installed manually.

Optional manual commands:

```bash
ollama pull llama3.1:8b
ollama pull nomic-embed-text
```

## Environment Variables

- `OLLAMA_BASE_URL`: base URL for the local Ollama server.
- `OLLAMA_CHAT_MODEL`: chat model used for dialogue generation.
- `OLLAMA_EMBED_MODEL`: embedding model used for Chroma indexing and retrieval.
- `OLLAMA_AUTO_PULL_MODELS`: automatically pulls missing Ollama models during startup.
- `CHROMA_PERSIST_DIR`: local folder for persisted Chroma collections.
- `SQLITE_DB_PATH`: path to the local SQLite database file.
- `KB_SOURCE_DIR`: folder containing static knowledge documents.
- `TOP_K_RESULTS`: number of retrieved chunks used in prompt assembly.
- `LOG_LEVEL`: logging verbosity for local execution.

## Testing

Run the test suite with:

```bash
pytest --cov=modules --cov=config
```
