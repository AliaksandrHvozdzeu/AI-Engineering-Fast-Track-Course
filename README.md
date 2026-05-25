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
│   ├── mcp/
│   ├── seeds/
│   └── sqlite/
├── mcp_server/
│   ├── reservation_writer.py
│   ├── schemas.py
│   ├── server.py
│   └── validation.py
├── modules/
│   ├── admin_notification.py
│   ├── db_handler.py
│   ├── guardrails.py
│   ├── ollama_client.py
│   └── rag_service.py
├── tests/
├── main.py
└── README_MCP.md
```

## Current Foundation

This initial implementation includes:

- typed application settings
- logging configuration
- a reusable Ollama client wrapper
- automatic Ollama model bootstrap for missing local models
- a LangGraph-based HITL reservation approval workflow
- an admin notification adapter for log or email delivery
- guardrails that redact emails and phone numbers before persistence
- guardrails that block payment-card and authentication data from being stored
- an MCP server for append-only confirmed reservation writes
- a unified LangGraph pipeline that connects RAG, HITL approval, and MCP writing
- project scaffolding for knowledge-base and database assets
- a basic CI workflow entrypoint

The retrieval, guardrails, and richer booking logic will continue to evolve from this foundation.

## Unified Reservation Pipeline

The main orchestration layer now runs as one LangGraph pipeline:

1. User message enters the graph.
2. Guardrails sanitize or block unsafe input.
3. The graph routes either to the FAQ/RAG path or the reservation path.
4. Reservation requests are stored as `pending_approval` and paused with `interrupt(...)`.
5. An administrator resumes the workflow with `approve` or `reject`.
6. Approved reservations call the local MCP tool `write_reservation`.
7. The MCP server appends the confirmed reservation to `data/mcp/reservations.txt`.

This means the reservation lifecycle now covers:

```text
initial inquiry -> data gathering -> pending approval -> approved/rejected -> MCP write -> final user response
```

## Human In The Loop Approval Flow

Reservation creation now supports a human approval step.

1. The workflow collects reservation details from the user-facing request.
2. It sanitizes the request before persistence or admin review.
3. It stores the reservation in SQLite with the status `pending_approval`.
4. It sends a formal request to the administrator through `modules/admin_notification.py`.
5. It pauses execution using LangGraph `interrupt(...)`.
6. An administrator sends `approve` or `reject`.
7. The workflow resumes and updates the reservation status in SQLite.
8. The user receives the final booking outcome.

### Guardrails behavior

- Email addresses and phone numbers are redacted before the request is saved or forwarded.
- Payment card numbers, CVV/CVC/PIN values, and password-like content block submission entirely.
- Blocked requests are not written to SQLite and are not sent to the administrator.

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

## CLI Commands

The application now exposes a CLI for the unified orchestration pipeline.

### Validate local runtime

```bash
python main.py
```

or explicitly:

```bash
python main.py bootstrap
```

### Ask an informational question

```bash
python main.py ask --thread-id faq-1001 --message "What is your cancellation policy?"
```

### Submit a reservation for human approval

```bash
python main.py submit --thread-id booking-1001 --name "Ivan Petrov" --car-number "AB1234CD" --service "Dinner reservation" --date 2026-06-05 --time 19:00 --party-size 4 --message "Please reserve a table for four guests."
```

### Approve a reservation

```bash
python main.py approve --thread-id booking-1001 --comment "Approved by admin."
```

On approval, the graph also invokes the local MCP writer and, if successful,
appends the final reservation line to `data/mcp/reservations.txt`.

### Reject a reservation

```bash
python main.py reject --thread-id booking-1001 --comment "No availability for that slot."
```

### Check reservation status

```bash
python main.py status --thread-id booking-1001
```

The same commands can be executed through the bootstrap script:

```bash
.\run_local.ps1 submit --thread-id booking-1001 --name "Ivan Petrov" --car-number "AB1234CD" --service "Dinner reservation" --date 2026-06-05 --time 19:00 --party-size 4 --message "Please reserve a table for four guests."
```

## MCP Reservation Writer

The repository also contains a lightweight MCP server for confirmed reservation
writes. It exposes a single tool, `write_reservation`, which appends approved
reservation data to `data/mcp/reservations.txt` using this exact format:

```text
Name | Car Number | Reservation Period | Approval Time
```

Start the server locally with:

```bash
python -m mcp_server.server
```

This server is intended to be called by the reservation agent after a booking
has been approved. Full MCP-specific setup and client integration notes are in
`README_MCP.md`.

## End-To-End Test Flow

The repository includes integration tests for the full lifecycle:

1. user submits a reservation
2. the graph pauses on HITL approval
3. admin approves the request
4. the graph invokes the MCP tool
5. the reservation is written to the append-only file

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
- `ADMIN_NOTIFICATION_MODE`: administrator notification transport, either `log` or `email`.
- `ADMIN_EMAIL_TO`: optional recipient email for administrator notifications.
- `ADMIN_EMAIL_FROM`: optional sender email for administrator notifications.
- `SMTP_HOST`: optional SMTP server used in email mode.
- `SMTP_PORT`: SMTP port used in email mode.
- `LANGGRAPH_CHECKPOINT_DB_PATH`: SQLite path used to persist LangGraph pause and resume state.
- `MCP_RESERVATIONS_FILE_PATH`: append-only text file used by the MCP reservation writer server.
- `CHROMA_PERSIST_DIR`: local folder for persisted Chroma collections.
- `SQLITE_DB_PATH`: path to the local SQLite database file.
- `KB_SOURCE_DIR`: folder containing static knowledge documents.
- `TOP_K_RESULTS`: number of retrieved chunks used in prompt assembly.
- `LOG_LEVEL`: logging verbosity for local execution.

## Testing

Run the test suite with:

```bash
pytest --cov=modules --cov=config --cov=mcp_server
```

Run the end-to-end orchestration tests with:

```bash
pytest tests/test_e2e_pipeline.py
```

Run only the MCP-focused tests with:

```bash
pytest tests/test_mcp_server.py tests/test_reservation_writer.py
```

## Deployment

For a simple server deployment, package the project into a Python virtual
environment and run the CLI and MCP server as separate long-lived processes.

Two lightweight options are appropriate:

- `systemd` on Linux:
  run `python main.py` or a supervising wrapper for the orchestration entrypoint,
  and run `python -m mcp_server.server` as a separate service.
- Docker:
  create one container image for the application and either run the MCP server in
  the same container as a side process or expose it as a second container in the
  same compose stack.

In both cases, persist these local paths on durable storage:

- `data/sqlite/`
- `data/chroma/`
- `data/mcp/`
