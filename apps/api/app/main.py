import asyncio
import logging
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from app.config import Settings, get_settings
from app.logging_config import configure_logging
from app.routes import router as api_router
from app.services.container import Container, build_container
from app.ws.session import router as ws_router

log = logging.getLogger(__name__)
_background: set[asyncio.Task[None]] = set()


async def _warm_up_llms(container: Container) -> None:
    for client in {id(c): c for c in (container.tutor_llm, container.background_llm)}.values():
        try:
            await client.warm_up()
        except Exception:
            log.exception("llm warm-up failed", extra={"model": client.model})


def _in_background(coro: Coroutine[Any, Any, None]) -> None:
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)


def create_app(container: Container | None = None) -> FastAPI:
    """`container` lets tests inject fake providers; by default it is built from settings."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings: Settings = container.settings if container else get_settings()
        configure_logging(settings.log_level)
        # Loads the speech models: blocking, tens of seconds the first time (downloads).
        app.state.container = container or await asyncio.to_thread(build_container, settings)
        _in_background(_warm_up_llms(app.state.container))
        yield

    app = FastAPI(title="English Tutor API", version="2.0.0", lifespan=lifespan)

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/budget")
    async def budget() -> dict[str, float]:
        guard = app.state.container.budget
        return {
            "spent_usd": round(guard.spent(), 6),
            "limit_usd": guard.limit_usd,
            "stop_at_usd": guard.limit_usd - guard.margin_usd,
        }

    @app.post("/api/warmup")
    async def warmup() -> dict[str, bool]:
        """Called by the web page on load: preloads a local tutor model (Ollama)."""
        _in_background(_warm_up_llms(app.state.container))
        return {"local_llm": app.state.container.tutor_llm.provider.is_local}

    app.include_router(api_router)
    app.include_router(ws_router)
    return app


app = create_app()
