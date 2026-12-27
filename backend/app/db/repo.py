"""Queries that the send path depends on. Kept separate so the guards are testable."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Application, Reply, SendEvent, dedupe_key


def _aware(value: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes even for timezone=True columns."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


@dataclass
class DuplicateHit:
    application: Application
    days_ago: int

    @property
    def was_sent(self) -> bool:
        return self.application.status == "sent"


def find_duplicate(
    session: Session,
    *,
    user_id: int | None,
    email: str,
    company: str | None,
    role: str | None,
) -> DuplicateHit | None:
    """An earlier application by this user to the same address for the same role."""
    key = dedupe_key(email, company, role)
    cutoff = datetime.now(UTC) - timedelta(days=settings.dedupe_window_days)

    existing = session.scalars(
        select(Application).where(
            Application.dedupe_key == key, Application.user_id == user_id
        )
    ).first()
    if existing is None:
        return None

    stamp = _aware(existing.sent_at) or _aware(existing.created_at)
    if stamp is None or stamp < cutoff:
        return None

    return DuplicateHit(application=existing, days_ago=(datetime.now(UTC) - stamp).days)


def sends_in_last_day(session: Session, user_id: int | None = None) -> int:
    """Sends in the last rolling 24 hours. The cap is per person, not per installation."""
    cutoff = datetime.now(UTC) - timedelta(days=1)
    query = select(func.count(Application.id)).where(
        Application.status == "sent", Application.sent_at >= cutoff
    )
    if user_id is not None:
        query = query.where(Application.user_id == user_id)
    return int(session.scalar(query) or 0)


def recent_to_company(
    session: Session, company: str | None, *, user_id: int | None = None, days: int = 30
) -> list[Application]:
    """Other applications to the same company — useful context, not a blocker."""
    if not company:
        return []
    cutoff = datetime.now(UTC) - timedelta(days=days)
    query = (
        select(Application)
        .where(
            func.lower(Application.company) == company.lower().strip(),
            Application.status == "sent",
            Application.sent_at >= cutoff,
        )
        .order_by(Application.sent_at.desc())
    )
    if user_id is not None:
        query = query.where(Application.user_id == user_id)
    return list(session.scalars(query))


def log_event(
    session: Session,
    event: str,
    detail: str | None = None,
    application: Application | None = None,
) -> SendEvent:
    entry = SendEvent(event=event, detail=detail, application=application)
    session.add(entry)
    return entry


def recent_applications(
    session: Session, limit: int = 20, user_id: int | None = None
) -> list[Application]:
    query = select(Application).order_by(Application.created_at.desc()).limit(limit)
    if user_id is not None:
        query = query.where(Application.user_id == user_id)
    return list(session.scalars(query))


def stats(session: Session, user_id: int | None = None) -> dict[str, object]:
    scope = [Application.user_id == user_id] if user_id is not None else []
    total = int(session.scalar(select(func.count(Application.id)).where(*scope)) or 0)
    by_status = dict(
        session.execute(
            select(Application.status, func.count(Application.id))
            .where(*scope)
            .group_by(Application.status)
        ).all()
    )
    spend = float(session.scalar(select(func.sum(Application.cost_usd)).where(*scope)) or 0.0)
    return {
        "total": total,
        "by_status": by_status,
        "sent_last_24h": sends_in_last_day(session, user_id),
        "daily_cap": settings.max_sends_per_day,
        "total_cost_usd": spend,
    }


def recent_replies(
    session: Session, limit: int = 20, user_id: int | None = None, unhandled_only: bool = False
) -> list[Reply]:
    query = select(Reply).order_by(Reply.received_at.desc().nullslast()).limit(limit)
    if user_id is not None:
        query = query.where(Reply.user_id == user_id)
    if unhandled_only:
        query = query.where(Reply.handled.is_(False))
    return list(session.scalars(query))


def unnotified_replies(session: Session, user_id: int | None = None) -> list[Reply]:
    """Replies recorded but not yet pushed to the user. Drives the Telegram notifier."""
    query = select(Reply).where(Reply.notified_at.is_(None)).order_by(Reply.received_at)
    if user_id is not None:
        query = query.where(Reply.user_id == user_id)
    return list(session.scalars(query))
