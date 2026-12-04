CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    filename TEXT NOT NULL,
    raw BLOB NOT NULL,
    received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS execution_runs (
    id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL REFERENCES messages(id),
    kind TEXT NOT NULL CHECK (kind IN ('initial', 'update')),
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'completed', 'failed')),
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,
    duration_seconds REAL,
    error TEXT
);

CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL REFERENCES messages(id),
    payload TEXT NOT NULL CHECK (json_valid(payload))
);

CREATE TABLE IF NOT EXISTS constraints (
    id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL REFERENCES messages(id),
    payload TEXT NOT NULL CHECK (json_valid(payload))
);

CREATE TABLE IF NOT EXISTS plan_versions (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL UNIQUE REFERENCES execution_runs(id),
    payload TEXT NOT NULL CHECK (json_valid(payload)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS model_calls (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES execution_runs(id),
    area TEXT NOT NULL CHECK (area IN ('reading', 'shelter', 'food', 'transport', 'medical', 'budget', 'shifts')),
    requested_model TEXT NOT NULL,
    model TEXT,
    input TEXT NOT NULL CHECK (json_valid(input)),
    output TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    total_tokens INTEGER,
    duration_seconds REAL,
    status TEXT NOT NULL DEFAULT 'pending',
    http_status INTEGER,
    error TEXT
);

CREATE INDEX IF NOT EXISTS model_calls_run ON model_calls(run_id);

CREATE TABLE IF NOT EXISTS decision_logs (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES execution_runs(id),
    message_id INTEGER REFERENCES messages(id),
    event TEXT NOT NULL,
    payload TEXT NOT NULL CHECK (json_valid(payload)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS source_messages (
    id TEXT PRIMARY KEY,
    message_id INTEGER NOT NULL REFERENCES messages(id),
    run_id INTEGER NOT NULL REFERENCES execution_runs(id),
    fingerprint TEXT NOT NULL,
    raw TEXT NOT NULL,
    payload TEXT NOT NULL CHECK (json_valid(payload)),
    duplicate_of TEXT REFERENCES source_messages(id)
);

CREATE INDEX IF NOT EXISTS source_fingerprint ON source_messages(fingerprint);

CREATE TABLE IF NOT EXISTS claim_state (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES source_messages(id),
    kind TEXT NOT NULL CHECK(kind IN ('fact', 'constraint', 'proposal')),
    status TEXT NOT NULL,
    reason TEXT,
    payload TEXT NOT NULL CHECK (json_valid(payload))
);
