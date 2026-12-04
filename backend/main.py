import sqlite3

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.config import Settings
from backend.database.store import Store
from backend.services.orchestration import ingest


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
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(503, "Unable to read the upload or access the database.") from exc
        finally:
            await file.close()
        statuses = {None: 200, "invalid_input": 422, "model_unconfigured": 503, "deadline": 504}
        return JSONResponse(result.model_dump(mode="json"), status_code=statuses.get(result.error_code, 502))

    return app
