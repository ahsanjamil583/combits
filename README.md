# ReliefOps AI

ReliefOps AI is a flood relief planning system for HackShpere 2026. Phase 1 sets up a FastAPI service, an OpenAI-compatible model client, SQLite persistence, a shared CLI and upload endpoint, and a React system-status page. The reader currently classifies the language of a submitted file. Fact extraction, conflict resolution, and planning are subsequent phases.

## Setup

Use Python 3.11 or newer and Node.js 20.19+ or 22.12+. From the project directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
npm.cmd --prefix frontend ci
```

Set `GROQ_API_KEY` in `.env` to run with Groq. Set `RELIEFOPS_API_KEY`, `RELIEFOPS_API_BASE_URL`, and `RELIEFOPS_MODEL` for another OpenAI-compatible provider. The default model is `llama-3.1-8b-instant`, configured as a small language reader. Verify it against the organizers’ model list before claiming the bonus. The provider must accept Chat Completions with JSON object mode. A local provider on loopback can omit its API key. [Groq JSON mode and structured outputs](https://console.groq.com/docs/structured-outputs)

| Setting | Default | Purpose |
| --- | --- | --- |
| `RELIEFOPS_REQUEST_TIMEOUT` | `35` | Maximum seconds for an individual request, also capped by the remaining run deadline |
| `RELIEFOPS_DATABASE_PATH` | `runtime/data/reliefops.sqlite3` | SQLite session file, resolved relative to the project when given as a relative path |
| `RELIEFOPS_INITIAL_DEADLINE` | `120` | Initial run time in seconds, up to 120 |
| `RELIEFOPS_UPDATE_DEADLINE` | `60` | Update time in seconds, up to 60 |
| `RELIEFOPS_UPDATE_MAX_CALLS` | `5` | Actual request attempts per update, including retries, up to five |
| `RELIEFOPS_MODEL_RETRIES` | `1` | Maximum retries per logical model call, within its run budget and deadline |
| `RELIEFOPS_CORS_ORIGINS` | Local Vite origins | JSON array of allowed origins for direct API access |

To start a separate session, set `RELIEFOPS_DATABASE_PATH` to a new file under `runtime/data/`. This preserves previous sessions and keeps the same ingestion command.

## Start and submit files

Run the backend and frontend in separate terminals from the project directory:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:create_app --factory --host 127.0.0.1 --port 8000
npm.cmd --prefix frontend run dev
```

Open `http://localhost:5173`. The health page reports backend, SQLite, and model configuration status. It makes no model requests. The API accepts a multipart `file` at `POST /api/ingest`.

Use the same command for the first UTF-8 input file and every later file. Store local inputs under the ignored `runtime/data/` directory or outside the repository.

```powershell
# With the virtual environment active
python -m backend.cli runtime/data/messages.txt
```

The CLI prints the run result, calls in sequence, and reported token totals. SQLite stores original bytes, model request JSON, raw response bodies, decision events and run results. Usage fields the provider omits remain `null`, and totals show how many calls lacked each field. Traces contain the full message text.

## Verify

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
npm.cmd --prefix frontend run build
```

The tests use a simulated HTTP provider. With a configured key, running the regular CLI against a text file exercises actual provider connectivity and logs its response.
