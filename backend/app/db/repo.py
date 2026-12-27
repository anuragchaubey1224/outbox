"""Queries that the send path depends on. Kept separate so the guards are testable."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Application, SendEvent, dedupe_key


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
    session: Session, *, email: str, company: str | None, role: str | None
) -> DuplicateHit | None:
    """An earlier application to the same address for the same role, inside the window."""
    key = dedupe_key(email, company, role)
    cutoff = datetime.now(UTC) - timedelta(days=settings.dedupe_window_days)

    existing = session.scalars(
        select(Application).where(Application.dedupe_key == key)
    ).first()
    if existing is None:
        return None

    stamp = _aware(existing.sent_at) or _aware(existing.created_at)
    if stamp is None or stamp < cutoff:
        return None

    return DuplicateHit(application=existing, days_ago=(datetime.now(UTC) - stamp).days)


def sends_in_last_day(session: Session) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=1)
    return int(
        session.scalar(
            select(func.count(Application.id)).where(
                Application.status == "sent", Application.sent_at >= cutoff
            )
        )
        or 0
    )


def recent_to_company(
    session: Session, company: str | None, *, days: int = 30
) -> list[Application]:
    """Other applications to the same company — useful context, not a blocker."""
    if not company:
        return []
    cutoff = datetime.now(UTC) - timedelta(days=days)
    return list(
        session.scalars(
            select(Application)
            .where(
                func.lower(Application.company) == company.lower().strip(),
                Application.status == "sent",
                Application.sent_at >= cutoff,
            )
            .order_by(Application.sent_at.desc())
        )
    )


def log_event(
    session: Session,
    event: str,
    detail: str | None = None,
    application: Application | None = None,
) -> SendEvent:
    entry = SendEvent(event=event, detail=detail, application=application)
    session.add(entry)
    return entry


def recent_applications(session: Session, limit: int = 20) -> list[Application]:
    return list(
        session.scalars(
            select(Application).order_by(Application.created_at.desc()).limit(limit)
        )
    )


def stats(session: Session) -> dict[str, object]:
    total = int(session.scalar(select(func.count(Application.id))) or 0)
    by_status = dict(
        session.execute(
            select(Application.status, func.count(Application.id)).group_by(Application.status)
        ).all()
    )
    spend = float(session.scalar(select(func.sum(Application.cost_usd))) or 0.0)
    return {
        "total": total,
        "by_status": by_status,
        "sent_last_24h": sends_in_last_day(session),
        "daily_cap": settings.max_sends_per_day,
        "total_cost_usd": spend,
    }
