"""Application factory."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import AbstractAsyncContextManager, asynccontextmanager, contextmanager
from typing import Any

import httpx
from fastapi import FastAPI

from app.api import health, v1
from app.api.errors import register_error_handlers
from app.api.limits import Limits
from app.cache import ExactCache, Grounded
from app.core.config import Environment, Settings, load_settings
from app.core.logging import configure_logging
from app.flights import Flights
from app.ingestion import Pipeline
from app.providers.models import Models, Space
from app.providers.ollama import OllamaClient
from app.repositories.database import database

logger = logging.getLogger(__name__)

type _Lifespan = Callable[[Any], AbstractAsyncContextManager[Any]]

# Exceptions that steer execution and so must keep their type.
_CONTROL_FLOW = (asyncio.CancelledError, GeneratorExit, KeyboardInterrupt)


class StartupError(RuntimeError):
    """Stands in for an error whose details must not reach production logs."""


@contextmanager
def _withheld_error_details(stage: str, *, enabled: bool) -> Generator[None]:
    """Replace any failure with one that carries only the original type name.

    Servers print startup and shutdown failures themselves, as plain text that the
    log formatter cannot redact, so the exception has to be replaced at the source.
    """
    try:
        yield
    except BaseException as error:
        # BaseException: sys.exit("...") and exception groups carry text too.
        if not enabled:
            raise
        for kind in _CONTROL_FLOW:
            if isinstance(error, kind):
                raise kind() from None
        logger.error("Application %s failed", stage, exc_info=error)
        raise StartupError(
            f"Application {stage} failed: {type(error).__name__}"
        ) from None


def _guard_lifespan(inner: _Lifespan, *, enabled: bool) -> _Lifespan:
    @asynccontextmanager
    async def guarded(app: Any) -> AsyncGenerator[Any]:
        with _withheld_error_details("lifespan", enabled=enabled):
            async with inner(app) as state:
                yield state

    return guarded


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncGenerator[None]:
    settings: Settings = app.state.settings

    async with (
        httpx.AsyncClient(timeout=settings.ollama_timeout) as http_client,
        database(settings) as pool,
    ):
        app.state.pool = pool
        if pool:
            Space.configured(settings)
            Pipeline(size=settings.chunk_chars, overlap=settings.overlap_chars)
        ollama_client = OllamaClient(
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            client=http_client,
            num_ctx=settings.ollama_num_ctx,
            num_predict=settings.ollama_num_predict,
            keep_alive=settings.ollama_keep_alive,
            think=settings.ollama_think,
        )

        app.state.ollama_client = ollama_client
        app.state.models = Models(settings, http_client, ollama_client)
        app.state.cache = ExactCache(settings)
        app.state.flights = Flights[Grounded]()
        app.state.ready = True

        logger.info("Application started")

        try:
            yield
        finally:
            app.state.ready = False
            await app.state.flights.close()
            app.state.cache.clear()
            logger.info("Application stopped")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application. Settings are read from the environment if omitted."""
    settings = settings or load_settings()
    production = settings.environment is Environment.PRODUCTION
    configure_logging(settings.log_level, include_exception_messages=not production)

    with _withheld_error_details("construction", enabled=production):
        app = _build_app(settings)
        # Wrapped last, so that it also covers lifespans merged in from routers.
        app.router.lifespan_context = _guard_lifespan(
            app.router.lifespan_context, enabled=production
        )
    return app


def _build_app(settings: Settings) -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=_lifespan,
        # FastAPI's built-in OpenTelemetry would record unhandled exceptions and
        # validation failures outside the redacting log formatter. Enable it
        # deliberately if observability infrastructure is ever introduced.
        telemetry={
            "tracing": False,
            "metrics": False,
            "logs": False,
            "operation_spans": False,
            "auto_configure": False,
        },
    )
    app.state.settings = settings
    app.add_middleware(Limits, settings=settings)
    app.state.ready = False

    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(v1.router)
    return app
