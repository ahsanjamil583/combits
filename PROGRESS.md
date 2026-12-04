# ReliefOps AI progress

- Phase 1 established the shared CLI and API, SQLite, model tracing and frontend scaffold.
- Groq configuration uses `openai/gpt-oss-120b`, low reasoning effort and schema-guided JSON. The optional single-call probe writes to a separate SQLite trace. Live connectivity depends on the local credential.
- Phase 2 adds source-grounded extraction, message boundaries, duplicate detection, claim persistence, authority and precedence resolution, and evidence-backed claim statuses.
- Phase 3 adds the six deterministic planners, a shared dated budget and fleet, source-linked shortages, and allowlisted plan validation.
- Phase 4 adds versioned updates, targeted staffing recalculation, proposal checks, cross-process ingestion locking, run history, API views and automatic exports.
- Phase 5 connects the dashboard, operations views, uploads, trace, validation, update history and report downloads to live backend endpoints. The banner uses a locally stored flood-relief photograph.
