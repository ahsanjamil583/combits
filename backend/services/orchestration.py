import asyncio
from time import monotonic

import httpx

from backend.agents.reader import read_messages
from backend.config import Settings
from backend.database.store import Store
from backend.planners.operation import generate
from backend.schemas.execution import InputInspection, RunResult
from backend.services.model import ModelConfigurationError, ModelError, ModelService
from backend.services.resolution import collect_sources, resolve


async def ingest(
    filename: str,
    raw: bytes,
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> RunResult:
    started = monotonic()
    store = Store(settings.database_path)
    store.initialize()
    run_id, message_id, kind = store.start_run(filename, raw)
    limit = settings.update_max_calls if kind == "update" else None
    deadline = started + (settings.update_deadline if kind == "update" else settings.initial_deadline)
    result = RunResult(run_id=run_id, message_id=message_id, kind=kind, status="failed")
    sources = []
    claims = []
    plan = None
    try:
        text = raw.decode("utf-8")
        if not text.strip().lstrip("\ufeff").strip():
            result.error_code = "invalid_input"
            result.error = "The input file is empty."
            return result
        previous_sources = store.sources()
        async with asyncio.timeout(max(0, deadline - monotonic())):
            duplicates = store.duplicate_sources(raw)
            if duplicates:
                sources = [{**source, 'id': f'{run_id}.{index}', 'duplicate_of': source['id']}
                           for index, source in enumerate(duplicates, 1)]
            else:
                known = sorted({(entity['kind'], entity['name']) for source in previous_sources
                                if not source['duplicate_of'] for entity in source['entities']})
                async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
                    extraction = await read_messages(
                        ModelService(settings, store, client), text=text, run_id=run_id,
                        deadline=deadline, call_limit=limit, context={'entities': known[:120]},
                    )
                result.inspection = InputInspection(language=extraction.language)
                sources = collect_sources(extraction, text, run_id)
                seen = {source['fingerprint']: source['duplicate_of'] or source['id'] for source in previous_sources}
                for source in sources:
                    source['duplicate_of'] = seen.get(source['fingerprint'])
                    seen.setdefault(source['fingerprint'], source['id'])
            claims = resolve(previous_sources + sources)
            result.source_count = len(sources)
            result.accepted_facts = sum(row['claim_type'] == 'fact' and row['status'] == 'accepted' for row in claims)
            result.active_constraints = sum(row['claim_type'] == 'constraint' and row['status'] == 'accepted' for row in claims)
            plan = generate(claims, deadline)
            if monotonic() >= deadline:
                raise TimeoutError
        result.status = "completed"
    except UnicodeDecodeError:
        result.error_code = "invalid_input"
        result.error = "The input file is not valid UTF-8."
    except ModelConfigurationError as exc:
        result.error_code = "model_unconfigured"
        result.error = str(exc)
    except ModelError as exc:
        result.error_code = "model_error"
        result.error = str(exc)
    except TimeoutError:
        result.error_code = "deadline"
        result.error = "Execution deadline reached."
    except asyncio.CancelledError:
        result.error_code = "cancelled"
        result.error = "Execution cancelled."
        raise
    finally:
        if result.status == "failed":
            result.inspection = None
            store.finish_run(result.model_dump(mode="json"), monotonic() - started)
        else:
            record = result.model_dump(mode='json')
            store.commit_run(record, monotonic() - started, sources, claims, plan)
            result.plan_version = record['plan_version']
    return result
