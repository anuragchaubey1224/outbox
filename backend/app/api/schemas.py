"""Response shapes for the dashboard. Kept separate from the DB models so a schema
change does not silently alter the API, and so nothing secret can leak by accident —
there is no field here that could carry a password or a token."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ReplyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    summary: str
    urgency: str
    action_required: bool
    handled: bool
    from_email: str
    from_name: str | None
    subject: str
    body: str
    suggested_reply: str
    matched_by: str
    received_at: datetime | None


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    company: str | None
    role_title: str | None
    recipient_email: str
    subject: str
    resume_id: str
    attachment_name: str
    confidence: float
    cost_usd: float
    created_at: datetime
    sent_at: datetime | None
    error: str | None


class ApplicationDetail(ApplicationOut):
    body: str
    extraction_json: str
    replies: list[ReplyOut] = []


class ResumeOut(BaseModel):
    id: str
    label: str
    filename: str
    targets: list[str]
    emphasises: list[str]
    exists: bool
    size_kb: int | None


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    telegram_chat_id: str | None
    mail_address: str | None
    mail_connected: bool
    daily_cap: int
    auto_send: bool
    last_reply_check: datetime | None


class StatsOut(BaseModel):
    total: int
    by_status: dict[str, int]
    sent_last_24h: int
    daily_cap: int
    total_cost_usd: float
    replies_waiting: int


class SettingsIn(BaseModel):
    daily_cap: int | None = None
    auto_send: bool | None = None


class MailConnectIn(BaseModel):
    address: str
    app_password: str


class DraftIn(BaseModel):
    """Either post text or nothing — images come in as multipart, not JSON."""

    text: str | None = None
    note: str | None = None
    instruction: str | None = None
