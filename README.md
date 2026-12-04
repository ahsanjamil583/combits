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

### Phase 2 correction verification

The corrective distribution preserves the existing six planners and dashboard. Regression tests cover evidence-based access-rule recovery, ambiguous quotations, conditional/multi-vehicle restrictions, unsupported hard rules, numeric/source identity checks and semantic update detection. Run `python -m pytest -q` from the root after installing development dependencies. The saved-response replay was offline; use a fresh runtime database and your own rotated Groq credential for the live judging rehearsal. Never present mock/replay traces as live competition results. Exact unknown routes, medicine cargo weights and other missing operational facts must be confirmed rather than invented.

### Phase 3 planning hardening

All six deterministic planning modules use the shared dated plan, fleet, and ledger. Inventory figures are treated as balances unless explicitly described as additional supplies (`scope.stock_mode=increment`); supplier ceilings are operation-wide unless `scope.period=day` is supplied by the source. Conflicting destination vehicle restrictions intersect rather than broaden access. Dated cash commitments and released balances constrain each eligible purchase, and the final validator reconciles deliveries against cargo, daily vehicle limits, camp occupancy, donor spending, and shift assignments. Missing scope or condition data is unresolved, not a passed constraint. Overnight volunteer assignments are checked across calendar days. This is a bounded allocation approach, not a general-purpose optimization solver. No fresh verification has been performed on the Phase 3 correction; run the existing tests and actual message-pack replays during final verification.

### Phase 4 updates and trace additions

- Continue to use `python -m backend.cli <message-file>` for both the initial pack and updates. Rejected proposals do not create a new plan version unless independent accepted facts require a changed plan. Unresolved proposals are explicitly reported. Undated proposals are checked across the operation dates; an ambiguous date is not invented to schedule an action.
- Update history separates `direct_areas`, `affected_areas`, `recalculated_areas` and `model_areas`. Coupled inventory, fleet and funding changes can rebuild all six Python sections even when there is only a single reading-model request. `previous_plan_version` and `current_plan_version` distinguish a preserved plan from a newly published version (`plan_version`). Retrieve a saved version with `GET /api/plan-versions/{version}`.
- `validation_report.json`, `rejected_messages.json` and `update_history.json` accompany the four mandatory plan and trace exports. Reports are generated from a consistent SQLite snapshot and staged before replacement. SQLite is authoritative if file publication fails. The run duration in the trace covers processing through state publication; the CLI/API result also reports `elapsed_seconds` including export generation. Terminal output time is not measured by that value. Check real end-to-end elapsed time at final verification.
- Interrupted executions are marked failed on the next ingestion; unavailable provider usage remains unknown. `usage_complete` distinguishes complete from partial usage totals. New Phase 3 and Phase 4 changes have not been executed or tested, per the development instruction to defer testing to the final phase.

### Phase 5 interface

The frontend has twelve workspaces with a shared Plus Jakarta Sans design system, navy collapsible navigation, mobile drawer, translucent top bar, pale-blue grid workspace, 16 px white panels and the existing credited relief photograph. The dashboard and operation views derive their metrics and charts from the persisted backend plan. The six operational workspaces include visual camp, ration, fleet, medical, funding and shift views alongside source-linked tables. Search, pagination, expandable fields, raw message/trace copying, rejection details, run filters and plan/trace downloads use the existing API. The browser refreshes active data approximately every 15 seconds when visible and no UI upload is in progress, so CLI-driven changes can appear without a manual reload. The refresh button also requests current data. Missing model credentials and unavailable backend responses are explicitly displayed.

Phase 5 changes have not been built or exercised in a browser yet, at the user's request to defer verification until Phase 6. Plus Jakarta Sans is loaded from Google Fonts, with a local system-font fallback when offline. No API keys or runtime state are shipped in the archive.

## Phase 6 final handoff

See [FINAL_VERIFICATION.md](FINAL_VERIFICATION.md) for the current release checks (superseding the historical deferred-testing notes above), observed offline replay results, known blockers, live rehearsal steps and submission instructions. There are now seven generated reports. The three supplementary reports are `validation_report.json`, `rejected_messages.json` and `update_history.json`. Live model verification, the current Vite production build, browser interaction checks and final Git submission must still be completed on the judging computer. Do not present simulated/replayed model results as live competition evidence.
