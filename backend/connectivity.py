import asyncio
import json
from time import monotonic

import httpx

from backend.agents.reader import inspect_input
from backend.config import ROOT, Settings
from backend.database.store import Store
from backend.services.model import ModelError, ModelService
from backend.services.trace import summarize_usage


async def probe() -> int:
    settings = Settings()
    if not settings.api_key or not settings.api_key.get_secret_value():
        print('Groq connectivity unverified. GROQ_API_KEY is missing.')
        return 2
    if settings.api_base_url.host != 'api.groq.com':
        print('Groq connectivity unverified. The configured base URL is outside Groq.')
        return 2
    settings = settings.model_copy(update={'model_retries': 0})
    store = Store(ROOT / 'runtime/data/connectivity.sqlite3')
    store.initialize()
    raw = b'This is an English language connectivity check.'
    run_id, message_id, kind = store.start_run('connectivity', raw)
    began = monotonic()
    result = {'run_id': run_id, 'message_id': message_id, 'kind': kind, 'status': 'failed', 'error': None}
    try:
        async with httpx.AsyncClient(follow_redirects=False) as client:
            inspection = await inspect_input(ModelService(settings, store, client), text=raw.decode(),
                                             run_id=run_id, deadline=began + settings.request_timeout, call_limit=1)
        result.update(status='completed', language=inspection.language)
    except ModelError as exc:
        result['error'] = str(exc)
    store.finish_run(result, monotonic() - began)
    calls = store.calls(run_id)
    print(json.dumps({**result, 'model': calls[-1]['model'] if calls else None, 'usage': summarize_usage(calls)}, indent=2))
    return int(result['status'] != 'completed')


if __name__ == '__main__':
    raise SystemExit(asyncio.run(probe()))
