"""What the bot does with each update.

Every handler is written to be safe to run twice: Telegram redelivers on a timeout, and
the cost of a duplicate here is a duplicate application.
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import users as user_service
from app.core.users import mail_credentials, profile_of
from app.db.models import Application, ProcessedUpdate, Reply, User
from app.mail.provider import MailError
from app.mail.smtp_provider import SMTPProvider
from app.pipeline.run import redraft_from_extraction, run_pipeline
from app.pipeline.send import SendBlocked, send_stored_draft, store_draft
from app.schemas.job_post import JobPost
from app.telegram.client import Button, TelegramClient, TelegramError, keyboard
from app.telegram.format import blocked_message, draft_message, esc, sent_message

log = logging.getLogger(__name__)

HELP = (
    "<b>outbox</b>\n\n"
    "Send me a screenshot of a hiring post, or paste its text. I read it, pick a resume, "
    "write the email, fact-check it against your profile, and show you the draft. "
    "Nothing goes out until you press Send.\n\n"
    "<b>/status</b> — today's volume and what is waiting\n"
    "<b>/replies</b> — replies you have not dealt with\n"
    "<b>/help</b> — this message"
)


def already_processed(session: Session, update_id: int) -> bool:
    """Claim an update id, or report that someone already has."""
    session.add(ProcessedUpdate(update_id=update_id))
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        return True
    return False


def _draft_keyboard(application_id: int) -> dict[str, Any]:
    return keyboard(
        [
            Button("✅ Send", f"send:{application_id}"),
            Button("🔁 Rewrite", f"redo:{application_id}"),
        ],
        [Button("🗑 Discard", f"discard:{application_id}")],
    )


def _reply_keyboard(reply_id: int) -> dict[str, Any]:
    return keyboard(
        [
            Button("✅ Send reply", f"rsend:{reply_id}"),
            Button("✓ Mark handled", f"rdone:{reply_id}"),
        ]
    )


# --- messages -------------------------------------------------------------


def handle_message(
    session: Session, bot: TelegramClient, message: dict[str, Any]
) -> None:
    chat_id = message["chat"]["id"]
    text = (message.get("text") or message.get("caption") or "").strip()

    user = user_service.get_by_telegram(session, chat_id)
    if user is None:
        _greet_stranger(bot, chat_id, message)
        return

    if text.startswith("/"):
        _handle_command(session, bot, user, chat_id, text)
        return

    photos = message.get("photo") or []
    document = message.get("document") or {}

    if photos:
        if message.get("media_group_id"):
            bot.send_message(
                chat_id,
                "I read screenshots one at a time, so an album only gets its first image "
                "used. Send the clearest single screenshot, or paste the post text.",
            )
        # Telegram sends several sizes; the last is the largest.
        _draft_from_photo(session, bot, user, chat_id, photos[-1]["file_id"], note=text or None)
        return

    if document and str(document.get("mime_type", "")).startswith("image/"):
        _draft_from_photo(session, bot, user, chat_id, document["file_id"], note=text or None)
        return

    if len(text) < 40:
        bot.send_message(
            chat_id,
            "That is too short to be a job post. Send a screenshot, or paste the whole post.",
        )
        return

    _draft_from_text(session, bot, user, chat_id, text)


def _greet_stranger(bot: TelegramClient, chat_id: int, message: dict[str, Any]) -> None:
    """Unknown chats get their id and nothing else.

    Linking is deliberately manual: the bot sends mail as whoever it is linked to, so
    self-service signup here would let a stranger send mail from someone's mailbox.
    """
    name = (message.get("from") or {}).get("first_name", "there")
    bot.send_message(
        chat_id,
        f"Hi {esc(name)} — this bot is not linked to an account yet.\n\n"
        f"Your chat id is <code>{chat_id}</code>.\n\n"
        "Whoever runs this instance links it with:\n"
        f"<code>uv run python cli.py telegram-link --chat-id {chat_id} "
        "--email you@example.com</code>",
    )


def _handle_command(
    session: Session, bot: TelegramClient, user: User, chat_id: int, text: str
) -> None:
    command = text.split()[0].lstrip("/").split("@")[0].lower()

    if command in {"start", "help"}:
        bot.send_message(chat_id, HELP)
        return

    if command == "status":
        from app.db.repo import stats

        data = stats(session, user_id=user.id)
        pending = session.scalars(
            select(Application).where(
                Application.user_id == user.id, Application.status == "drafted"
            )
        ).all()
        bot.send_message(
            chat_id,
            f"<b>{esc(user.full_name)}</b>\n"
            f"sent today: {data['sent_last_24h']}/{user.daily_cap}\n"
            f"applications: {data['total']}\n"
            f"drafts waiting: {len(pending)}\n"
            f"mailbox: {esc(user.mail_address) if user.has_mail else 'not connected'}",
        )
        return

    if command == "replies":
        from app.db.repo import recent_replies

        rows = recent_replies(session, 10, user_id=user.id, unhandled_only=True)
        if not rows:
            bot.send_message(chat_id, "Nothing waiting.")
            return
        from app.telegram.format import reply_notification

        for reply in rows:
            record = session.get(Application, reply.application_id)
            if record is None:
                continue
            bot.send_message(
                chat_id, reply_notification(reply, record), reply_markup=_reply_keyboard(reply.id)
            )
        return

    bot.send_message(chat_id, f"I do not know /{esc(command)}. Try /help.")


def _draft_from_photo(
    session: Session,
    bot: TelegramClient,
    user: User,
    chat_id: int,
    file_id: str,
    *,
    note: str | None,
) -> None:
    try:
        data = bot.download_file(file_id)
    except TelegramError as exc:
        bot.send_message(chat_id, f"Could not fetch that image: {esc(exc)}")
        return

    # The pipeline reads from disk; the file is deleted as soon as it has been read.
    with tempfile.TemporaryDirectory(prefix="outbox-") as tmp:
        path = Path(tmp) / "post.png"
        path.write_bytes(data)
        _run_and_offer(session, bot, user, chat_id, [path], note=note)


def _draft_from_text(
    session: Session, bot: TelegramClient, user: User, chat_id: int, text: str
) -> None:
    _run_and_offer(session, bot, user, chat_id, text, note=None)


def _run_and_offer(
    session: Session,
    bot: TelegramClient,
    user: User,
    chat_id: int,
    source: str | list[Path],
    *,
    note: str | None,
) -> None:
    bot.send_chat_action(chat_id)
    profile = profile_of(user)

    try:
        pkg = run_pipeline(source, note=note, profile=profile)
    except Exception as exc:  # noqa: BLE001 — the person needs an answer, not a stack trace
        log.exception("pipeline failed for chat %s", chat_id)
        bot.send_message(chat_id, f"That did not work: {esc(exc)}")
        return

    if pkg.stopped_at == "validate":
        bot.send_message(chat_id, blocked_message(pkg.stop_reason or "Could not use this post."))
        return
    if pkg.stopped_at == "guard":
        bot.send_message(
            chat_id,
            blocked_message(
                (pkg.stop_reason or "")
                + "\n\nThe draft claimed something your profile does not support, so it "
                "was not kept."
            ),
        )
        return

    try:
        record, decision = store_draft(session, pkg, user)
    except SendBlocked as exc:
        bot.send_message(chat_id, blocked_message(str(exc)))
        return

    session.commit()
    bot.send_message(
        chat_id, draft_message(pkg, record, decision), reply_markup=_draft_keyboard(record.id)
    )


# --- buttons ---------------------------------------------------------------


def handle_callback(
    session: Session, bot: TelegramClient, callback: dict[str, Any]
) -> None:
    data = callback.get("data") or ""
    message = callback.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    message_id = message.get("message_id")
    callback_id = callback["id"]

    user = user_service.get_by_telegram(session, chat_id) if chat_id else None
    if user is None:
        bot.answer_callback(callback_id, "This chat is not linked to an account.", alert=True)
        return

    action, _, raw_id = data.partition(":")
    if not raw_id.isdigit():
        bot.answer_callback(callback_id, "Unrecognised button.")
        return
    target = int(raw_id)

    handlers = {
        "send": _cb_send,
        "redo": _cb_redo,
        "discard": _cb_discard,
        "rsend": _cb_reply_send,
        "rdone": _cb_reply_done,
    }
    handler = handlers.get(action)
    if handler is None:
        bot.answer_callback(callback_id, "Unrecognised button.")
        return

    handler(session, bot, user, chat_id, message_id, callback_id, target)


def _owned_application(session: Session, user: User, application_id: int) -> Application | None:
    record = session.get(Application, application_id)
    if record is None or record.user_id != user.id:
        return None
    return record


def _cb_send(
    session: Session,
    bot: TelegramClient,
    user: User,
    chat_id: int,
    message_id: int,
    callback_id: str,
    application_id: int,
) -> None:
    record = _owned_application(session, user, application_id)
    if record is None:
        bot.answer_callback(callback_id, "That draft is gone.", alert=True)
        return
    if record.status == "sent":
        bot.answer_callback(callback_id, "Already sent.")
        bot.edit_message(chat_id, message_id, sent_message(record))
        return

    if not user.has_mail:
        bot.answer_callback(callback_id, "No mailbox connected yet.", alert=True)
        return

    bot.answer_callback(callback_id, "Sending…")
    try:
        address, password = mail_credentials(user)
        provider = SMTPProvider(username=address, password=password)
        send_stored_draft(session, record, provider, profile_of(user))
        session.commit()
    except (SendBlocked, MailError) as exc:
        session.commit()
        bot.edit_message(chat_id, message_id, blocked_message(str(exc)))
        return
    except Exception as exc:  # noqa: BLE001
        log.exception("send failed for application %s", application_id)
        bot.edit_message(chat_id, message_id, blocked_message(f"Send failed: {exc}"))
        return

    bot.edit_message(chat_id, message_id, sent_message(record))


def _cb_redo(
    session: Session,
    bot: TelegramClient,
    user: User,
    chat_id: int,
    message_id: int,
    callback_id: str,
    application_id: int,
) -> None:
    record = _owned_application(session, user, application_id)
    if record is None or record.status == "sent":
        bot.answer_callback(callback_id, "Nothing to rewrite.", alert=True)
        return

    bot.answer_callback(callback_id, "Rewriting…")
    profile = profile_of(user)
    post = JobPost.model_validate_json(record.extraction_json)

    try:
        pkg = redraft_from_extraction(post, profile)
    except Exception as exc:  # noqa: BLE001
        log.exception("redraft failed for application %s", application_id)
        bot.send_message(chat_id, f"Could not rewrite that: {esc(exc)}")
        return

    if pkg.draft is None:
        bot.send_message(chat_id, blocked_message(pkg.stop_reason or "The rewrite was rejected."))
        return

    record.subject = pkg.draft.subject
    record.body = pkg.draft.body
    record.cost_usd = (record.cost_usd or 0.0) + pkg.spend.total_usd
    if pkg.choice:
        record.resume_id = pkg.choice.resume_id
    session.commit()

    from app.pipeline.send import precheck

    decision = precheck(session, pkg, user)
    bot.edit_message(
        chat_id, message_id, draft_message(pkg, record, decision),
        reply_markup=_draft_keyboard(record.id),
    )


def _cb_discard(
    session: Session,
    bot: TelegramClient,
    user: User,
    chat_id: int,
    message_id: int,
    callback_id: str,
    application_id: int,
) -> None:
    record = _owned_application(session, user, application_id)
    if record is None:
        bot.answer_callback(callback_id, "Already gone.")
        return
    if record.status == "sent":
        bot.answer_callback(callback_id, "That one was already sent.", alert=True)
        return

    # Kept rather than deleted: the row is also the duplicate marker, so discarding it
    # outright would let the same post be drafted again on the next reshare.
    record.status = "discarded"
    session.commit()
    bot.answer_callback(callback_id, "Discarded.")
    bot.edit_message(
        chat_id, message_id,
        f"🗑 <b>Discarded</b> — {esc(record.role_title or 'role')}"
        + (f" at {esc(record.company)}" if record.company else ""),
    )


def _owned_reply(session: Session, user: User, reply_id: int) -> Reply | None:
    reply = session.get(Reply, reply_id)
    if reply is None or reply.user_id != user.id:
        return None
    return reply


def _cb_reply_send(
    session: Session,
    bot: TelegramClient,
    user: User,
    chat_id: int,
    message_id: int,
    callback_id: str,
    reply_id: int,
) -> None:
    reply = _owned_reply(session, user, reply_id)
    if reply is None or not reply.suggested_reply:
        bot.answer_callback(callback_id, "Nothing to send.", alert=True)
        return
    if reply.handled:
        bot.answer_callback(callback_id, "Already dealt with.")
        return

    record = session.get(Application, reply.application_id)
    if record is None:
        bot.answer_callback(callback_id, "The application is gone.", alert=True)
        return

    bot.answer_callback(callback_id, "Sending…")
    profile = profile_of(user)
    try:
        address, password = mail_credentials(user)
        provider = SMTPProvider(username=address, password=password)
        from app.mail.mime import build_message

        subject = (
            reply.subject
            if reply.subject.lower().startswith("re:")
            else f"Re: {reply.subject}"
        )
        message = build_message(
            profile=profile,
            to_email=reply.from_email,
            to_name=reply.from_name,
            subject=subject,
            body=reply.suggested_reply,
            attachment=None,
            from_address=address,
        )
        # Thread the response onto what they sent us.
        if reply.message_id:
            message["In-Reply-To"] = reply.message_id
            message["References"] = reply.message_id
        provider.send(message)
    except (MailError, Exception) as exc:  # noqa: BLE001
        log.exception("reply send failed for reply %s", reply_id)
        bot.edit_message(chat_id, message_id, blocked_message(f"Could not send: {exc}"))
        return

    reply.handled = True
    session.commit()
    bot.edit_message(
        chat_id, message_id, f"✅ <b>Replied</b> to <code>{esc(reply.from_email)}</code>"
    )


def _cb_reply_done(
    session: Session,
    bot: TelegramClient,
    user: User,
    chat_id: int,
    message_id: int,
    callback_id: str,
    reply_id: int,
) -> None:
    reply = _owned_reply(session, user, reply_id)
    if reply is None:
        bot.answer_callback(callback_id, "Already gone.")
        return
    reply.handled = True
    session.commit()
    bot.answer_callback(callback_id, "Marked handled.")
    bot.edit_message(chat_id, message_id, f"✓ <b>Handled</b> — {esc(reply.summary)}")
