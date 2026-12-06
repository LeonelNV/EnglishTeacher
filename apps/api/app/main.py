from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import Settings, get_settings
from app.logging_config import configure_logging
from app.services.container import Container, build_container
from app.ws.session import router as ws_router


def create_app(container: Container | None = None) -> FastAPI:
    """`container` lets tests inject fake providers; by default it is built from settings."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings: Settings = container.settings if container else get_settings()
        configure_logging(settings.log_level)
        app.state.container = container or build_container(settings)
        yield

    app = FastAPI(title="English Tutor API", version="0.1.0", lifespan=lifespan)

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

    app.include_router(ws_router)
    return app


app = create_app()
