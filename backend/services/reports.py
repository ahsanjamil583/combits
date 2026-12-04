import json
import tempfile
from pathlib import Path

from backend.database.store import Store
from backend.services.trace import summarize_usage


def trace(store: Store) -> dict:
    calls = store.calls()
    events = store.events()
    grouped = {}
    for event in events:
        if event['event'] in {'ingestion', 'input_inspection'}:
            grouped[event['run_id']] = event['payload']
    runs = []
    for run in store.history():
        real_calls = [call for call in calls if call['run_id'] == run['id']]
        changes = grouped.get(run['id'], {})
        runs.append(run | {'usage': summarize_usage(real_calls), 'model_areas': sorted({call['area'] for call in real_calls}),
                           'affected_areas': changes.get('affected_areas', []), 'rejected': changes.get('rejected', 0),
                           'differences': changes.get('differences', {}), 'outcome': changes.get('outcome') or run['status']})
    return {'runs': runs, 'model_calls': calls, 'events': events, 'cumulative_usage': summarize_usage(calls)}


def messages(store: Store) -> list[dict]:
    by_source = {}
    for claim in store.claims():
        by_source.setdefault(claim['source_id'], []).append(claim)
    output = []
    for source in store.sources():
        claims = by_source.get(source['id'], [])
        statuses = {row['status'] for row in claims}
        if source['duplicate_of']:
            status, reason = 'duplicate', f'Already received as {source["duplicate_of"]}.'
        elif source['irrelevant'] and not claims:
            status, reason = 'irrelevant', source['irrelevant']
        elif len(statuses) > 1:
            status, reason = 'partially_accepted' if 'accepted' in statuses else 'mixed', '; '.join(sorted(statuses))
        elif statuses:
            status = next(iter(statuses))
            reason = claims[0]['reason']
        else:
            status, reason = 'unresolved', 'No operational claim was extracted from this message.'
        output.append({key: value for key, value in source.items() if key not in ('facts', 'constraints', 'proposals')}
                      | {'status': status, 'reason': reason, 'claims': claims})
    return sorted([*output, *store.unsplit_messages()], key=lambda item: (item['run_id'], int(item['id'].partition('.')[2] or 0)))


def compact(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def plan_text(plan: dict | None) -> str:
    if plan is None:
        return 'ReliefOps AI | No committed plan\n'
    parts = ['ReliefOps AI | Final relief operation plan', f'Plan status: {plan["status"]}',
             'Operation dates: ' + ', '.join(plan['operation_dates']), plan['priority_policy']]
    for name, area in plan['areas'].items():
        parts.extend([f'{name.title()} | {area["status"]}', compact(area['summary'])])
        for table, rows in area['tables'].items():
            parts.extend([table.replace('_', ' ').title(), compact(rows)])
        parts.extend(['Shortages', compact(area['shortages'])])
    parts.extend(['Validation', compact(plan['validation'])])
    return '\n\n'.join(parts) + '\n'


def trace_text(report: dict) -> str:
    parts = ['ReliefOps AI | Execution trace']
    for run in report['runs']:
        parts.extend([f'Run {run["id"]} | {run["kind"]}', compact(run)])
        for call in report['model_calls']:
            if call['run_id'] == run['id']:
                parts.extend([f'Model call {call["number"]}', compact(call)])
        parts.extend(['Deterministic decisions', compact([event for event in report['events'] if event['run_id'] == run['id']])])
    parts.extend(['Cumulative reported token usage', compact(report['cumulative_usage'])])
    return '\n\n'.join(parts) + '\n'


def write_exports(store: Store, output: Path):
    report = trace(store)
    plan = store.latest_plan()
    output.mkdir(parents=True, exist_ok=True)
    exports = {'final_plan.json': compact(plan) + '\n', 'final_plan.txt': plan_text(plan),
               'full_trace.json': compact(report) + '\n', 'full_trace.txt': trace_text(report)}
    for name, data in exports.items():
        with tempfile.NamedTemporaryFile(mode='w', dir=output, encoding='utf-8', newline='\n', delete=False) as file:
            temp = Path(file.name)
            try:
                file.write(data)
            except OSError:
                file.close()
                temp.unlink(missing_ok=True)
                raise
        try:
            temp.replace(output / name)
        finally:
            temp.unlink(missing_ok=True)
