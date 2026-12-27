"""The Telegram webhook.

Telegram expects a quick 200 and retries anything slower, but drafting an application
takes tens of seconds. So the update id is claimed synchronously — that is what makes a
retry harmless — and the work itself runs after the response has gone out.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, status

from app.config import settings
from app.db.session import db_session
from app.telegram.client import TelegramClient, TelegramError
from app.telegram.handlers import already_processed, handle_callback, handle_message

log = logging.getLogger(__name__)

router = APIRouter(prefix="/telegram", tags=["telegram"])


def _process(update: dict) -> None:
    """Runs after the response. Opens its own session; the request's is already closed."""
    try:
        bot = TelegramClient()
    except TelegramError:
        log.exception("bot token missing while processing an update")
        return

    try:
        with db_session() as session:
            if "message" in update:
                handle_message(session, bot, update["message"])
            elif "callback_query" in update:
                handle_callback(session, bot, update["callback_query"])
    except Exception:  # noqa: BLE001 — a background task must not take the server down
        log.exception("failed to process update %s", update.get("update_id"))


@router.post("/webhook")
async def webhook(
    request: Request,
    background: BackgroundTasks,
    x_telegram_bot_api_secret_token: str = Header(default=""),
) -> dict[str, bool]:
    if not settings.telegram_webhook_secret:
        # Refusing is the safe failure: without the secret we cannot tell Telegram's
        # deliveries from anyone else's, and this endpoint sends mail.
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "TELEGRAM_WEBHOOK_SECRET is not set, so webhook deliveries are refused.",
        )
    if x_telegram_bot_api_secret_token != settings.telegram_webhook_secret:
        log.warning("webhook called with a bad secret token")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad secret token.")

    update = await request.json()
    update_id = update.get("update_id")
    if not isinstance(update_id, int):
        return {"ok": True}

    with db_session() as session:
        if already_processed(session, update_id):
            log.info("update %s was already handled; ignoring the redelivery", update_id)
            return {"ok": True}

    background.add_task(_process, update)
    return {"ok": True}
