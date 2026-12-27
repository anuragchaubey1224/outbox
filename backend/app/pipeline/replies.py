"""Find replies to applications, work out what they mean, and record them.

The poller re-reads an overlapping window every run rather than trusting a watermark to
the second — a missed reply is a missed interview, a re-read one is a database conflict
that costs nothing.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.core.llm import Spend, parse_structured
from app.core.users import mail_credentials, profile_of
from app.db.models import Application, Reply, User, utcnow
from app.mail.imap_reader import IMAPReader, IncomingMessage
from app.pipeline.prompts import REPLY_SYSTEM
from app.schemas.profile import Profile
from app.schemas.reply import ReplyAnalysis

log = logging.getLogger(__name__)

# How far back to look when a mailbox has never been polled.
FIRST_RUN_LOOKBACK = timedelta(days=14)
# Overlap added to every subsequent poll, to cover clock skew and same-day granularity.
WINDOW_OVERLAP = timedelta(days=1)


@dataclass
class PollResult:
    checked: int = 0
    matched: int = 0
    new_replies: list[Reply] = field(default_factory=list)
    skipped_duplicates: int = 0
    errors: list[str] = field(default_factory=list)
    spend: Spend = field(default_factory=Spend)


def analyse_reply(
    message: IncomingMessage,
    application: Application,
    profile: Profile,
    *,
    spend: Spend | None = None,
) -> ReplyAnalysis:
    system = (
        REPLY_SYSTEM
        + "\n\n=== CANDIDATE FACTS (the only permitted source of claims) ===\n"
        + profile.facts_block()
    )
    content = (
        "The candidate applied with this email:\n"
        f"<sent subject=\"{application.subject}\">\n{application.body}\n</sent>\n\n"
        f"This reply came back from {message.from_name or message.from_email} "
        f"<{message.from_email}>:\n"
        f"<reply subject=\"{message.subject}\">\n{message.body}\n</reply>"
    )
    return parse_structured(
        step="reply",
        system=system,
        content=content,
        output_model=ReplyAnalysis,
        effort=settings.apply_effort_draft,
        spend=spend,
    )


def _sent_applications(session: Session, user: User) -> list[Application]:
    return list(
        session.scalars(
            select(Application).where(
                Application.user_id == user.id, Application.status == "sent"
            )
        )
    )


def _match(
    message: IncomingMessage, applications: list[Application]
) -> tuple[Application, str] | None:
    """Tie an inbound message to the application it answers.

    Threading first: In-Reply-To and References are what mail clients set and what
    survives subject edits. Sender address second, because some providers rewrite the
    Message-ID we put on the way out, which breaks the chain through no fault of ours.
    """
    for app in applications:
        if message.refers_to(app.our_message_id, app.provider_message_id):
            return app, "threaded"

    candidates = [
        app
        for app in applications
        if app.recipient_email == message.from_email
        and app.sent_at is not None
        and (message.received_at is None or message.received_at >= app.sent_at)
    ]
    if candidates:
        # Most recent application to that address wins.
        candidates.sort(key=lambda a: a.sent_at or datetime.min.replace(tzinfo=UTC), reverse=True)
        return candidates[0], "sender"

    return None


def poll_user(session: Session, user: User, *, analyse: bool = True) -> PollResult:
    """Check one mailbox and record anything new."""
    result = PollResult()

    if not user.has_mail:
        result.errors.append(f"{user.email} has no mailbox connected.")
        return result

    applications = _sent_applications(session, user)
    if not applications:
        return result

    address, password = mail_credentials(user)
    reader = IMAPReader(username=address, password=password)

    since = (
        user.last_reply_check - WINDOW_OVERLAP
        if user.last_reply_check
        else utcnow() - FIRST_RUN_LOOKBACK
    )
    messages = reader.messages_since(since)
    result.checked = len(messages)

    profile = profile_of(user)
    seen = {
        row
        for row in session.scalars(
            select(Reply.message_id).where(Reply.user_id == user.id)
        )
    }

    for message in messages:
        if not message.message_id:
            continue
        if message.message_id in seen:
            result.skipped_duplicates += 1
            continue
        if message.from_email == address.lower():
            continue  # our own mail, echoed back by the provider

        found = _match(message, applications)
        if found is None:
            continue
        application, matched_by = found
        result.matched += 1

        reply = Reply(
            application_id=application.id,
            user_id=user.id,
            message_id=message.message_id,
            from_email=message.from_email,
            from_name=message.from_name or None,
            subject=message.subject,
            body=message.body,
            received_at=message.received_at,
            matched_by=matched_by,
        )

        if analyse:
            try:
                analysis = analyse_reply(message, application, profile, spend=result.spend)
                reply.kind = analysis.kind
                reply.summary = analysis.summary
                reply.urgency = analysis.urgency
                reply.action_required = analysis.action_required
                reply.suggested_reply = analysis.suggested_reply
                reply.analysis_json = analysis.model_dump_json()
            except Exception as exc:  # noqa: BLE001 — a bad analysis must not lose the reply
                log.exception("could not analyse reply %s", message.message_id)
                result.errors.append(f"analysis failed for {message.message_id}: {exc}")
                reply.summary = message.body[:200]

        session.add(reply)
        seen.add(message.message_id)
        result.new_replies.append(reply)

    user.last_reply_check = utcnow()
    session.flush()
    return result


def poll_all(session: Session, users: list[User], *, analyse: bool = True) -> PollResult:
    combined = PollResult()
    for user in users:
        try:
            one = poll_user(session, user, analyse=analyse)
        except Exception as exc:  # noqa: BLE001 — one bad mailbox must not stop the rest
            log.exception("polling failed for %s", user.email)
            combined.errors.append(f"{user.email}: {exc}")
            continue
        combined.checked += one.checked
        combined.matched += one.matched
        combined.skipped_duplicates += one.skipped_duplicates
        combined.new_replies.extend(one.new_replies)
        combined.errors.extend(one.errors)
        for step, cost in one.spend.by_step.items():
            combined.spend.by_step[step] = combined.spend.by_step.get(step, 0.0) + cost
        combined.spend.calls += one.spend.calls
    return combined
