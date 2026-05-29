import asyncio
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import structlog
import structlog.contextvars
from fastapi import FastAPI, Request

from app.api.router import api_router
from app.core.logging import configure_logging
from app.worker.outbox_relay import OutboxRelay

configure_logging()
logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    relay = OutboxRelay()
    relay_task = asyncio.create_task(relay.run())
    logger.info("app.started")
    try:
        yield
    finally:
        relay_task.cancel()
        try:
            await relay_task
        except asyncio.CancelledError:
            pass
        logger.info("app.stopped")


def create_app() -> FastAPI:
    application = FastAPI(
        title="Payment Service",
        version="1.0.0",
        lifespan=lifespan,
    )

    application.include_router(api_router)

    @application.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.middleware("http")
    async def request_id_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=str(uuid.uuid4()))
        return await call_next(request)

    return application


app = create_app()
