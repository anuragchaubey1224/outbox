"""Storage for what has been drafted, sent, and refused.

The point of this table is not record-keeping for its own sake — it is what stops the
same application going out twice and what keeps the day's volume under control.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


def dedupe_key(email: str, company: str | None, role: str | None) -> str:
    """Identity of an application: who it goes to, for what.

    Normalised hard, because the same post gets reshared with different capitalisation
    and spacing, and a near-duplicate send is worse than a missed one.
    """

    def norm(value: str | None) -> str:
        if not value:
            return ""
        return " ".join(value.lower().split())

    raw = f"{norm(email)}|{norm(company)}|{norm(role)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_applications_dedupe_key"),
        Index("ix_applications_sent_at", "sent_at"),
        Index("ix_applications_recipient", "recipient_email"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    dedupe_key: Mapped[str] = mapped_column(String(32))

    recipient_email: Mapped[str] = mapped_column(String(320))
    recipient_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    company: Mapped[str | None] = mapped_column(String(200), nullable=True)
    role_title: Mapped[str | None] = mapped_column(String(200), nullable=True)

    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    resume_id: Mapped[str] = mapped_column(String(40))
    attachment_name: Mapped[str] = mapped_column(String(200))

    extraction_json: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)

    # drafted -> sending -> sent | failed
    status: Mapped[str] = mapped_column(String(20), default="drafted")

    # The Message-ID we put on the outgoing mail. Some providers rewrite it, so
    # provider_message_id holds what actually went out once we can read it back.
    our_message_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(300), nullable=True)

    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    events: Mapped[list[SendEvent]] = relationship(
        back_populates="application", cascade="all, delete-orphan", lazy="selectin"
    )

    def __repr__(self) -> str:
        return (
            f"<Application {self.id} {self.status} "
            f"{self.company or '?'}/{self.role_title or '?'} -> {self.recipient_email}>"
        )


class SendEvent(Base):
    """Append-only audit trail. Every decision that touched the outside world lands here."""

    __tablename__ = "send_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), nullable=True
    )

    # attempt | sent | failed | blocked_duplicate | blocked_cap | blocked_guard | aborted
    event: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    application: Mapped[Application | None] = relationship(back_populates="events")
