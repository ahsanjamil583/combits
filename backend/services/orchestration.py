import asyncio
from time import monotonic

import httpx

from backend.agents.reader import inspect_input
from backend.config import Settings
from backend.database.store import Store
from backend.schemas.execution import RunResult
from backend.services.model import ModelConfigurationError, ModelError, ModelService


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
    try:
        text = raw.decode("utf-8")
        if not text.strip().lstrip("\ufeff").strip():
            result.error_code = "invalid_input"
            result.error = "The input file is empty."
            return result
        async with asyncio.timeout(max(0, deadline - monotonic())):
            async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
                result.inspection = await inspect_input(
                    ModelService(settings, store, client), text=text, run_id=run_id,
                    deadline=deadline, call_limit=limit,
                )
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
    return result
