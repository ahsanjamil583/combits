"""Release checks; all provider responses in these tests are simulated."""
import asyncio
import json

import httpx

from backend.database.store import Store
from backend.schemas.execution import Area
from backend.services.orchestration import ingest
from backend.services.reports import trace
from tests.test_foundation import provider_result, settings_for
from tests.test_operation import FIXTURES, structured_initial


def test_interrupted_attempt_recovery_keeps_plan_and_unknown_usage(tmp_path):
    settings = settings_for(tmp_path)
    transport = httpx.MockTransport(provider_result)
    assert asyncio.run(ingest('first.txt', b'First message', settings, transport=transport)).status == 'completed'
    store = Store(settings.database_path)
    baseline = store.latest_plan()
    with store.exclusive_run():
        run, _, _ = store.start_run('abandoned.txt', b'Interrupted report')
        number = store.reserve_call(run, Area.READING, {'model': 'fixture', 'messages': []}, 5)
    # The next real ingestion must recover the previous abandoned state.
    assert asyncio.run(ingest('first.txt', b'First message', settings, transport=transport)).outcome == 'duplicate'
    assert store.latest_plan() == baseline
    call = next(row for row in store.calls() if row['number'] == number)
    assert call['status'] == 'interrupted' and call['total_tokens'] is None
    report = trace(store)
    assert report['runs'][1]['status'] == 'failed'
    assert report['cumulative_usage']['usage_complete'] is False
    assert report['cumulative_usage']['calls_missing_usage']['total_tokens'] == 1


def test_upload_export_and_history_agree(tmp_path, monkeypatch):
    import backend.main as api
    settings = settings_for(tmp_path)
    def provider(request):
        return provider_result(request, json.dumps({'language': 'mixed', 'messages': structured_initial()}))
    async def test_ingest(filename, raw, config):
        return await ingest(filename, raw, config, transport=httpx.MockTransport(provider))
    monkeypatch.setattr(api, 'ingest', test_ingest)
    raw = (FIXTURES / 'river-relief.txt').read_bytes()
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.create_app(settings)), base_url='http://test') as client:
            assert (await client.get('/api/exports/plan')).status_code == 404
            result = await client.post('/api/ingest', files={'file': ('field.txt', raw, 'text/plain')})
            assert result.status_code == 200 and result.json()['status'] == 'completed'
            plan = (await client.get('/api/plan')).json()
            assert (await client.get('/api/dashboard')).json()['plan'] == plan
            assert (await client.get('/api/plan-versions/1')).json() == plan
            assert (await client.get('/api/plan-versions/999')).status_code == 404
            assert (await client.get('/api/plan/nonexistent')).status_code == 404
            for report, expected in [('plan', plan), ('trace', (await client.get('/api/trace')).json())]:
                download = await client.get('/api/exports/' + report)
                assert download.status_code == 200 and 'attachment' in download.headers['content-disposition']
                assert download.json() == expected
                assert (await client.get('/api/exports/' + report + '?format=txt')).status_code == 200
            assert (await client.post('/api/ingest', files={'file': ('same.txt', raw)})).json()['outcome'] == 'duplicate'
            assert (await client.get('/api/plan')).json() == plan
    asyncio.run(scenario())
    out = settings.output_path
    assert json.loads((out/'final_plan.json').read_text()) == Store(settings.database_path).latest_plan()
    assert json.loads((out/'full_trace.json').read_text()) == trace(Store(settings.database_path))
    assert json.loads((out/'validation_report.json').read_text())['plan_version'] == 1
    assert json.loads((out/'rejected_messages.json').read_text()) == []
    assert len(json.loads((out/'update_history.json').read_text())) == 2
