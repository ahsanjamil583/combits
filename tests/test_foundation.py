import asyncio
import json
from pathlib import Path

import httpx

from backend.config import Settings
from backend.database.store import Store
from backend.main import create_app
from backend.services.orchestration import ingest
from backend.services.trace import summarize_usage


def settings_for(tmp_path: Path, **overrides) -> Settings:
    return Settings(**{
        "_env_file": None,
        "api_key": None,
        "api_base_url": "http://127.0.0.1:9999/v1",
        "database_path": tmp_path / "test.sqlite3",
        "output_path": tmp_path / "output",
        "model": "requested-test-model",
        "model_retries": 1,
        **overrides,
    })


def provider_result(request=None, content=None) -> httpx.Response:
    if content is None:
        raw = json.loads(request.content)['messages'][-1]['content']
        content = json.dumps({'language': 'mixed', 'messages': [{'anchor': raw.strip()[:12]}]})
    return httpx.Response(200, json={
        "model": "reported-test-model",
        "usage": {"prompt_tokens": 17, "completion_tokens": 4, "total_tokens": 23},
        "choices": [{"message": {"content": content}}],
    })


def test_initial_and_update_preserve_input_and_provider_metadata(tmp_path):
    settings = settings_for(tmp_path)
    initial = b"\xef\xbb\xbfRoad open.\r\nAb pani kam hai.\r\n"
    update = b"  Waiting for supply confirmation.\n"
    sent = []

    def provider(request):
        sent.append(json.loads(request.content))
        assert request.url.path == "/v1/chat/completions"
        return provider_result(request)

    transport = httpx.MockTransport(provider)
    first = asyncio.run(ingest("initial.txt", initial, settings, transport=transport))
    second = asyncio.run(ingest("update.txt", update, settings, transport=transport))
    assert (first.kind, second.kind) == ("initial", "update")
    assert (first.status, second.status) == ("completed", "completed")
    assert first.inspection.language == "mixed"
    assert [entry["messages"][-1]["content"].encode() for entry in sent] == [initial, update]
    store = Store(settings.database_path)
    with store.connect() as db:
        assert [tuple(row) for row in db.execute("SELECT filename, raw FROM messages ORDER BY id")] == [
            ("initial.txt", initial), ("update.txt", update)
        ]
        assert db.execute("SELECT COUNT(*) FROM decision_logs WHERE event = 'ingestion'").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM plan_versions").fetchone()[0] == 1
    calls = store.calls()
    assert [call["number"] for call in calls] == [1, 2]
    assert all(call["area"] == "reading" and call["model"] == "reported-test-model" for call in calls)
    assert json.loads(json.loads(calls[0]["output"])["choices"][0]["message"]["content"])["language"] == "mixed"
    assert summarize_usage(calls)["reported_tokens"] == {
        "input_tokens": 34, "output_tokens": 8, "total_tokens": 46,
    }


def test_rate_limit_retry_is_recorded_and_update_budget_stops_second_attempt(tmp_path):
    settings = settings_for(tmp_path, update_max_calls=1)
    rate_limited = httpx.Response(429, headers={"Retry-After": "0"}, text="Too many requests")
    responses = iter([False, True, False])
    transport = httpx.MockTransport(lambda request: provider_result(request) if next(responses) else rate_limited)

    initial = asyncio.run(ingest("initial.txt", b"First message", settings, transport=transport))
    update = asyncio.run(ingest("update.txt", b"Second message", settings, transport=transport))
    assert initial.status == "completed"
    assert update.status == "failed"
    assert "budget exhausted" in update.error
    calls = Store(settings.database_path).calls()
    assert [call["status"] for call in calls] == ["http_error", "success", "http_error"]
    assert calls[0]["output"] == "Too many requests"
    assert calls[0]["total_tokens"] is None
    assert summarize_usage(calls)["calls_missing_usage"]["total_tokens"] == 2


def test_malformed_output_retries_and_keeps_reported_usage(tmp_path):
    settings = settings_for(tmp_path)
    responses = iter(["not json", None])
    result = asyncio.run(ingest(
        "message.txt", b"Field notes", settings,
        transport=httpx.MockTransport(lambda request: provider_result(request, next(responses))),
    ))
    calls = Store(settings.database_path).calls()
    assert result.status == "completed"
    assert [call["status"] for call in calls] == ["malformed_output", "success"]
    assert calls[0]["total_tokens"] == 23


def test_deadline_blocks_retry_after(tmp_path):
    settings = settings_for(tmp_path, initial_deadline=2)
    transport = httpx.MockTransport(
        lambda request: httpx.Response(429, headers={"Retry-After": "120"})
    )
    result = asyncio.run(ingest("message.txt", b"Road report", settings, transport=transport))
    assert result.status == "failed"
    assert "deadline" in result.error
    assert len(Store(settings.database_path).calls()) == 1


def test_slow_request_is_cancelled_and_traced(tmp_path):
    settings = settings_for(tmp_path, request_timeout=0.05, model_retries=0)

    async def slow_provider(request):
        await asyncio.sleep(3)
        return provider_result(request)

    result = asyncio.run(ingest(
        "message.txt", b"Road report", settings, transport=httpx.MockTransport(slow_provider)
    ))
    assert result.status == "failed"
    assert result.error == "Model request timed out."
    assert Store(settings.database_path).calls()[0]["status"] == "timeout"


def test_health_and_upload_without_credentials(tmp_path):
    settings = settings_for(tmp_path, api_base_url="https://api.groq.com/openai/v1")
    async def request_api():
        transport = httpx.ASGITransport(app=create_app(settings))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            health = await client.get("/api/health")
            assert health.json() == {"status": "ok", "database": "ok", "model_configured": False}
            invalid = await client.post("/api/ingest", files={"file": ("input.txt", b"\xff")})
            assert invalid.status_code == 422
            return await client.post("/api/ingest", files={"file": ("input.txt", b"Relief notice\r\n")})

    response = asyncio.run(request_api())
    assert response.status_code == 503
    assert response.json()["status"] == "failed"
    assert "GROQ_API_KEY" in response.json()["error"]
    assert Store(settings.database_path).calls() == []


def test_groq_payload_and_trace_hide_authorization(tmp_path):
    credential = 'test-credential-not-a-production-token'
    settings = settings_for(tmp_path, model='openai/gpt-oss-120b', api_key=credential)
    modes = []

    def provider(request):
        sent = json.loads(request.content)
        assert sent['reasoning_effort'] == 'low'
        assert request.headers['Authorization'] == f'Bearer {credential}'
        modes.append(sent['response_format']['type'])
        if len(modes) == 1:
            return httpx.Response(400, json={'error': {'code': 'json_validate_failed', 'message': 'schema rejected'},
                                             'credential': credential})
        return provider_result(request)

    result = asyncio.run(ingest('file.txt', b'Operational field data', settings, transport=httpx.MockTransport(provider)))
    assert result.status == 'completed'
    assert modes == ['json_schema', 'json_object']
    calls = Store(settings.database_path).calls()
    assert credential not in json.dumps(calls)
    assert '[redacted]' in calls[0]['output']
    assert calls[0]['total_tokens'] is None
    assert calls[1]['total_tokens'] == 23


def test_concurrent_ingest_returns_conflict(tmp_path):
    settings = settings_for(tmp_path)

    async def request_api():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(settings)), base_url='http://test') as client:
            return await client.post('/api/ingest', files={'file': ('upload.txt', b'Arrival notice')})

    with Store(settings.database_path).exclusive_run():
        assert asyncio.run(request_api()).status_code == 409


def test_truncated_response_does_not_commit_partial_plan(tmp_path):
    settings = settings_for(tmp_path, model_retries=0)

    def provider(request):
        response = provider_result(request).json()
        response['choices'][0]['finish_reason'] = 'length'
        return httpx.Response(200, json=response)

    result = asyncio.run(ingest('file.txt', b'These are field notes', settings, transport=httpx.MockTransport(provider)))
    store = Store(settings.database_path)
    assert result.status == 'failed' and store.latest_plan() is None
    assert 'output limit' in store.calls()[0]['error']


def test_grounding_preserves_boundaries_and_withholds_unverified_claim(tmp_path):
    settings = settings_for(tmp_path)
    raw = b'1\nNorthern Desk\nField office has 20 families.\n2\nVolunteer Board\nEight volunteers are available.\n'
    payload = {'language': 'english', 'messages': [
        {'anchor': '20 families', 'sender': 'Northern Desk', 'facts': [
            {'area': 'reading', 'property': 'family_count', 'value': 20, 'evidence': '20 families'},
            {'area': 'reading', 'property': 'population', 'value': 500, 'evidence': '500 people'},
        ]},
        {'anchor': 'volunteers are available', 'sender': 'Volunteer Board', 'authority': 'coordinator', 'facts': [
            {'area': 'shifts', 'property': 'volunteer_count', 'value': 8, 'evidence': 'Eight volunteers'},
        ]},
    ]}
    transport = httpx.MockTransport(lambda request: provider_result(request, json.dumps(payload)))
    result = asyncio.run(ingest('notes.txt', raw, settings, transport=transport))
    store = Store(settings.database_path)
    sources = store.sources()
    assert result.status == 'completed' and sources[1]['raw'].startswith('2\nVolunteer Board')
    assert ''.join(item['raw'] for item in sources).encode() == raw
    assert next(row for row in store.claims('fact') if row['property'] == 'population')['status'] == 'unresolved'
