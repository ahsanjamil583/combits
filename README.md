# ReliefOps AI

ReliefOps AI reads UTF-8 messages from a flood-hit district in English and Roman Urdu. It builds and updates a relief plan for shelter, food, transport, medical care, budget, and volunteer shifts. The CLI and dashboard share the same FastAPI orchestration and SQLite session.

## Install and run

Use Python 3.11+ and Node.js 20.19+ or 22.12+. From the project directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
npm.cmd --prefix frontend ci
```

Set `GROQ_API_KEY` in the local `.env`. Check provider connectivity with a single minimal request. The probe traces its actual result in `runtime/data/connectivity.sqlite3` and leaves the judging session separate.

```powershell
.\.venv\Scripts\python.exe -m backend.connectivity
```

Start the backend and frontend in separate terminals:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:create_app --factory --host 127.0.0.1 --port 8000
npm.cmd --prefix frontend run dev
```

Open `http://localhost:5173`. The dashboard supports uploads at `POST /api/ingest`. For judging, put the original messages in `runtime/data/` or use their external paths. Run the identical command pattern for the initial pack and every subsequent text file. With the virtual environment active:

```powershell
python -m backend.cli path/to/messages.txt
```

The equivalent command without activating the environment is:

```powershell
.\.venv\Scripts\python.exe -m backend.cli path/to/messages.txt
```

For a fresh session, give `RELIEFOPS_DATABASE_PATH` a new filename and `RELIEFOPS_OUTPUT_PATH` a new subdirectory, then restart the API so it picks up those settings. Existing sessions and exports remain available on disk. No ingestion flags are necessary.

## Environment

| Variable | Default | Purpose |
| --- | --- | --- |
| `GROQ_API_KEY` | empty | Provider credential, kept in ignored `.env` |
| `RELIEFOPS_API_KEY` | empty | Optional credential override for the configured provider |
| `RELIEFOPS_MODEL` | `openai/gpt-oss-120b` | Language reader |
| `RELIEFOPS_API_BASE_URL` | `https://api.groq.com/openai/v1` | Chat Completions provider base URL |
| `RELIEFOPS_REASONING_EFFORT` | `low` | GPT-OSS effort setting. `none` omits the request parameter |
| `RELIEFOPS_JSON_MODE` | `json_schema` | Schema-guided JSON. `json_object` supports compatible providers that only offer JSON mode |
| `RELIEFOPS_REQUEST_TIMEOUT` | `40` | Maximum seconds per HTTP attempt, capped by remaining run time |
| `RELIEFOPS_INITIAL_DEADLINE` | `120` | Initial run deadline, capped at 120 seconds |
| `RELIEFOPS_UPDATE_DEADLINE` | `60` | Update deadline, capped at 60 seconds |
| `RELIEFOPS_UPDATE_MAX_CALLS` | `5` | Update call budget, including retries, capped at five |
| `RELIEFOPS_MODEL_RETRIES` | `1` | Controlled retries per model request, subject to the run budget |
| `RELIEFOPS_DATABASE_PATH` | `runtime/data/reliefops.sqlite3` | Session database, relative to the project if a relative path is supplied |
| `RELIEFOPS_OUTPUT_PATH` | `runtime/output` | Generated report directory, relative to the project |
| `RELIEFOPS_CORS_ORIGINS` | Local Vite addresses | JSON array of origins for direct API calls |

GPT-OSS 120B was selected for bilingual free-text reading and schema-guided output. Few operational decisions require language interpretation after extraction, so each new file normally uses a single `reading` request. The model never computes the plan. The organizer’s small-model list determines any bonus eligibility. [Groq structured outputs](https://console.groq.com/docs/structured-outputs) · [Groq reasoning options](https://console.groq.com/docs/reasoning)

## How planning works

- The reader receives the original text and returns message boundaries, source quotations, claims, and proposals. Python verifies the evidence against the source and resolves duplicates, explicit precedence, replacements, authority, and chronology.
- Python allocates households, schedules supplies and staff, and checks the active constraint operators against individual records and aggregates. Each important plan row carries source IDs. Unresolved hard checks hold affected areas for review. Planned delivery amounts and staffing assignments are forecasts.
- Dated funding pools remain separate. Only released cash in a permitted pool can fund a purchase. Within each operation day the engine prioritizes compatible medical deliveries, then daily rations, then bedding. Camps with explicit priority come first, followed by the larger allocation. Remaining unmet needs appear under shortages.
- Updates are committed in a SQLite transaction. Rejected proposals are stored with their source evidence and specific violated rule. Independent factual changes can still produce a new version with shortages. Staffing-only changes can retain the previously calculated supplies and budget sections.
- Every provider attempt has its own sequence number and area. The trace records the actual model returned by the provider, complete request and response data, response duration and reported token usage. Authorization headers are excluded. Unreported values remain `null`. CLI totals cover each run and cumulative usage. Deterministic decisions are separate from model attempts.

## Exports and verification

The application creates `final_plan.json`, `final_plan.txt`, `full_trace.json`, and `full_trace.txt` after ingestion. The dashboard offers the same reports at `/api/exports/plan` and `/api/exports/trace` with `?format=json` or `?format=txt`. Runtime inputs, traces, databases, and `.env` are ignored by Git. Full traces contain the original message text.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix frontend run build
```

The automated tests use independently authored inputs and simulated provider responses. They verify the application pipeline and trace accounting. The CLI probe verifies model access when credentials are present. Refer to [PROGRESS.md](PROGRESS.md) for verification and submission status.

## Known limits

- Measurements, cash releases, eligibility, availability and access that the sources leave ambiguous can lead to a shortage or a held action. Exact delivery routes remain a dispatch prerequisite where unspecified. Constraints outside the allowlisted representation require review.
- Undated relative changes can use the latest dated source in the session as a logical reference. The source record and trace distinguish that inferred reference from a supplied date.
- The proposal evaluator can confirm a fully specified request that matches a scheduled record. A new action outside that schedule remains unresolved until it has enough supported facts and can be replanned safely.
- Planning uses bounded deterministic allocation. It does not guarantee a globally optimal assignment when several costs, routes, dates and staffing constraints compete.

The overview banner is a photograph of relief operations in Pano Aqil, Pakistan, credited to Sgt. Jason Bushong, U.S. Army. Wikimedia Commons lists it as public domain in the United States. [Photograph and licensing](https://commons.wikimedia.org/wiki/File:Defense.gov_photo_essay_100910-A-9180B-005.jpg)
