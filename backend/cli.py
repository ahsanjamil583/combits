import argparse
import asyncio
import json
import sqlite3
import sys
from pathlib import Path

from pydantic import ValidationError

from backend.config import Settings
from backend.database.store import RunBusyError, Store
from backend.services.orchestration import CredentialInInputError, ingest
from backend.services.reports import trace


def main() -> int:
    parser = argparse.ArgumentParser(description="Process a ReliefOps AI message file.")
    parser.add_argument("message_file", type=Path)
    path = parser.parse_args().message_file
    try:
        settings = Settings()
        result = asyncio.run(ingest(path.name, path.read_bytes(), settings))
        store = Store(settings.database_path)
        report = trace(store)
        print(json.dumps(result.model_dump(mode="json"), indent=2))
        for call in report['model_calls']:
            if call['run_id'] != result.run_id:
                continue
            print(json.dumps(call, indent=2))
        for event in report['events']:
            if event['run_id'] == result.run_id:
                print(json.dumps(event, indent=2))
        print(json.dumps({
            'run_usage': [{'run_id': run['id'], 'kind': run['kind'], 'duration_seconds': run['duration_seconds'],
                           'usage': run['usage']} for run in report['runs']],
            'cumulative_usage': report['cumulative_usage'],
        }, indent=2))
        return int(result.status != "completed")
    except ValidationError:
        print("Invalid ReliefOps environment configuration. See .env.example.", file=sys.stderr)
    except (OSError, sqlite3.Error) as exc:
        print(f"Unable to process the input file or database. {exc}", file=sys.stderr)
    except (RunBusyError, CredentialInInputError) as exc:
        print(str(exc), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
