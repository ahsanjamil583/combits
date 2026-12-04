import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from backend.schemas.execution import Area


class Store:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=1)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                yield db
        finally:
            db.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))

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
