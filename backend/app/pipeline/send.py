"""Step 6/7 — decide whether this may be sent, then send it.

Every reason not to send is collected before anything leaves the machine. The order
matters: the cheapest and most certain refusals run first, and the human confirmation
is the last gate before the first irreversible action.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.config import settings
from app.core.profile_store import resume_path
from app.db.models import Application, User, dedupe_key, utcnow
from app.db.repo import (
    DuplicateHit,
    find_duplicate,
    log_event,
    recent_to_company,
    sends_in_last_day,
)
from app.db.session import db_session
from app.mail.mime import attachment_filename, build_message
from app.mail.provider import MailError, MailProvider, SendResult
from app.pipeline.run import ApplicationPackage
from app.schemas.profile import Profile

log = logging.getLogger(__name__)


class SendBlocked(RuntimeError):
    """Refused before anything was sent."""


@dataclass
class SendDecision:
    blockers: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    duplicate: DuplicateHit | None = None
    retry_of: Application | None = None
    needs_confirmation: bool = False
    sends_today: int = 0
    cap: int = 0

    @property
    def allowed(self) -> bool:
        return not self.blockers


def precheck(
    session: Session, pkg: ApplicationPackage, user: User | None = None
) -> SendDecision:
    """Everything that can refuse a send, gathered in one pass."""
    decision = SendDecision()

    # 1. The pipeline's own verdict. Cheapest check, and the one most likely to fire.
    if not pkg.validation.can_proceed:
        decision.blockers.extend(pkg.validation.blockers or ["Recipient did not validate."])
    if pkg.guard_report is not None and pkg.guard_report.blocking:
        decision.blockers.extend(i.message for i in pkg.guard_report.blocking)
    if pkg.draft is None or pkg.choice is None or pkg.attachment is None:
        decision.blockers.append("No draft to send.")
    if decision.blockers:
        return decision

    assert pkg.validation.primary is not None
    email = pkg.validation.primary.normalized

    # 2. Have we been here before?
    user_id = user.id if user else None
    hit = find_duplicate(
        session,
        user_id=user_id,
        email=email,
        company=pkg.post.company,
        role=pkg.post.role_title,
    )
    if hit is not None:
        decision.duplicate = hit
        if hit.was_sent:
            when = "today" if hit.days_ago == 0 else f"{hit.days_ago} day(s) ago"
            decision.blockers.append(
                f"Already applied {when} — same address, same role "
                f"(application #{hit.application.id}). Sending again reads as spam."
            )
            return decision
        # A previous attempt that never actually went out: reuse its row.
        decision.retry_of = hit.application
        decision.notices.append(
            f"Retrying application #{hit.application.id}, which previously ended as "
            f"'{hit.application.status}'."
        )

    # 3. Volume. Personal Gmail tolerates far more than this, but a burst of
    #    near-identical mail is what gets an address flagged.
    cap = user.daily_cap if user else settings.max_sends_per_day
    decision.cap = cap
    decision.sends_today = sends_in_last_day(session, user_id)
    if decision.sends_today >= cap:
        decision.blockers.append(
            f"Daily cap reached: {decision.sends_today}/{cap} sent in the last 24 hours. "
            "Raise the cap if you mean to go further."
        )
        return decision

    # 4. Context that is not a blocker but changes how a human decides.
    for other in recent_to_company(session, pkg.post.company, user_id=user_id):
        decision.notices.append(
            f"You applied to {other.company} for '{other.role_title}' "
            f"on {other.sent_at:%d %b} (#{other.id})."
        )

    if pkg.guard_report is not None:
        decision.notices.extend(f"{i.code}: {i.message}" for i in pkg.guard_report.warnings)

    decision.needs_confirmation = pkg.needs_confirmation

    return decision


def _upsert(
    session: Session,
    pkg: ApplicationPackage,
    decision: SendDecision,
    user: User | None,
) -> Application:
    """Record the attempt before the send, so a crash mid-flight leaves a trace."""
    assert pkg.draft and pkg.choice and pkg.validation.primary
    email = pkg.validation.primary.normalized
    attachment_as = attachment_filename(pkg.profile, pkg.post.role_title)

    record = decision.retry_of
    if record is None:
        record = Application(
            user_id=user.id if user else None,
            dedupe_key=dedupe_key(email, pkg.post.company, pkg.post.role_title),
            recipient_email=email,
        )
        session.add(record)

    record.recipient_name = pkg.post.poster_name
    record.company = pkg.post.company
    record.role_title = pkg.post.role_title
    record.subject = pkg.draft.subject
    record.body = pkg.draft.body
    record.resume_id = pkg.choice.resume_id
    record.attachment_name = attachment_as
    record.extraction_json = pkg.post.model_dump_json()
    record.confidence = pkg.post.confidence
    record.cost_usd = pkg.spend.total_usd
    record.status = "sending"
    record.error = None

    session.flush()
    return record


def _rehearse(
    session: Session,
    pkg: ApplicationPackage,
    provider: MailProvider,
    user: User | None = None,
) -> Application:
    """Build and hand the real message to the provider, persisting nothing.

    The returned Application is transient — deliberately never added to the session —
    so callers can render it without it ever reaching the database.
    """
    assert pkg.draft and pkg.choice and pkg.attachment and pkg.validation.primary
    email = pkg.validation.primary.normalized
    attachment_as = attachment_filename(pkg.profile, pkg.post.role_title)

    message = build_message(
        profile=pkg.profile,
        to_email=email,
        to_name=None,
        subject=pkg.draft.subject,
        body=pkg.draft.body,
        attachment=pkg.attachment,
        attachment_as=attachment_as,
        from_address=provider.address,
    )
    provider.send(message)
    log_event(session, "dry_run", f"rehearsed a send to {email}; nothing persisted")

    return Application(
        user_id=user.id if user else None,
        dedupe_key=dedupe_key(email, pkg.post.company, pkg.post.role_title),
        recipient_email=email,
        company=pkg.post.company,
        role_title=pkg.post.role_title,
        subject=pkg.draft.subject,
        body=pkg.draft.body,
        resume_id=pkg.choice.resume_id,
        attachment_name=attachment_as,
        extraction_json=pkg.post.model_dump_json(),
        confidence=pkg.post.confidence,
        cost_usd=pkg.spend.total_usd,
        status="dry_run",
        our_message_id=message["Message-ID"],
    )


def send_application(
    pkg: ApplicationPackage,
    provider: MailProvider,
    *,
    confirm: Callable[[SendDecision], bool] | None = None,
    dry_run: bool = False,
    user: User | None = None,
) -> Application:
    """Run the gates, then send. Raises SendBlocked if any gate refuses.

    `confirm` is the human. It is called after every automated check has passed and
    before the record is written — returning False aborts with nothing sent.

    `dry_run` exercises every gate and builds the real message, but writes no
    application row. A rehearsal must not consume the daily cap or poison the dedupe
    table, or the first real send of the day would be refused as a duplicate of it.
    """
    with db_session() as session:
        decision = precheck(session, pkg, user)

        if not decision.allowed:
            event = "blocked_duplicate" if decision.duplicate else "blocked_guard"
            log_event(session, event, "; ".join(decision.blockers))
            raise SendBlocked("\n".join(decision.blockers))

        if confirm is not None and not confirm(decision):
            log_event(session, "aborted", "Declined at confirmation.")
            raise SendBlocked("Cancelled — nothing was sent.")

        if dry_run:
            return _rehearse(session, pkg, provider, user)

        record = _upsert(session, pkg, decision, user)
        log_event(session, "attempt", f"to {record.recipient_email}", application=record)
        session.commit()

        assert pkg.attachment is not None
        message = build_message(
            profile=pkg.profile,
            to_email=record.recipient_email,
            to_name=None,
            subject=record.subject,
            body=record.body,
            attachment=pkg.attachment,
            attachment_as=record.attachment_name,
            from_address=provider.address,
        )
        record.our_message_id = message["Message-ID"]

        try:
            result: SendResult = provider.send(message)
        except MailError as exc:
            record.status = "failed"
            record.error = str(exc)
            log_event(session, "failed", str(exc), application=record)
            session.commit()
            raise

        record.status = "sent"
        record.sent_at = utcnow()
        record.provider_message_id = result.provider_message_id
        log_event(session, "sent", result.detail, application=record)
        session.commit()

        log.info("sent application #%s to %s", record.id, record.recipient_email)
        return record


def store_draft(
    session: Session, pkg: ApplicationPackage, user: User | None = None
) -> tuple[Application, SendDecision]:
    """Run the gates and save the draft without sending.

    The bot has to survive a round trip to Telegram and back before anyone presses Send,
    so the draft lives in the database rather than in memory. The row doubles as the
    duplicate marker, which is why the gates run now and not only at send time.
    """
    decision = precheck(session, pkg, user)
    if not decision.allowed:
        event = "blocked_duplicate" if decision.duplicate else "blocked_guard"
        log_event(session, event, "; ".join(decision.blockers))
        raise SendBlocked("\n".join(decision.blockers))

    record = _upsert(session, pkg, decision, user)
    record.status = "drafted"
    log_event(session, "drafted", f"for {record.recipient_email}", application=record)
    session.flush()
    return record, decision


def send_stored_draft(
    session: Session,
    record: Application,
    provider: MailProvider,
    profile: Profile,
) -> Application:
    """Send a draft that was stored earlier.

    The duplicate check is already settled — this row *is* the application — so only the
    volume cap is re-checked, because time has passed since the draft was written.
    """
    if record.status == "sent":
        raise SendBlocked(f"Application #{record.id} was already sent.")
    if record.status not in {"drafted", "failed"}:
        raise SendBlocked(f"Application #{record.id} is '{record.status}', not a draft.")

    cap = record.user.daily_cap if record.user else settings.max_sends_per_day
    today = sends_in_last_day(session, record.user_id)
    if today >= cap:
        log_event(session, "blocked_cap", f"{today}/{cap}", application=record)
        raise SendBlocked(
            f"Daily cap reached: {today}/{cap} sent in the last 24 hours. Not sent."
        )

    attachment = resume_path(profile, record.resume_id)

    record.status = "sending"
    log_event(session, "attempt", f"to {record.recipient_email}", application=record)
    session.flush()

    message = build_message(
        profile=profile,
        to_email=record.recipient_email,
        to_name=None,
        subject=record.subject,
        body=record.body,
        attachment=attachment,
        attachment_as=record.attachment_name
        or attachment_filename(profile, record.role_title),
        from_address=provider.address,
    )
    record.our_message_id = message["Message-ID"]

    try:
        result = provider.send(message)
    except MailError as exc:
        record.status = "failed"
        record.error = str(exc)
        log_event(session, "failed", str(exc), application=record)
        session.flush()
        raise

    record.status = "sent"
    record.sent_at = utcnow()
    record.provider_message_id = result.provider_message_id
    log_event(session, "sent", result.detail, application=record)
    session.flush()
    return record
