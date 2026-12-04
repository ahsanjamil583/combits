import asyncio
import sqlite3
from time import monotonic

import httpx

from backend.agents.reader import read_messages
from backend.config import Settings
from backend.database.store import Store
from backend.planners.operation import generate
from backend.schemas.execution import Area, InputInspection, RunResult
from backend.services.model import ModelConfigurationError, ModelError, ModelService
from backend.services.reports import write_exports
from backend.services.resolution import collect_sources, resolve
from backend.services.updates import area_changes, evaluate_proposals


class CredentialInInputError(Exception):
    pass


async def ingest(
    filename: str,
    raw: bytes,
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> RunResult:
    started = monotonic()
    store = Store(settings.database_path)
    key = settings.api_key.get_secret_value() if settings.api_key else ''
    if key and key.encode('utf-8') in raw:
        raise CredentialInInputError('The input contains the configured model credential. Submission was blocked.')
    with store.exclusive_run():
        store.initialize()
        store.recover_interrupted()
        result = await process(filename, raw, settings, store, started, transport)
        try:
            write_exports(store, settings.output_path)
        except OSError:
            result.warnings.append('State was recorded in SQLite. Export files could not be written; regenerate from API before submission.')
        result.elapsed_seconds = monotonic() - started
        budget = settings.update_deadline if result.kind == 'update' else settings.initial_deadline
        if result.elapsed_seconds >= budget:
            result.warnings.append('Measured ingestion including exports reached the wall-clock limit. This run must not be reported as within the limit.')
        return result


async def process(filename, raw, settings, store, started, transport):
    run_id, message_id, kind = store.start_run(filename, raw)
    limit = settings.update_max_calls if kind == "update" else None
    budget = settings.update_deadline if kind == 'update' else settings.initial_deadline
    # Keep a small part of the wall-clock budget for commit, report serialization and CLI output.
    # This is a reserve, not a measured guarantee about OS/filesystem latency.
    deadline = started + budget - min(3.0, budget * 0.04)
    result = RunResult(run_id=run_id, message_id=message_id, kind=kind, status="failed")
    sources = []
    claims = []
    plan = None
    events = []
    try:
        previous_plan = store.latest_plan()
        result.previous_plan_version = (previous_plan or {}).get('version')
        result.current_plan_version = result.previous_plan_version
        text = raw.decode("utf-8")
        if not text.strip().lstrip("\ufeff").strip():
            result.error_code = "invalid_input"
            result.error = "The input file is empty."
            return result
        previous_sources = store.sources()
        previous_claims = store.claims()
        async with asyncio.timeout(max(0, deadline - monotonic())):
            duplicates = store.duplicate_sources(raw)
            if duplicates:
                sources = [{**source, 'id': f'{run_id}.{index}', 'duplicate_of': source['id']}
                           for index, source in enumerate(duplicates, 1)]
            else:
                known = sorted({(entity['kind'], entity['name']) for source in previous_sources
                                if not source['duplicate_of'] for entity in source['entities']})
                context = {'entities': known[:90], 'fact_entities': sorted({(claim['property'], claim['entity'])
                           for claim in previous_claims if claim['claim_type'] == 'fact' and claim['status'] == 'accepted'
                           and claim.get('entity')})[:110]}
                async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
                    extraction = await read_messages(
                        ModelService(settings, store, client), text=text, run_id=run_id,
                        deadline=deadline, call_limit=limit, context=context,
                    )
                result.inspection = InputInspection(language=extraction.language)
                sources = collect_sources(extraction, text, run_id, previous_sources)
                seen = {source['fingerprint']: source['duplicate_of'] or source['id'] for source in previous_sources}
                for source in sources:
                    source['duplicate_of'] = seen.get(source['fingerprint'])
                    seen.setdefault(source['fingerprint'], source['id'])
            claims = resolve(previous_sources + sources)
            old_proposals = {row['id']: row for row in previous_claims if row['claim_type'] == 'proposal'}
            claims = [old_proposals.get(row['id'], row) if row['claim_type'] == 'proposal' else row for row in claims]
            result.source_count = len(sources)
            result.accepted_facts = sum(row['claim_type'] == 'fact' and row['status'] == 'accepted' for row in claims)
            result.active_constraints = sum(row['claim_type'] == 'constraint' and row['status'] == 'accepted' for row in claims)
            direct, affected, only_staff = area_changes(previous_claims, claims)
            result.direct_areas = [Area(area) for area in direct]
            if previous_plan is None or affected:
                plan = generate(claims, deadline, previous_plan, only_staff, affected)
                result.affected_areas = [Area(area) for area in (affected if previous_plan is not None else plan['areas'])]
                # The shared logistics/funding allocator intentionally rebuilds all six
                # sections for coupled resource changes. Report that work honestly.
                result.recalculated_areas = result.affected_areas if only_staff and previous_plan is not None else [Area(area) for area in plan['areas']]
                result.differences = {
                    area: {'previous': (previous_plan or {}).get('areas', {}).get(area, {}).get('summary'),
                           'current': section['summary'], 'previous_status': (previous_plan or {}).get('areas', {}).get(area, {}).get('status'),
                           'current_status': section['status'],
                           'changed_tables': {table: {'previous_rows': len(old), 'current_rows': len(rows)}
                                              for table, rows in section['tables'].items()
                                              if rows != (old := (previous_plan or {}).get('areas', {}).get(area, {}).get('tables', {}).get(table, []))}}
                    for area, section in plan['areas'].items() if section != (previous_plan or {}).get('areas', {}).get(area)
                }
                events.append({'event': 'planning', 'payload': {'direct_areas': direct,
                               'affected_areas': result.affected_areas, 'recalculated_areas': result.recalculated_areas, 'differences': result.differences,
                               'priority_policy': plan['priority_policy'], 'validation': plan['validation'],
                               'shortages': {area: section['shortages'] for area, section in plan['areas'].items()}}})
                for area in result.recalculated_areas:
                    events.append({'event': 'area_decisions', 'payload': plan['areas'][area]})
                if previous_plan is not None and not result.differences and all(
                    plan[key] == previous_plan.get(key) for key in ('operation_dates', 'validation', 'status')
                ):
                    plan = None
            decisions = evaluate_proposals(claims, {source['id'] for source in sources}, previous_plan, plan, deadline)
            result.rejected = sum(item['status'] == 'rejected' for item in decisions)
            result.unresolved_proposals = sum(item['status'] == 'unresolved' for item in decisions)
            events.extend({'event': 'proposal_decision', 'payload': item} for item in decisions)
            result.outcome = ('duplicate' if all(source['duplicate_of'] for source in sources) else
                              'partially_accepted' if result.rejected and plan is not None else 'rejected' if result.rejected else
                              'review_required' if result.unresolved_proposals and plan is None else
                              'processed' if previous_plan is None else 'updated' if plan is not None else 'no_change')
            old_state = {row['id']: (row['status'], row['reason']) for row in previous_claims}
            events.extend({'event': 'claim_resolution', 'payload': row} for row in claims
                          if old_state.get(row['id']) != (row['status'], row['reason']))
            events.extend({'event': 'source_message', 'payload': {key: source[key] for key in (
                'id', 'sender', 'date', 'inferred_date', 'duplicate_of', 'irrelevant', 'raw') if key in source}}
                for source in sources)
            if monotonic() >= deadline:
                raise TimeoutError
        result.status = "completed"
        record = result.model_dump(mode='json')
        store.commit_run(record, monotonic() - started, sources, claims, plan, events, deadline)
        result.plan_version = record['plan_version']
        result.current_plan_version = record['current_plan_version']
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
        result.status = 'failed'
        result.outcome = None
        result.error_code = "deadline"
        result.error = "Execution deadline reached."
    except asyncio.CancelledError:
        result.error_code = "cancelled"
        result.error = "Execution cancelled."
        raise
    except sqlite3.Error:
        result.status = 'failed'
        result.outcome = None
        result.error_code = 'persistence'
        result.error = 'SQLite could not commit the candidate update.'
    except Exception as exc:
        # A bad extraction or unforeseen planner error must not publish partial state.
        # Avoid leaking provider credentials or raw exception text into the public trace.
        result.status = 'failed'
        result.outcome = None
        result.error_code = 'processing_error'
        result.error = 'Candidate processing failed; previous committed state was preserved.'
        result.warnings.append(f'Internal failure type: {type(exc).__name__}.')
    finally:
        if result.status == "failed":
            result.plan_version = None
            result.current_plan_version = result.previous_plan_version
            result.inspection = None
            store.finish_run(result.model_dump(mode="json"), monotonic() - started)
    return result
