import sqlite3
from typing import Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from backend.config import Settings
from backend.database.store import RunBusyError, Store
from backend.planners.inputs import AREAS
from backend.services.orchestration import CredentialInInputError, ingest
from backend.services.reports import messages, plan_text, trace, trace_text


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="ReliefOps AI")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.get("/api/health")
    def health():
        try:
            Store(settings.database_path).initialize()
        except (OSError, sqlite3.Error):
            return JSONResponse({"status": "unavailable", "database": "unavailable"}, status_code=503)
        return {"status": "ok", "database": "ok", "model_configured": settings.has_model_access}

    @app.post("/api/ingest")
    async def upload(file: UploadFile = File(...)):
        try:
            raw = await file.read()
            result = await ingest(file.filename or "messages.txt", raw, settings)
        except RunBusyError as exc:
            raise HTTPException(409, str(exc)) from exc
        except CredentialInInputError as exc:
            raise HTTPException(422, str(exc)) from exc
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(503, "Unable to read the upload or access the database.") from exc
        finally:
            await file.close()
        statuses = {None: 200, "invalid_input": 422, "model_unconfigured": 503, "deadline": 504, 'persistence': 503, 'processing_error': 500}
        return JSONResponse(result.model_dump(mode="json"), status_code=statuses.get(result.error_code, 502))

    def session() -> Store:
        store = Store(settings.database_path)
        store.initialize()
        return store

    @app.get('/api/dashboard')
    def dashboard():
        store = session()
        with store.snapshot() as view:
            plan = view.latest_plan()
            recent = messages(view)[-6:][::-1]
            execution = trace(view)
            return {'plan': plan, 'recent_messages': [{key: item.get(key) for key in (
                'id', 'sender', 'date', 'filename', 'status', 'reason')} for item in recent],
                    'usage': execution['cumulative_usage'], 'latest_run': execution['runs'][-1] if execution['runs'] else None}

    @app.get('/api/plan')
    def current_plan():
        return session().latest_plan()

    @app.get('/api/plan/{area}')
    def plan_area(area: str):
        if area not in AREAS:
            raise HTTPException(404, 'Unknown planning area.')
        plan = session().latest_plan()
        return plan['areas'][area] if plan else None

    @app.get('/api/messages')
    def message_center():
        return messages(session())

    @app.get('/api/facts')
    def facts():
        return session().claims('fact')

    @app.get('/api/constraints')
    def constraints():
        return session().claims('constraint')

    @app.get('/api/trace')
    def execution_trace():
        return trace(session())

    @app.get('/api/updates')
    def updates():
        return trace(session())['runs']

    @app.get('/api/validation')
    def validation():
        store = session()
        with store.snapshot() as view:
            plan = view.latest_plan()
            return {'status': plan['status'] if plan else None, 'checks': plan['validation'] if plan else [],
                    'constraints': view.claims('constraint'), 'proposals': view.claims('proposal')}

    @app.get('/api/plan-versions/{version}')
    def historical_plan(version: int):
        plan = session().plan_version(version)
        if plan is None:
            raise HTTPException(404, 'Plan version not found.')
        return plan

    @app.get('/api/exports/{report}')
    def export(report: Literal['plan', 'trace'], format: Literal['json', 'txt'] = 'json'):
        store = session()
        if report == 'plan':
            data = store.latest_plan()
            name = 'final_plan'
            if data is None:
                raise HTTPException(404, 'No plan is available yet.')
        else:
            data = trace(store)
            name = 'full_trace'
        headers = {'Content-Disposition': f'attachment; filename="{name}.{format}"'}
        if format == 'txt':
            return PlainTextResponse(plan_text(data) if report == 'plan' else trace_text(data), headers=headers)
        return JSONResponse(data, headers=headers)

    return app
