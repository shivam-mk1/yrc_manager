import logging
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError

from yrc.core.config import get_settings
from yrc.core.db import SCHEMA_REVISION, get_engine
from yrc.core.errors import ServiceError
from yrc.core.logging import protect_access_logs
from yrc.modules.audit.router import router as audit_router
from yrc.modules.auth.router import router as auth_router
from yrc.modules.backups.router import router as backups_router
from yrc.modules.donations.router import router as donations_router
from yrc.modules.donors.router import router as donors_router
from yrc.modules.events.router import router as events_router
from yrc.modules.files.router import router as files_router
from yrc.modules.meetings.router import router as meetings_router
from yrc.modules.notices.router import file_router as notice_files_router
from yrc.modules.notices.router import router as notices_router
from yrc.modules.notifications.router import device_router
from yrc.modules.notifications.router import router as notifications_router
from yrc.modules.ocr.router import router as ocr_router
from yrc.modules.public_media.router import router as public_media_router
from yrc.modules.reports.router import router as reports_router
from yrc.modules.requests.coordination_router import router as coordination_router
from yrc.modules.requests.router import router as requests_router
from yrc.modules.tasks.router import router as tasks_router
from yrc.modules.users.router import router as users_router
from yrc.modules.volunteers.router import router as volunteers_router

logger = logging.getLogger("yrc.api")


def create_app() -> FastAPI:
    protect_access_logs()
    settings = get_settings()
    app = FastAPI(
        title="YRC KIIT API",
        version="0.1.0",
        docs_url="/api/docs" if settings.enable_api_docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.enable_api_docs else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def response_security(request: Request, call_next):
        request_id = str(uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return JSONResponse(
            status_code=exc.status, content={"detail": exc.message}, headers=headers
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # FastAPI's default includes invalid input values (including secrets).
        errors = [
            {"loc": e["loc"], "type": e["type"], "msg": "Invalid value"} for e in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.exception_handler(IntegrityError)
    async def conflict(request: Request, exc: IntegrityError):
        return JSONResponse(status_code=409, content={"detail": "Conflicting or invalid record"})

    @app.exception_handler(OperationalError)
    async def unavailable(request: Request, exc: OperationalError):
        logger.warning("Database temporarily unavailable")
        return JSONResponse(status_code=503, content={"detail": "Service temporarily unavailable"})

    @app.get("/health/live", include_in_schema=False)
    def live():
        return {"status": "ok"}

    @app.get("/health/ready", include_in_schema=False)
    def ready(engine: Annotated[Engine, Depends(get_engine)]):
        # Liveness does not imply readiness. A reachable but unmigrated DB is not ready.
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1")).scalar_one()
                revisions = conn.execute(text("SELECT version_num FROM alembic_version"))
                if set(revisions.scalars()) != {SCHEMA_REVISION}:
                    return JSONResponse(status_code=503, content={"status": "unavailable"})
        except SQLAlchemyError:
            return JSONResponse(status_code=503, content={"status": "unavailable"})
        return {"status": "ready"}

    app.include_router(public_media_router, prefix="/api/v1")
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(users_router, prefix="/api/v1")
    app.include_router(audit_router, prefix="/api/v1")
    app.include_router(files_router, prefix="/api/v1")
    app.include_router(ocr_router, prefix="/api/v1")
    app.include_router(requests_router, prefix="/api/v1")
    app.include_router(coordination_router, prefix="/api/v1")
    app.include_router(notifications_router, prefix="/api/v1")
    app.include_router(device_router, prefix="/api/v1")
    app.include_router(donations_router, prefix="/api/v1")
    app.include_router(donors_router, prefix="/api/v1")
    app.include_router(volunteers_router, prefix="/api/v1")
    app.include_router(events_router, prefix="/api/v1")
    app.include_router(tasks_router, prefix="/api/v1")
    app.include_router(meetings_router, prefix="/api/v1")
    app.include_router(notices_router, prefix="/api/v1")
    app.include_router(notice_files_router, prefix="/api/v1")
    app.include_router(backups_router, prefix="/api/v1")
    app.include_router(reports_router, prefix="/api/v1")
    return app
