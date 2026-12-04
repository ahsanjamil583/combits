# ReliefOps AI progress

- Phase 1 established the shared CLI and API, SQLite, model tracing and frontend scaffold.
- Groq configuration uses `openai/gpt-oss-120b`, low reasoning effort and schema-guided JSON. The optional single-call probe writes to a separate SQLite trace. Live connectivity depends on the local credential.
- Phase 2 adds source-grounded extraction, message boundaries, duplicate detection, claim persistence, authority and precedence resolution, and evidence-backed claim statuses.
- Phase 3 adds the six deterministic planners, a shared dated budget and fleet, source-linked shortages, and allowlisted plan validation.
- Phase 4 adds versioned updates, targeted staffing recalculation, proposal checks, cross-process ingestion locking, run history, API views and automatic exports.
- Phase 5 connects the dashboard, operations views, uploads, trace, validation, update history and report downloads to live backend endpoints. The banner uses a locally stored flood-relief photograph.
- Phase 6 hardened the reader against truncated provider output, recovered source-backed identifiers and dates, fixed fractional purchase rounding, and added end-to-end tests for dated funding, staffing, suppliers, closures, and unsafe proposals.

## Verification

- The live Groq connectivity probe used GPT-OSS 120B. Groq reported 200 input and 29 output tokens for the single call.
- The practice inputs were extracted from page 6 of the student brief into ignored runtime files. The standalone sample text and the unseen judging pack were unavailable.
- Production preview verified the frontend assets, live API reads, both downloads, and a multipart upload. The in-app browser was unavailable for visual and interaction checks.
- No Git remote is configured for submission. `.env`, SQLite sessions, runtime inputs, and generated exports are ignored.
