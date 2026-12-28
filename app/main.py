import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.ai.routes import ai_router
from app.api.router import api_router
from app.core.config import settings
from app.db.init_db import initialize_database
from app.incidents.routes import incident_router
from app.observability.logging import configure_logging, log_event
from app.observability.middleware import RequestTelemetryMiddleware
from app.observability.routes import observability_router
from app.topology.routes import topology_router


def create_app(*, run_startup: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        deployment_fields = {
            "app_version": settings.app_version,
            "deployment_id": settings.deployment_id,
            "git_commit": settings.git_commit,
            "environment": settings.environment,
            "instance_id": settings.instance_id,
            "component_id": settings.component_id,
        }
        log_event(logging.INFO, "application_starting", **deployment_fields)
        try:
            if run_startup:
                initialize_database()
            detector_task = None
            if run_startup and settings.auto_detection_enabled:
                import asyncio
                from app.incidents.detector import incident_detector

                detector_task = asyncio.create_task(
                    incident_detector.run_loop(settings.auto_detection_interval_seconds)
                )
            log_event(logging.INFO, "application_started", **deployment_fields)
            try:
                yield
            finally:
                if detector_task is not None:
                    detector_task.cancel()
        except Exception as exc:
            log_event(
                logging.ERROR,
                "application_startup_failed",
                **deployment_fields,
                exception_type=type(exc).__name__,
                error_message=str(exc),
            )
            raise
        finally:
            log_event(logging.INFO, "application_stopped", **deployment_fields)

    configure_logging()
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )
    application.add_middleware(RequestTelemetryMiddleware)
    application.include_router(api_router)
    application.include_router(incident_router)
    application.include_router(ai_router)
    application.include_router(observability_router)
    application.include_router(topology_router)
    return application


app = create_app()
