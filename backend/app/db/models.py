"""Storage for what has been drafted, sent, and refused.

The point of this table is not record-keeping for its own sake — it is what stops the
same application going out twice and what keeps the day's volume under control.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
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


class User(Base):
    """One person using outbox. The CLI works against a local user created from
    profile.json; Telegram and the dashboard bind to real ones."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        UniqueConstraint("telegram_chat_id", name="uq_users_telegram_chat_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    email: Mapped[str] = mapped_column(String(320))
    full_name: Mapped[str] = mapped_column(String(200))

    # The Profile model, serialised. Same shape as data/profile.json, so the two paths
    # stay interchangeable and a local profile can be imported as-is.
    profile_json: Mapped[str] = mapped_column(Text)

    telegram_chat_id: Mapped[str | None] = mapped_column(String(40), nullable=True)

    # Mail credentials. The password is Fernet-encrypted; see app/core/crypto.py.
    mail_address: Mapped[str | None] = mapped_column(String(320), nullable=True)
    mail_password_enc: Mapped[str | None] = mapped_column(Text, nullable=True)

    daily_cap: Mapped[int] = mapped_column(Integer, default=25)
    auto_send: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Watermark for the reply poller, so it does not re-read the whole mailbox.
    last_reply_check: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    applications: Mapped[list[Application]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def has_mail(self) -> bool:
        return bool(self.mail_address and self.mail_password_enc)

    def __repr__(self) -> str:
        return f"<User {self.id} {self.email}>"


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        # Scoped to the user: two people applying to the same company is normal,
        # the same person applying twice is not.
        UniqueConstraint("user_id", "dedupe_key", name="uq_applications_user_dedupe"),
        Index("ix_applications_sent_at", "sent_at"),
        Index("ix_applications_recipient", "recipient_email"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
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

    user: Mapped[User | None] = relationship(back_populates="applications")
    replies: Mapped[list[Reply]] = relationship(
        back_populates="application", cascade="all, delete-orphan", lazy="selectin"
    )
    events: Mapped[list[SendEvent]] = relationship(
        back_populates="application", cascade="all, delete-orphan", lazy="selectin"
    )

    def __repr__(self) -> str:
        return (
            f"<Application {self.id} {self.status} "
            f"{self.company or '?'}/{self.role_title or '?'} -> {self.recipient_email}>"
        )


class Reply(Base):
    """An inbound message matched to an application.

    message_id is unique: the poller re-reads overlapping windows on purpose, so the
    database is what stops one reply being processed — and notified — twice.
    """

    __tablename__ = "replies"
    __table_args__ = (
        UniqueConstraint("message_id", name="uq_replies_message_id"),
        Index("ix_replies_received_at", "received_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE")
    )
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )

    message_id: Mapped[str] = mapped_column(String(300))
    from_email: Mapped[str] = mapped_column(String(320))
    from_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # How the message was tied to the application: "threaded" (In-Reply-To matched) or
    # "sender" (fell back to the recipient address). Worth keeping — a sender match is
    # weaker evidence and the UI says so.
    matched_by: Mapped[str] = mapped_column(String(16), default="threaded")

    kind: Mapped[str] = mapped_column(String(32), default="unclear")
    summary: Mapped[str] = mapped_column(Text, default="")
    urgency: Mapped[str] = mapped_column(String(10), default="low")
    action_required: Mapped[bool] = mapped_column(Boolean, default=False)
    analysis_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggested_reply: Mapped[str] = mapped_column(Text, default="")

    notified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    handled: Mapped[bool] = mapped_column(Boolean, default=False)

    application: Mapped[Application] = relationship(back_populates="replies")

    def __repr__(self) -> str:
        return f"<Reply {self.id} {self.kind} from {self.from_email}>"


class ProcessedUpdate(Base):
    """Telegram update ids we have already handled.

    Telegram redelivers an update when our response is slow or a deploy restarts mid-
    request. Without this, a redelivery would draft — or send — the same application
    a second time.
    """

    __tablename__ = "processed_updates"
    __table_args__ = (UniqueConstraint("update_id", name="uq_processed_updates_update_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    update_id: Mapped[int] = mapped_column(Integer)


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
