# Phase 6 — final verification and handoff

This report applies to the final Phase 6 source distribution. Earlier verification notes are historical. This is a development verification report, not a competition submission trace.

## Completed checks

| Check | Result | Method |
|---|---|---|
| Python syntax compilation | Passed | `python -m compileall -q backend tests` |
| Automated backend suite | 22 passed | `python -m pytest -q` |
| CLI initial + update | Passed | Real local HTTP connection to a simulated provider; same command pattern. Separate run: initial 1.61 s wall time, update 1.00 s wall time. Not Groq performance. |
| Upload, all six plan APIs, report downloads, version history | Passed | FastAPI ASGI integration with simulated model output and persisted SQLite data |
| Interrupted execution recovery | Passed | Regression test checks preserved plan and missing usage |
| Seven exported files | Passed | Regression tests compare the saved plan, trace and supplementary reports against the authoritative database |
| Initial message pack + practice price change + wrong shipment | Passed for the checks below | Offline replay of the previous archive's saved Groq responses in a new temporary SQLite database; input text recovered exactly from the saved model requests. No live calls. |
| Frontend source compilation | Passed | TypeScript JSX transpilation and temporary CommonJS bundle using the original archive's JavaScript dependencies; not a Vite production build |
| Frontend component rendering | 24 passed | All twelve page components rendered to static React markup with both empty and populated API data; not browser interaction testing |

The original regression suite initially returned 19 passes and one failure because its exact export-set assertion still expected four files after the Phase 4 implementation added three supplementary reports. The assertion now covers all seven files. Additional regression tests exercise interrupted execution recovery and upload/exports/history consistency. The original functional assertions remain in place.

## Offline saved-response replay

| Metric | Initial pack | Valid price change | Invalid shipment |
|---|---:|---:|---:|
| Plan version | 1 | 2 | 2 (preserved) |
| Families | 112 | 112 | 112 |
| Estimated population | 560 | 560 | 560 |
| Ration demand (kg) | 1680 | 1680 | 1680 |
| Scheduled ration quantity (kg) | 1680 | 1680 | 1680 |
| Food procurement (PKR) | 436800 | 470400 | 470400 |
| Covered volunteer shifts | 30/30 | 30/30 | 30/30 |
| Doctor assignments | 5 | 5 | 5 |
| Plan status | shortages | shortages | shortages |
| Unresolved / violation validation records | 0 | 0 | 0 |
| Rejected proposals | 0 | 0 | 1 |

The replay used one recorded response per input. Historical provider-reported usage attached to those three saved responses was 7,218 input tokens, 4,141 output tokens and 11,359 total tokens. Those numbers are **not new live model measurements**. Do not submit this table or replay-generated output as a live judging trace. The actual plan reports missing medicine cargo measurements, route/dispatch prerequisites and limited doctor coverage as resource gaps rather than inventing information. A `shortages` plan is not a guarantee of full demand satisfaction.

## Remaining blockers

- Live Groq calls were not made in this verification environment. Use a fresh, rotated credential in your own ignored `.env`; the previously shared key should be revoked. Confirm `openai/gpt-oss-120b` access and model eligibility with the organizers.
- `npm ci --offline` failed due to missing cached packages; the online installation failed because the npm registry could not be resolved (`EAI_AGAIN`). The current Vite production build was therefore not verified. The temporary source/React render checks used dependencies recovered from the original supplied archive, not a substitute for `npm ci && npm run build` on the judging computer.
- Chromium returned `ERR_BLOCKED_BY_ADMINISTRATOR` for local preview navigation. Browser interaction, desktop/mobile visual verification, external font loading, chart layout and click-driven downloads remain pending. The temporary test bundle, mock data and historical traces are not shipped.
- The standalone organizer sample file and unseen judging pack were unavailable. Tests cover several novel constraints and independently authored fixtures; arbitrary unseen restrictions and live timing cannot be guaranteed.
- No verified Git remote or submission access is available here. The source ZIP contains no `.git` directory, actual `.env`, SQLite database, provider response fixtures from the supplied sample, or generated judging reports.

## Run on the judging computer (PowerShell)

Use the existing repository rather than replacing `.git`. Merge the source changes, preserve your local `.env`, and install dependencies if needed. Use Python 3.11+ and Node 20.19+ / 22.12+.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m backend.connectivity
```

For rehearsal, choose a fresh session in `.env`, for example:

```dotenv
RELIEFOPS_DATABASE_PATH=runtime/data/rehearsal.sqlite3
RELIEFOPS_OUTPUT_PATH=runtime/output/rehearsal
```

Use a unique unused database filename for each independent rehearsal. Restart the API after changing these settings. Run the same CLI pattern for the initial organizer pack and each update:

```powershell
.\.venv\Scripts\python.exe -m backend.cli path/to/initial.txt
.\.venv\Scripts\python.exe -m backend.cli path/to/update1.txt
.\.venv\Scripts\python.exe -m backend.cli path/to/update2.txt
```

Measure real wall-clock time; initial <120 seconds and each update <60 seconds, at most five model attempts per update. Confirm the live trace has all input/output fields and provider-reported usage. Check original message statuses and specific rejection reasons. Open the dashboard (startup commands in README), inspect all six areas, trace expansion, upload, downloads and the mobile drawer. Before judging, choose another unused session path, not the rehearsal database, and restart the API. Do not change the ingestion command or modify the code after freeze.

## Submission

The student brief sets code freeze at 1:25 PM, test run at 1:30 PM. Before freeze, inspect changes, exclude secrets and runtime files, commit and push to the verified competition repository, and submit the actual hash. Example (use the correct branch and verified remote):

```powershell
git status --short
git diff --check
git add backend frontend tests README.md PROGRESS.md FINAL_VERIFICATION.md .env.example .gitignore requirements.txt requirements-dev.txt
git diff --cached --stat
git commit -m "Stabilize ReliefOps AI and verify final pipeline"
git remote -v
git push origin HEAD
git status --porcelain
git log -1 --format=%H
```

Verify the hash matches the submitted commit and the working tree is clean. During the judging run submit the actual newly generated `final_plan` and `full_trace` files as instructed. Prepare to predict `reading` as the model-call area for a normal nonduplicate update; explain that deterministic recalculation areas are separate. Confirm the organizers accept the reading-only strategy and model choice. Do not claim all rubric checks have passed on unseen data until the real run is complete.
