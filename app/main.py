"""FastAPI application entry point."""

from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.config import get_settings
from app.utils.logging import logger
from app.api.health import router as health_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    import asyncio
    import os
    settings = get_settings()
    logger.info(
        f"Server startup: {settings.PROJECT_NAME} v{settings.VERSION} "
        f"in {settings.ENVIRONMENT} mode."
    )
    from app.database.database import init_db
    init_db()
    logger.info("Database initialized successfully.")

    polling_task = None
    stop_polling = None
    enable_polling = (os.getenv("ENABLE_APP_TELEGRAM_POLLING") or "false").strip().lower() in ("true", "1", "yes")
    if enable_polling and not os.getenv("PYTEST_CURRENT_TEST"):
        # Start Telegram interactive bot polling listener ONLY when explicitly enabled
        from app.services.telegram import TelegramService
        telegram_service = TelegramService()
        stop_polling = asyncio.Event()
        polling_task = asyncio.create_task(telegram_service.run_polling(stop_polling))

    yield

    if stop_polling is not None:
        stop_polling.set()
    if polling_task is not None:
        polling_task.cancel()
        try:
            await polling_task
        except (asyncio.CancelledError, Exception):
            pass
    logger.info("Server shutdown completed.")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        lifespan=lifespan,
    )

    # Register routers
    app.include_router(health_router)
    from app.api.webhook import router as webhook_router
    app.include_router(webhook_router)

    return app


app = create_app()
