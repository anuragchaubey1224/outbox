"""The periodic reply check.

Runs inside the API process rather than as a separate service: one container is easier
to deploy and keep alive, and the work is a handful of IMAP connections every few
minutes. The trade-off is that it assumes a single replica — two would poll the same
mailboxes in parallel, which the unique message_id makes harmless but wasteful. Move
this to its own process before scaling out.
"""

from __future__ import annotations

import asyncio
import logging

from app.config import settings
from app.core.users import all_active
from app.db.session import db_session
from app.pipeline.replies import poll_all
from app.telegram.notifier import notify_all

log = logging.getLogger(__name__)


def run_once() -> dict[str, int]:
    """One pass: read mailboxes, then push anything new. Safe to call by hand."""
    with db_session() as session:
        users = [u for u in all_active(session) if u.has_mail]
        if not users:
            return {"users": 0, "new": 0, "notified": 0}

        polled = poll_all(session, users)
        for error in polled.errors:
            log.warning("poll: %s", error)

        notified = notify_all(session, [u for u in users if u.telegram_chat_id])
        for error in notified.errors:
            log.warning("notify: %s", error)

        return {
            "users": len(users),
            "checked": polled.checked,
            "matched": polled.matched,
            "new": len(polled.new_replies),
            "notified": notified.sent,
        }


async def reply_loop(stop: asyncio.Event) -> None:
    """Poll on an interval until asked to stop.

    The blocking IMAP and model calls go to a thread so they cannot stall the event
    loop and make the webhook slow enough for Telegram to start retrying.
    """
    interval = max(settings.reply_poll_minutes, 1) * 60
    log.info("reply poller started, every %s minute(s)", settings.reply_poll_minutes)

    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
            return  # stop was set during the wait
        except TimeoutError:
            pass

        try:
            result = await asyncio.to_thread(run_once)
            if result.get("new"):
                log.info("reply poll: %s", result)
        except Exception:  # noqa: BLE001 — the loop must outlive one bad run
            log.exception("reply poll failed; will try again next interval")
