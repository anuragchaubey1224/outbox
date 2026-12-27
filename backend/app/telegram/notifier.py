"""Push recorded replies to Telegram.

Kept apart from the poller so that a Telegram outage cannot lose a reply: polling
records first, notifying is a separate pass over whatever has not been delivered yet.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.db.models import Application, Reply, User, utcnow
from app.db.repo import unnotified_replies
from app.telegram.client import Button, TelegramClient, TelegramError, keyboard
from app.telegram.format import reply_notification

log = logging.getLogger(__name__)

# Automated receipts are recorded but not pushed — a phone buzz for "we got your
# application" trains people to ignore the ones that matter.
QUIET_KINDS = {"auto_acknowledgement", "out_of_office", "not_about_application"}


@dataclass
class NotifyResult:
    sent: int = 0
    suppressed: int = 0
    errors: list[str] = field(default_factory=list)


def _buttons(reply: Reply) -> dict:
    row = [Button("✓ Mark handled", f"rdone:{reply.id}")]
    if reply.suggested_reply:
        row.insert(0, Button("✅ Send reply", f"rsend:{reply.id}"))
    return keyboard(row)


def notify_user(session: Session, bot: TelegramClient, user: User) -> NotifyResult:
    result = NotifyResult()
    if not user.telegram_chat_id:
        return result

    for reply in unnotified_replies(session, user_id=user.id):
        if reply.kind in QUIET_KINDS:
            reply.notified_at = utcnow()
            result.suppressed += 1
            continue

        record = session.get(Application, reply.application_id)
        if record is None:
            reply.notified_at = utcnow()
            continue

        try:
            bot.send_message(
                user.telegram_chat_id,
                reply_notification(reply, record),
                reply_markup=_buttons(reply),
            )
        except TelegramError as exc:
            # Left unnotified on purpose, so the next run tries again.
            log.warning("could not notify %s: %s", user.email, exc)
            result.errors.append(f"{user.email}: {exc}")
            continue

        reply.notified_at = utcnow()
        result.sent += 1

    session.flush()
    return result


def notify_all(session: Session, users: list[User]) -> NotifyResult:
    combined = NotifyResult()
    try:
        bot = TelegramClient()
    except TelegramError as exc:
        combined.errors.append(str(exc))
        return combined

    for user in users:
        one = notify_user(session, bot, user)
        combined.sent += one.sent
        combined.suppressed += one.suppressed
        combined.errors.extend(one.errors)
    return combined
