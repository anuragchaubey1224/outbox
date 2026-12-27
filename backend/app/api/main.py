"""The HTTP surface: the Telegram webhook and the dashboard's API."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import account, applications, telegram
from app.config import settings
from app.db.session import get_engine

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Creates the tables on first boot so a fresh deploy needs no extra step.
    get_engine()
    if not settings.api_key:
        log.warning(
            "API_KEY is unset — every dashboard request will be refused. "
            "Set it before this is reachable from anywhere but localhost."
        )
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="outbox",
        description="Turn a job post into a sent, tracked application.",
        version="0.1.0",
        lifespan=lifespan,
    )

    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(telegram.router)
    app.include_router(account.router)
    app.include_router(applications.router)

    @app.get("/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "model": settings.apply_model,
            "api_key_set": bool(settings.api_key),
            "telegram_ready": bool(
                settings.telegram_bot_token and settings.telegram_webhook_secret
            ),
        }

    return app


app = create_app()
