from fastapi import FastAPI

from app.config import get_settings
from app.logging_config import configure_logging
from app.ws.session import router as ws_router


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(title="English Tutor API", version="0.1.0")

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(ws_router)
    return app


app = create_app()
