import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from time import monotonic

from backend.schemas.execution import Area


class RunBusyError(Exception):
    pass


class Store:
    def __init__(self, path: Path):
        self.path = path
        self._snapshot_db: sqlite3.Connection | None = None

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        if self._snapshot_db is not None:
            yield self._snapshot_db
            return
        db = sqlite3.connect(self.path, timeout=1)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                yield db
        finally:
            db.close()

    @contextmanager
    def snapshot(self):
        """Give a report/API read one consistent database view, even during ingestion."""
        if self._snapshot_db is not None:
            yield self
            return
        with self.connect() as db:
            db.execute('BEGIN')
            view = Store(self.path)
            view._snapshot_db = db
            yield view

    def recover_interrupted(self) -> None:
        """Called only with the cross-process ingestion lock held."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            abandoned = db.execute("SELECT id, message_id FROM execution_runs WHERE status = 'running'").fetchall()
            for run in abandoned:
                reason = 'Previous execution interrupted before commit; no candidate state was published.'
                db.execute("UPDATE model_calls SET status = 'interrupted', error = ? WHERE run_id = ? AND status = 'pending'",
                           ('Execution interrupted; provider response and usage unavailable.', run['id']))
                db.execute("UPDATE execution_runs SET status = 'failed', error = ?, finished_at = CURRENT_TIMESTAMP WHERE id = ?",
                           (reason, run['id']))
                db.execute('INSERT INTO decision_logs(run_id, message_id, event, payload) VALUES (?, ?, ?, ?)',
                           (run['id'], run['message_id'], 'input_inspection', json.dumps({
                               'status': 'failed', 'error_code': 'cancelled', 'error': reason,
                               'outcome': 'failed', 'affected_areas': [], 'recalculated_areas': [],
                           })))

    def plan_version(self, version: int) -> dict | None:
        with self.connect() as db:
            row = db.execute('SELECT id, payload FROM plan_versions WHERE id = ?', (version,)).fetchone()
        return {**json.loads(row['payload']), 'version': row['id']} if row else None

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))

    @contextmanager
    def exclusive_run(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = sqlite3.connect(self.path.with_suffix(self.path.suffix + '.lock.sqlite3'), timeout=0)
        try:
            try:
                lock.execute('BEGIN EXCLUSIVE')
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                    raise RunBusyError('Another ingestion is in progress for this session.') from exc
                raise
            yield
        finally:
            lock.close()

    def start_run(self, filename: str, raw: bytes) -> tuple[int, int, str]:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            completed = db.execute(
                "SELECT 1 FROM execution_runs WHERE status = 'completed' LIMIT 1"
            ).fetchone()
            kind = "update" if completed else "initial"
            message_id = db.execute(
                "INSERT INTO messages(filename, raw) VALUES (?, ?)", (filename, raw)
            ).lastrowid
            run_id = db.execute(
                "INSERT INTO execution_runs(message_id, kind) VALUES (?, ?)", (message_id, kind)
            ).lastrowid
            return run_id, message_id, kind

    def reserve_call(self, run_id: int, area: Area, payload: dict, limit: int | None) -> int | None:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if limit is not None:
                count = db.execute(
                    "SELECT COUNT(*) FROM model_calls WHERE run_id = ?", (run_id,)
                ).fetchone()[0]
                if count >= limit:
                    return None
            return db.execute(
                "INSERT INTO model_calls(run_id, area, requested_model, input) VALUES (?, ?, ?, ?)",
                (run_id, area, payload["model"], json.dumps(payload, ensure_ascii=False)),
            ).lastrowid

    def finish_call(self, number: int, record: dict) -> None:
        with self.connect() as db:
            db.execute(
                """UPDATE model_calls SET model = :model, output = :output,
                   input_tokens = :input_tokens, output_tokens = :output_tokens,
                   total_tokens = :total_tokens, duration_seconds = :duration_seconds,
                   status = :status, http_status = :http_status, error = :error
                   WHERE number = :number""",
                {**record, "number": number},
            )

    def finish_run(self, result: dict, duration: float) -> None:
        with self.connect() as db:
            db.execute(
                """UPDATE execution_runs SET status = ?, duration_seconds = ?, error = ?,
                   finished_at = CURRENT_TIMESTAMP WHERE id = ?""",
                (result["status"], duration, result["error"], result["run_id"]),
            )
            db.execute(
                "INSERT INTO decision_logs(run_id, message_id, event, payload) VALUES (?, ?, ?, ?)",
                (result["run_id"], result["message_id"], "input_inspection", json.dumps(result)),
            )

    def calls(self, run_id: int | None = None) -> list[dict]:
        query = "SELECT * FROM model_calls"
        params = ()
        if run_id is not None:
            query += " WHERE run_id = ?"
            params = (run_id,)
        with self.connect() as db:
            calls = [dict(row) for row in db.execute(query + " ORDER BY number", params)]
        for call in calls:
            call["input"] = json.loads(call["input"])
        return calls

    def sources(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute('''SELECT s.*, m.filename FROM source_messages s JOIN messages m ON m.id = s.message_id
                ORDER BY s.rowid''').fetchall()
        return [{**json.loads(row['payload']), **{key: row[key] for key in (
            'id', 'run_id', 'message_id', 'raw', 'fingerprint', 'duplicate_of', 'filename',
        )}} for row in rows]

    def duplicate_sources(self, raw: bytes) -> list[dict]:
        with self.connect() as db:
            rows = db.execute('''SELECT s.* FROM source_messages s JOIN messages m ON m.id = s.message_id
                WHERE m.raw = ? AND s.run_id = (
                  SELECT MIN(r.id) FROM execution_runs r JOIN messages i ON i.id = r.message_id
                  WHERE r.status = 'completed' AND i.raw = ?
                ) ORDER BY s.rowid''', (raw, raw)).fetchall()
        return [{**json.loads(row['payload']), 'id': row['id'], 'raw': row['raw'],
                 'fingerprint': row['fingerprint']} for row in rows]

    def claims(self, claim_type: str | None = None) -> list[dict]:
        with self.connect() as db:
            rows = (db.execute('SELECT payload FROM claim_state WHERE kind = ? ORDER BY rowid', (claim_type,))
                    if claim_type else db.execute('SELECT payload FROM claim_state ORDER BY rowid'))
            return [json.loads(row['payload']) for row in rows]

    def latest_plan(self) -> dict | None:
        with self.connect() as db:
            row = db.execute('SELECT id, payload FROM plan_versions ORDER BY id DESC LIMIT 1').fetchone()
        return {**json.loads(row['payload']), 'version': row['id']} if row else None

    def history(self) -> list[dict]:
        with self.connect() as db:
            runs = [dict(row) for row in db.execute('''SELECT r.*, m.filename, p.id AS plan_version
                FROM execution_runs r JOIN messages m ON r.message_id = m.id
                LEFT JOIN plan_versions p ON r.id = p.run_id ORDER BY r.id''')]
        return runs

    def events(self, run_id: int | None = None) -> list[dict]:
        query = 'SELECT * FROM decision_logs'
        args = ()
        if run_id is not None:
            query += ' WHERE run_id = ?'
            args = (run_id,)
        with self.connect() as db:
            return [dict(row) | {'payload': json.loads(row['payload'])}
                    for row in db.execute(query + ' ORDER BY id', args)]

    def unsplit_messages(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute('''SELECT r.id AS run_id, r.error, r.status, m.id AS message_id, m.filename, m.raw, m.received_at
                FROM messages m JOIN execution_runs r ON r.message_id = m.id
                WHERE NOT EXISTS (SELECT 1 FROM source_messages s WHERE s.message_id = m.id) ORDER BY m.id''').fetchall()
        return [dict(row) | {'id': f'file-{row["message_id"]}', 'raw': row['raw'].decode('utf-8', errors='replace'),
                             'reason': row['error']} for row in rows]

    def commit_run(self, result: dict, duration: float, sources: list[dict], claims: list[dict],
                   plan: dict | None = None, events: list[dict] | None = None,
                   deadline: float = float('inf')) -> None:
        run_id, message_id = result['run_id'], result['message_id']
        commit_started = monotonic()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for source in sources:
                if monotonic() >= deadline:
                    raise TimeoutError('Transaction deadline reached.')
                payload = {key: value for key, value in source.items() if key not in {
                    'id', 'raw', 'fingerprint', 'duplicate_of', 'run_id', 'message_id',
                }}
                db.execute('''INSERT INTO source_messages(id, message_id, run_id, fingerprint, raw, payload, duplicate_of)
                    VALUES (?, ?, ?, ?, ?, ?, ?)''', (source['id'], message_id, run_id, source['fingerprint'],
                    source['raw'], json.dumps(payload, ensure_ascii=False), source.get('duplicate_of')))
            for claim in claims:
                if monotonic() >= deadline:
                    raise TimeoutError('Transaction deadline reached.')
                payload = json.dumps(claim, ensure_ascii=False)
                db.execute('''INSERT INTO claim_state(id, source_id, kind, status, reason, payload)
                    VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET
                    status = excluded.status, reason = excluded.reason, payload = excluded.payload''',
                    (claim['id'], claim['source_id'], claim['claim_type'], claim['status'], claim['reason'], payload))
                if claim['source_id'].split('.')[0] == str(run_id):
                    if claim['claim_type'] == 'fact':
                        db.execute('INSERT INTO facts(message_id, payload) VALUES (?, ?)', (message_id, payload))
                    elif claim['claim_type'] == 'constraint':
                        db.execute('INSERT INTO constraints(message_id, payload) VALUES (?, ?)', (message_id, payload))
            if plan is not None:
                result['plan_version'] = db.execute('INSERT INTO plan_versions(run_id, payload) VALUES (?, ?)',
                                                     (run_id, json.dumps(plan, ensure_ascii=False))).lastrowid
            result['current_plan_version'] = result.get('plan_version') or result.get('previous_plan_version')
            db.execute('''UPDATE execution_runs SET status = ?, duration_seconds = ?, error = ?,
                       finished_at = CURRENT_TIMESTAMP WHERE id = ?''',
                       (result['status'], duration + monotonic() - commit_started, result['error'], run_id))
            db.executemany('INSERT INTO decision_logs(run_id, message_id, event, payload) VALUES (?, ?, ?, ?)',
                           [(run_id, message_id, entry['event'], json.dumps(entry['payload'], ensure_ascii=False))
                            for entry in [{'event': 'ingestion', 'payload': result}, *(events or [])]])
            if monotonic() >= deadline:
                raise TimeoutError('Transaction deadline reached.')
